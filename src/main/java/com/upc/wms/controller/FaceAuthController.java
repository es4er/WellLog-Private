package com.upc.wms.controller;

import cn.hutool.crypto.digest.DigestUtil;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.agent.core.AgentDataUtils;
import com.upc.wms.common.BusinessException;
import com.upc.wms.common.Result;
import com.upc.wms.dto.LoginResponse;
import com.upc.wms.entity.SysAuditLog;
import com.upc.wms.entity.SysUser;
import com.upc.wms.filter.JwtAuthenticationFilter;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.FaceAuthSettings;
import com.upc.wms.service.face.FaceAuthState;
import com.upc.wms.service.face.FaceAuthState.Challenge;
import com.upc.wms.service.face.FaceServiceClient;
import com.upc.wms.service.face.FaceServiceClient.Profile;
import com.upc.wms.service.face.LoginSessionStore;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;

import java.io.IOException;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@RestController
@RequestMapping("/user/face")
@RequiredArgsConstructor
@Slf4j
public class FaceAuthController {
    private static final int MAX_CAPTURE_BYTES = 1_350_000;
    private static final int MAX_BASE64_FRAME_LENGTH = 666_668;
    private static final int MAX_CREDENTIAL_BYTES = 4096;
    private final FaceAuthSettings settings;
    private final FaceAuthState state;
    private final FaceServiceClient engine;
    private final LoginSessionStore sessions;
    private final UserService users;
    private final ObjectMapper mapper;

    @GetMapping("/config")
    public Result<Map<String, Boolean>> config() {
        return Result.success(Map.of("enabled", settings.enabled()));
    }

    @PostMapping(value = "/login/challenge", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Challenge> loginChallenge(HttpServletRequest request) {
        requireEnabled();
        state.limit("challenge:ip:" + request.getRemoteAddr(), 30);
        String account = userCode(read(request, Account.class, MAX_CREDENTIAL_BYTES).userCode());
        SysUser user = users.findUserByCode(account);
        String binding = loginBinding(account, user);
        state.limit("challenge:" + binding, 12);
        return Result.success(state.create(binding));
    }

    @PostMapping(value = "/login", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<LoginResponse> login(HttpServletRequest request) {
        requireEnabled();
        state.limit("verify:ip:" + request.getRemoteAddr(), 20);
        LoginCapture capture = read(request, LoginCapture.class, MAX_CAPTURE_BYTES);
        String account = userCode(capture.userCode());
        SysUser user = users.findUserByCode(account);
        String binding = loginBinding(account, user);
        state.limit("verify:" + binding, 6);
        try {
            String direction = state.consume(capture.challengeId(), binding);
            validateFrames(capture.frames());
            if (!enabled(user) || !engine.matches(user, capture.frames(), direction)) {
                throw new BusinessException(400, "人脸核验未通过，请重试或使用密码登录");
            }
            LoginResponse login = users.loginWithVerifiedFace(user.getUserId());
            sessions.activateFaceSession(login.getToken());
            audit(request, user, user.getUserId(), "LOGIN", "LOGIN", "SUCCESS", "人脸登录成功");
            return Result.success(login);
        } catch (BusinessException e) {
            audit(request, user, user == null ? null : user.getUserId(), "LOGIN", "LOGIN", "FAIL", "人脸登录未通过");
            throw e;
        }
    }

    @GetMapping("/profile")
    public Result<Profile> profile(@RequestAttribute("userId") Long userId) {
        requireEnabled();
        return Result.success(engine.profile(requireActiveUser(userId)));
    }

    @PostMapping(value = "/profile/challenge", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Challenge> profileChallenge(@RequestAttribute("userId") Long userId,
            @RequestAttribute(JwtAuthenticationFilter.SESSION_FINGERPRINT) String session,
            HttpServletRequest request) {
        requireEnabled();
        state.limit("profile:password:" + userId, 8);
        String password = read(request, Password.class, MAX_CREDENTIAL_BYTES).password();
        users.confirmPassword(userId, password);
        return Result.success(state.create(profileBinding(userId, session)));
    }

    @PutMapping(value = "/profile", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Profile> enroll(@RequestAttribute("userId") Long userId,
            @RequestAttribute(JwtAuthenticationFilter.SESSION_FINGERPRINT) String session,
            HttpServletRequest request) {
        requireEnabled();
        state.limit("profile:enroll:" + userId, 8);
        SysUser user = requireActiveUser(userId);
        Enrollment capture = read(request, Enrollment.class, MAX_CAPTURE_BYTES);
        if (!Boolean.TRUE.equals(capture.consent())) {
            throw new BusinessException(400, "请确认同意录入人脸特征");
        }
        String direction = state.consume(capture.challengeId(), profileBinding(userId, session));
        validateFrames(capture.frames());
        Profile profile = engine.enroll(user, capture.frames(), direction);
        audit(request, user, userId, "FACE_ENROLL", "FACE_PROFILE", "SUCCESS", "本人录入或更新人脸特征");
        return Result.success(profile);
    }

    @DeleteMapping(value = "/profile", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Void> revokeProfile(@RequestAttribute("userId") Long userId, HttpServletRequest request) {
        requireEnabled();
        state.limit("profile:password:" + userId, 8);
        String password = read(request, Password.class, MAX_CREDENTIAL_BYTES).password();
        users.confirmPassword(userId, password);
        SysUser user = requireActiveUser(userId);
        engine.delete(user);
        audit(request, user, userId, "FACE_DELETE", "FACE_PROFILE", "SUCCESS", "本人撤销人脸特征");
        return Result.success();
    }

    @GetMapping("/admin/{userId}")
    public Result<Profile> adminProfile(@RequestAttribute("userId") Long operator,
                                        @PathVariable("userId") long target) {
        requireEnabled();
        requireAdmin(operator);
        return Result.success(engine.profile(requireTarget(target)));
    }

    @DeleteMapping("/admin/{userId}")
    public Result<Void> adminReset(@RequestAttribute("userId") Long operator,
                                   @PathVariable("userId") long target,
                                   HttpServletRequest request) {
        requireEnabled();
        SysUser admin = requireAdmin(operator);
        engine.delete(requireTarget(target));
        audit(request, admin, target, "FACE_DELETE", "FACE_PROFILE", "SUCCESS", "管理员清除人脸登记");
        return Result.success();
    }

    private void requireEnabled() {
        if (!settings.enabled()) {
            throw new BusinessException(403, "人脸登录未启用");
        }
        if (settings.serviceKey().length() < 32) {
            throw new BusinessException(503, "人脸识别服务未配置");
        }
    }

    private SysUser requireActiveUser(long userId) {
        SysUser user = users.getUserById(userId);
        if (!enabled(user)) {
            throw new BusinessException(403, "账号不可用");
        }
        return user;
    }

    private SysUser requireTarget(long userId) {
        SysUser user = users.getUserById(userId);
        if (user == null || Integer.valueOf(1).equals(user.getDeletedFlag())) {
            throw new BusinessException(404, "用户不存在");
        }
        return user;
    }

    private SysUser requireAdmin(long userId) {
        SysUser user = requireActiveUser(userId);
        if (!users.hasRole(userId, "ADMIN")) {
            throw new BusinessException(403, "没有人脸登记管理权限");
        }
        return user;
    }

    private boolean enabled(SysUser user) {
        return user != null && "ENABLED".equals(user.getUserStatus())
                && !Integer.valueOf(1).equals(user.getDeletedFlag());
    }

    private String userCode(String userCode) {
        if (userCode == null || userCode.isBlank() || userCode.strip().length() > 50) {
            throw new BusinessException(400, "请输入有效账号");
        }
        return userCode.strip();
    }

    private String loginBinding(String account, SysUser user) {
        return user == null
                ? "login:unknown:" + DigestUtil.sha256Hex(account.toLowerCase(Locale.ROOT))
                : "login:user:" + user.getUserId();
    }

    private String profileBinding(long userId, String session) {
        return "profile:" + userId + ":" + session;
    }

    private void validateFrames(List<String> frames) {
        if (frames == null || frames.size() != 2
                || frames.stream().anyMatch(frame -> frame == null || frame.isBlank()
                        || frame.length() > MAX_BASE64_FRAME_LENGTH)) {
            throw new BusinessException(400, "请重新拍摄两张合规的人脸画面");
        }
    }

    private <T> T read(HttpServletRequest request, Class<T> type, int maxBytes) {
        if (request.getContentLengthLong() > maxBytes) {
            throw new BusinessException(413, "人脸请求过大");
        }
        try {
            byte[] bytes = request.getInputStream().readNBytes(maxBytes + 1);
            if (bytes.length > maxBytes) {
                throw new BusinessException(413, "人脸请求过大");
            }
            T body = mapper.readValue(bytes, type);
            if (body != null) {
                return body;
            }
        } catch (IOException e) {
            // Jackson errors can contain captured frames or credentials, so return a fixed message.
        }
        throw new BusinessException(400, "人脸请求格式不正确");
    }

    private void audit(HttpServletRequest request, SysUser actor, Long target, String operation,
                       String type, String outcome, String message) {
        try {
            SysAuditLog entry = new SysAuditLog();
            entry.setUserId(actor == null ? null : actor.getUserId());
            entry.setOperationType(operation);
            entry.setObjectType(type);
            entry.setObjectId(target == null ? 0L : target);
            entry.setOperationResult(outcome);
            entry.setBeforeJson(AgentDataUtils.toJson("NORMAL"));
            entry.setAfterJson(AgentDataUtils.toJson(message));
            entry.setIpAddress(request.getRemoteAddr());
            String userAgent = request.getHeader("User-Agent");
            entry.setUserAgent(userAgent == null || userAgent.length() <= 255
                    ? userAgent : userAgent.substring(0, 255));
            users.recordAuditLog(entry);
        } catch (RuntimeException e) {
            log.warn("写入人脸操作审计失败，操作 {}", operation);
        }
    }

    private record Account(String userCode) {}
    private record Password(String password) {}
    private record LoginCapture(String userCode, String challengeId, List<String> frames) {}
    private record Enrollment(String challengeId, List<String> frames, Boolean consent) {}
}
