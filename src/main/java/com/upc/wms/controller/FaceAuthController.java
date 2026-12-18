package com.upc.wms.controller;

import cn.hutool.crypto.digest.DigestUtil;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.agent.core.AgentDataUtils;
import com.upc.wms.common.BusinessException;
import com.upc.wms.common.Result;
import com.upc.wms.dto.LoginResponse;
import com.upc.wms.entity.FaceConsent;
import com.upc.wms.entity.FaceReEnroll;
import com.upc.wms.entity.SysAuditLog;
import com.upc.wms.entity.SysUser;
import com.upc.wms.filter.JwtAuthenticationFilter;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.FaceAuthSettings;
import com.upc.wms.service.face.FaceAuthState;
import com.upc.wms.service.face.FaceAuthState.Challenge;
import com.upc.wms.service.face.FaceConsentService;
import com.upc.wms.service.face.FaceReEnrollService;
import com.upc.wms.service.face.FaceServiceClient;
import com.upc.wms.service.face.FaceServiceClient.Profile;
import com.upc.wms.service.face.FaceStatsService;
import com.upc.wms.service.face.LoginSessionStore;
import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.*;

import java.io.IOException;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Locale;
import java.util.Map;

@RestController
@RequestMapping("/user/face")
@RequiredArgsConstructor
@Slf4j
public class FaceAuthController {
    private static final int MAX_CAPTURE_BYTES = 4_000_000;
    private static final int MAX_BASE64_FRAME_LENGTH = 666_668;
    private static final int MAX_CREDENTIAL_BYTES = 4096;
    /** 活体检测：连续采集帧数范围（眨眼 + 张嘴动作挑战）。 */
    private static final int MIN_LIVENESS_FRAMES = 6;
    private static final int MAX_LIVENESS_FRAMES = 30;
    /** 人脸操作审计事件类型（objectType=FACE_PROFILE，operationType 区分动作） */
    private static final String OP_FACE_ENROLL = "FACE_ENROLL";
    private static final String OP_FACE_DELETE = "FACE_DELETE";
    private static final String TYPE_FACE_PROFILE = "FACE_PROFILE";
    /** 人脸登录审计事件类型（objectType=LOGIN，operationType 区分登录方式） */
    private static final String OP_FACE_LOGIN = "FACE_LOGIN";
    private static final String TYPE_LOGIN = "LOGIN";
    private final FaceAuthSettings settings;
    private final FaceAuthState state;
    private final FaceServiceClient engine;
    private final LoginSessionStore sessions;
    private final UserService users;
    private final ObjectMapper mapper;
    private final FaceConsentService consents;
    private final FaceReEnrollService reEnrolls;
    private final FaceStatsService stats;

    @GetMapping("/config")
    public Result<Map<String, Boolean>> config() {
        return Result.success(Map.of("enabled", settings.enabled()));
    }

    /** 人脸服务状态（登录页/个人中心/管理员页面共用），无需登录。 */
    @GetMapping("/status")
    public Result<FaceStatus> status() {
        boolean enabled = settings.enabled();
        boolean available = enabled && settings.serviceKey().length() >= 32 && engine.healthy();
        return Result.success(new FaceStatus(enabled, available, LocalDateTime.now().toString()));
    }

    /** 人脸模块运行统计（管理员看板）：登记覆盖率、待重录数量、失败趋势。 */
    @GetMapping("/stats")
    public Result<FaceStatsService.FaceStats> stats(@RequestAttribute("userId") Long userId) {
        requireAdmin(userId);
        return Result.success(stats.stats());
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
            state.consume(capture.challengeId(), binding);
            validateFrames(capture.frames());
            if (!enabled(user) || !consents.isEnabled(user.getUserId()) || !engine.matches(user, capture.frames())) {
                throw new BusinessException(400, "人脸核验未通过，请重试或使用密码登录");
            }
            LoginResponse login = users.loginWithVerifiedFace(user.getUserId());
            sessions.activateFaceSession(login.getToken(), user.getUserId());
            audit(request, user, user.getUserId(), OP_FACE_LOGIN, TYPE_LOGIN, "SUCCESS", "人脸登录成功");
            return Result.success(login);
        } catch (BusinessException e) {
            audit(request, user, user == null ? null : user.getUserId(), OP_FACE_LOGIN, TYPE_LOGIN, "FAIL", "人脸登录未通过");
            throw e;
        }
    }

    @GetMapping("/profile")
    public Result<ProfileStatus> profile(@RequestAttribute("userId") Long userId) {
        requireEnabled();
        SysUser user = requireActiveUser(userId);
        Profile profile = engine.profile(user);
        return Result.success(profileStatus(profile, consents.find(userId)));
    }

    /** 人脸登录自主开关：暂停/恢复人脸登录（模板保留），需本人确认密码。 */
    @PostMapping(value = "/enabled", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Void> setEnabled(@RequestAttribute("userId") Long userId, HttpServletRequest request) {
        requireEnabled();
        state.limit("profile:enabled:" + userId, 8);
        SysUser user = requireActiveUser(userId);
        Toggle toggle = read(request, Toggle.class, MAX_CREDENTIAL_BYTES);
        users.confirmPassword(userId, toggle.password());
        boolean target = Boolean.TRUE.equals(toggle.enabled());
        consents.setEnabled(userId, target);
        if (!target) {
            sessions.revokeAllFaceSessions(userId);
        }
        audit(request, user, userId, target ? "FACE_ENABLE" : "FACE_PAUSE", TYPE_FACE_PROFILE, "SUCCESS",
                target ? "恢复人脸登录" : "暂停人脸登录");
        return Result.success();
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
        state.consume(capture.challengeId(), profileBinding(userId, session));
        validateFrames(capture.frames());
        try {
            Profile profile = engine.enroll(user, capture.frames());
            recordConsent(userId);
            clearReEnroll(userId);
            sessions.revokeAllFaceSessions(userId);
            audit(request, user, userId, OP_FACE_ENROLL, TYPE_FACE_PROFILE, "SUCCESS", "本人录入或更新人脸特征");
            return Result.success(profile);
        } catch (BusinessException e) {
            audit(request, user, userId, OP_FACE_ENROLL, TYPE_FACE_PROFILE, "FAIL", "人脸录入或更新失败");
            throw e;
        }
    }

    @DeleteMapping(value = "/profile", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Void> revokeProfile(@RequestAttribute("userId") Long userId, HttpServletRequest request) {
        requireEnabled();
        state.limit("profile:password:" + userId, 8);
        String password = read(request, Password.class, MAX_CREDENTIAL_BYTES).password();
        users.confirmPassword(userId, password);
        SysUser user = requireActiveUser(userId);
        try {
            engine.delete(user);
        } catch (BusinessException e) {
            audit(request, user, userId, OP_FACE_DELETE, TYPE_FACE_PROFILE, "FAIL", "本人撤销人脸特征失败");
            throw e;
        }
        revokeConsent(userId);
        sessions.revokeAllFaceSessions(userId);
        audit(request, user, userId, OP_FACE_DELETE, TYPE_FACE_PROFILE, "SUCCESS", "本人撤销人脸特征");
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
        try {
            engine.delete(requireTarget(target));
        } catch (BusinessException e) {
            audit(request, admin, target, OP_FACE_DELETE, TYPE_FACE_PROFILE, "FAIL", "管理员清除人脸登记失败");
            throw e;
        }
        revokeConsent(target);
        sessions.revokeAllFaceSessions(target);
        audit(request, admin, target, OP_FACE_DELETE, TYPE_FACE_PROFILE, "SUCCESS", "管理员清除人脸登记");
        return Result.success();
    }

    /** 用户查询自己当前待处理的重录要求（下次进入系统时的提示）。 */
    @GetMapping("/reenroll")
    public Result<ReEnrollStatus> reenroll(@RequestAttribute("userId") Long userId) {
        requireEnabled();
        requireActiveUser(userId);
        FaceReEnroll pending = reEnrolls.current(userId);
        return Result.success(new ReEnrollStatus(
                pending != null,
                pending == null ? null : pending.getReason(),
                pending == null ? null : pending.getCreatedAt() == null ? null : pending.getCreatedAt().toString()));
    }

    /** 管理员要求某账号重新录入人脸（填写原因）。 */
    @PostMapping(value = "/admin/{userId}/require-reenroll", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Void> requireReenroll(@RequestAttribute("userId") Long operator,
                                        @PathVariable("userId") long target,
                                        HttpServletRequest request) {
        requireEnabled();
        SysUser admin = requireAdmin(operator);
        requireTarget(target);
        String reason = read(request, Reason.class, MAX_CREDENTIAL_BYTES).reason();
        if (reason == null || reason.isBlank() || reason.strip().length() > 255) {
            throw new BusinessException(400, "请填写重录原因");
        }
        reEnrolls.require(target, reason.strip());
        audit(request, admin, target, "FACE_REENROLL", TYPE_FACE_PROFILE, "SUCCESS", "管理员要求重新录入人脸");
        return Result.success();
    }

    /** 关键操作二次核验（人脸方式）：发放一次性挑战，绑定当前登录会话。 */
    @PostMapping(value = "/confirm/challenge", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Challenge> confirmChallenge(@RequestAttribute("userId") Long userId,
                                              @RequestAttribute(JwtAuthenticationFilter.SESSION_FINGERPRINT) String session,
                                              HttpServletRequest request) {
        requireEnabled();
        state.limit("confirm:challenge:" + userId, 8);
        requireActiveUser(userId);
        return Result.success(state.create(confirmBinding(userId, session)));
    }

    /** 关键操作二次核验（人脸方式）：核验人脸并记录审计，作为密码确认的替代方式。 */
    @PostMapping(value = "/confirm", consumes = MediaType.APPLICATION_JSON_VALUE)
    public Result<Void> confirm(@RequestAttribute("userId") Long userId,
                                @RequestAttribute(JwtAuthenticationFilter.SESSION_FINGERPRINT) String session,
                                HttpServletRequest request) {
        requireEnabled();
        state.limit("confirm:verify:" + userId, 6);
        SysUser user = requireActiveUser(userId);
        ConfirmCapture capture = read(request, ConfirmCapture.class, MAX_CAPTURE_BYTES);
        state.consume(capture.challengeId(), confirmBinding(userId, session));
        validateFrames(capture.frames());
        if (!consents.isEnabled(userId) || !engine.matches(user, capture.frames())) {
            audit(request, user, userId, "FACE_CONFIRM", "OPERATION", "FAIL", "人脸二次核验未通过");
            throw new BusinessException(400, "人脸核验未通过，请重试或改用密码确认");
        }
        confirmAudit(request, user, userId, capture.operationType(), capture.summary());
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

    private String confirmBinding(long userId, String session) {
        return "confirm:" + userId + ":" + session;
    }

    private void validateFrames(List<String> frames) {
        if (frames == null || frames.size() < MIN_LIVENESS_FRAMES || frames.size() > MAX_LIVENESS_FRAMES
                || frames.stream().anyMatch(frame -> frame == null || frame.isBlank()
                        || frame.length() > MAX_BASE64_FRAME_LENGTH)) {
            throw new BusinessException(400, "请完成眨眼和张嘴动作后重试");
        }
    }

    private void recordConsent(Long userId) {
        try {
            consents.recordConsent(userId);
        } catch (RuntimeException e) {
            log.warn("写入人脸授权记录失败，用户 ID {}", userId);
        }
    }

    private void revokeConsent(Long userId) {
        try {
            consents.revokeConsent(userId);
        } catch (RuntimeException e) {
            log.warn("写入人脸撤回记录失败，用户 ID {}", userId);
        }
    }

    private void clearReEnroll(Long userId) {
        try {
            reEnrolls.clear(userId);
        } catch (RuntimeException e) {
            log.warn("解除人脸重录要求失败，用户 ID {}", userId);
        }
    }

    private ProfileStatus profileStatus(Profile profile, FaceConsent consent) {
        ConsentInfo info = consent == null ? null : new ConsentInfo(
                consent.getConsentVersion(),
                consent.getPurpose(),
                consent.getConsentedAt() == null ? null : consent.getConsentedAt().toString(),
                consent.getRevokedAt() == null ? null : consent.getRevokedAt().toString());
        boolean enabled = consent != null && consent.getRevokedAt() == null
                && !Integer.valueOf(0).equals(consent.getEnabled());
        return new ProfileStatus(profile.enrolled(), profile.updatedAt(), enabled, info);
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

    private void confirmAudit(HttpServletRequest request, SysUser actor, Long target,
                              String operationType, String summary) {
        try {
            SysAuditLog entry = new SysAuditLog();
            entry.setUserId(actor == null ? null : actor.getUserId());
            entry.setOperationType("SECONDARY_CONFIRM");
            entry.setObjectType(operationType == null || operationType.isBlank() ? "OPERATION" : operationType);
            entry.setObjectId(target == null ? 0L : target);
            entry.setOperationResult("SUCCESS");
            entry.setBeforeJson(AgentDataUtils.toJson(summary == null ? "" : summary));
            entry.setAfterJson(AgentDataUtils.toJson("FACE"));
            entry.setIpAddress(request.getRemoteAddr());
            String userAgent = request.getHeader("User-Agent");
            entry.setUserAgent(userAgent == null || userAgent.length() <= 255
                    ? userAgent : userAgent.substring(0, 255));
            users.recordAuditLog(entry);
        } catch (RuntimeException e) {
            log.warn("写入人脸二次核验审计失败，用户 ID {}", target);
        }
    }

    private record Account(String userCode) {}
    private record Password(String password) {}
    private record LoginCapture(String userCode, String challengeId, List<String> frames) {}
    private record Enrollment(String challengeId, List<String> frames, Boolean consent) {}
    private record Reason(String reason) {}
    private record Toggle(String password, Boolean enabled) {}
    private record ConfirmCapture(String challengeId, List<String> frames, String operationType, String summary) {}
    public record ConsentInfo(String version, String purpose, String consentedAt, String revokedAt) {}
    public record ProfileStatus(boolean enrolled, String updatedAt, boolean enabled, ConsentInfo consent) {}
    public record FaceStatus(boolean enabled, boolean available, String checkedAt) {}
    public record ReEnrollStatus(boolean required, String reason, String createdAt) {}
}
