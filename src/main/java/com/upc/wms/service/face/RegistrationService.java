package com.upc.wms.service.face;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.FaceServiceClient.Profile;
import lombok.RequiredArgsConstructor;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

import java.time.Duration;
import java.util.List;
import java.util.UUID;

/**
 * 注册／激活流程服务。
 * <p>
 * 分步注册：提交账号资料 → 服务端创建账号并发放短期注册凭证 → 人脸采集绑定
 * 到本次注册账号。账号身份（userId）由服务端确定；凭证短期有效，用于「刷新、
 * 重复点击、采集失败后继续办理而不重复创建账号」。
 */
@Service
@RequiredArgsConstructor
public class RegistrationService {

    private static final String PREFIX = "wms:register:";
    private static final Duration LIFETIME = Duration.ofMinutes(30);

    private final StringRedisTemplate redis;
    private final UserService users;
    private final FaceServiceClient faceProfiles;
    private final FaceConsentService consents;

    /** 提交资料并创建账号，返回短期注册凭证。账号身份由服务端分配，角色为注册所选岗位（禁止 ADMIN）。 */
    public Registration initiate(String userCode, String userName, String password, String phone, String email, Long roleId) {
        if (userCode == null || userCode.isBlank() || userCode.strip().length() > 50) {
            throw new BusinessException(400, "请输入有效账号");
        }
        if (userName == null || userName.isBlank() || userName.strip().length() > 100) {
            throw new BusinessException(400, "请输入有效姓名");
        }
        if (password == null || password.length() < 6) {
            throw new BusinessException(400, "密码至少 6 位");
        }
        if (users.findUserByCode(userCode.strip()) != null) {
            throw new BusinessException(409, "账号已存在");
        }
        SysUser user = new SysUser();
        user.setUserCode(userCode.strip());
        user.setUserName(userName.strip());
        user.setPhone(phone);
        user.setEmail(email);
        SysUser created = users.addUser(user, password);

        if (roleId != null) {
            boolean valid = users.listRoles().stream()
                    .anyMatch(role -> roleId.equals(role.getRoleId()) && !"ADMIN".equalsIgnoreCase(role.getRoleCode()));
            if (!valid) {
                throw new BusinessException(400, "无效的岗位");
            }
            users.assignRole(created.getUserId(), roleId);
        }

        String registrationId = UUID.randomUUID().toString();
        redis.opsForValue().set(PREFIX + registrationId, String.valueOf(created.getUserId()), LIFETIME);
        return new Registration(registrationId, created.getUserId());
    }

    /** 将采集结果绑定到注册账号（人脸可选；失败后可重新采集再次调用）。 */
    public Profile bindFace(String registrationId, List<String> frames) {
        Long userId = resolve(registrationId);
        SysUser user = users.getUserById(userId);
        if (user == null) {
            throw new BusinessException(404, "注册账号不存在");
        }
        Profile profile = faceProfiles.enroll(user, frames);
        consents.recordConsent(userId);
        return profile;
    }

    /** 查询注册进度（账号是否创建、人脸是否登记），供刷新后恢复。 */
    public RegistrationStatus status(String registrationId) {
        Long userId = resolve(registrationId);
        SysUser user = users.getUserById(userId);
        boolean faceEnrolled = consents.find(userId) != null && consents.find(userId).getRevokedAt() == null;
        return new RegistrationStatus(userId, user != null, faceEnrolled);
    }

    private Long resolve(String registrationId) {
        if (registrationId == null || registrationId.isBlank()) {
            throw new BusinessException(400, "注册凭证缺失");
        }
        String value = redis.opsForValue().get(PREFIX + registrationId);
        if (value == null) {
            throw new BusinessException(400, "注册凭证已失效，请重新注册");
        }
        try {
            return Long.parseLong(value);
        } catch (NumberFormatException e) {
            throw new BusinessException(400, "注册凭证无效");
        }
    }

    public record Registration(String registrationId, Long userId) {}

    public record RegistrationStatus(Long userId, boolean accountCreated, boolean faceEnrolled) {}
}
