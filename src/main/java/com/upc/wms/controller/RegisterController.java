package com.upc.wms.controller;

import com.upc.wms.common.BusinessException;
import com.upc.wms.common.Result;
import com.upc.wms.entity.SysRole;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.FaceServiceClient.Profile;
import com.upc.wms.service.face.RegistrationService;
import com.upc.wms.service.face.RegistrationService.Registration;
import com.upc.wms.service.face.RegistrationService.RegistrationStatus;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

import java.util.List;

/**
 * 注册／激活接口：分步注册（账号资料 → 人脸设置 → 完成）。
 * <p>
 * 所有接口均无需登录（JWT 过滤器已放行 /register/**）；账号身份由服务端在
 * initiate 时确定，后续人脸采集通过短期注册凭证绑定到该账号。
 */
@RestController
@RequestMapping("/register")
@RequiredArgsConstructor
public class RegisterController {

    private static final int MAX_BASE64_FRAME_LENGTH = 666_668;
    /** 活体检测：连续采集帧数范围（眨眼 + 张嘴动作挑战）。 */
    private static final int MIN_LIVENESS_FRAMES = 6;
    private static final int MAX_LIVENESS_FRAMES = 30;

    private final RegistrationService registrations;
    private final UserService users;

    /** 注册可选岗位列表（排除 ADMIN，注册不开放管理员）。 */
    @GetMapping("/roles")
    public Result<List<SysRole>> roles() {
        List<SysRole> available = users.listRoles().stream()
                .filter(role -> role.getRoleStatus() == null || "ENABLED".equals(role.getRoleStatus()))
                .filter(role -> !"ADMIN".equalsIgnoreCase(role.getRoleCode()))
                .toList();
        return Result.success(available);
    }

    /** 第一步：提交账号资料，服务端创建账号并发放短期注册凭证。 */
    @PostMapping("/initiate")
    public Result<Registration> initiate(@RequestBody RegisterRequest request) {
        return Result.success(registrations.initiate(
                request.userCode(), request.userName(), request.password(),
                request.phone(), request.email(), request.roleId()));
    }

    /** 第二步：采集人脸并绑定到本次注册账号（可选；失败可重试）。 */
    @PostMapping("/{registrationId}/face")
    public Result<Profile> face(@PathVariable String registrationId, @RequestBody FaceRequest request) {
        if (!Boolean.TRUE.equals(request.consent())) {
            throw new BusinessException(400, "请确认同意录入人脸特征");
        }
        validateFrames(request.frames());
        return Result.success(registrations.bindFace(registrationId, request.frames()));
    }

    /** 查询注册进度（刷新后恢复、判断账号/人脸状态）。 */
    @GetMapping("/{registrationId}")
    public Result<RegistrationStatus> status(@PathVariable String registrationId) {
        return Result.success(registrations.status(registrationId));
    }

    private void validateFrames(List<String> frames) {
        if (frames == null || frames.size() < MIN_LIVENESS_FRAMES || frames.size() > MAX_LIVENESS_FRAMES
                || frames.stream().anyMatch(frame -> frame == null || frame.isBlank()
                        || frame.length() > MAX_BASE64_FRAME_LENGTH)) {
            throw new BusinessException(400, "请完成眨眼和张嘴动作后重试");
        }
    }

    private record RegisterRequest(String userCode, String userName, String password, String phone, String email, Long roleId) {}
    private record FaceRequest(List<String> frames, Boolean consent) {}
}
