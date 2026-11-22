package com.upc.wms.controller;

import com.upc.wms.common.BusinessException;
import com.upc.wms.common.Result;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.*;

import java.time.LocalDateTime;
import java.util.List;

@RestController
@RequestMapping("/user/profile")
@RequiredArgsConstructor
public class AccountController {
    private final UserService users;

    @GetMapping
    public Result<Profile> profile(@RequestAttribute("userId") Long userId) {
        return Result.success(Profile.from(activeUser(userId)));
    }

    @PutMapping
    public Result<Profile> update(@RequestAttribute("userId") Long userId,
                                  @RequestBody ProfileUpdate input) {
        activeUser(userId);
        String name = input.userName() == null ? "" : input.userName().strip();
        String phone = input.phone() == null ? "" : input.phone().strip();
        String email = input.email() == null ? "" : input.email().strip();
        if (name.isEmpty() || name.length() > 128) {
            throw new BusinessException(400, "姓名不能为空，且不能超过128个字符");
        }
        if (phone.length() > 32 || (!phone.isEmpty() && !phone.matches("[+()0-9 \\-]{3,32}"))) {
            throw new BusinessException(400, "请输入有效的联系电话");
        }
        if (email.length() > 128 || (!email.isEmpty() && !email.matches("[^\\s@]+@[^\\s@]+\\.[^\\s@]+"))) {
            throw new BusinessException(400, "请输入有效的邮箱地址");
        }
        return Result.success(Profile.from(users.updateProfile(userId, name, phone, email)));
    }

    private SysUser activeUser(Long userId) {
        SysUser user = users.getUserById(userId);
        if (user == null || Integer.valueOf(1).equals(user.getDeletedFlag())
                || !"ENABLED".equals(user.getUserStatus())) {
            throw new BusinessException(403, "当前账号不可用，请重新登录");
        }
        return user;
    }

    public record ProfileUpdate(String userName, String phone, String email) {}

    public record Profile(Long userId, String userCode, String userName, String phone,
                          String email, String deptName, String userStatus, List<String> roleNames,
                          LocalDateTime createdAt, LocalDateTime lastLoginAt) {
        static Profile from(SysUser user) {
            return new Profile(user.getUserId(), user.getUserCode(), user.getUserName(),
                    user.getPhone(), user.getEmail(), user.getDeptName(), user.getUserStatus(),
                    user.getRoleNames(), user.getCreatedAt(), user.getLastLoginAt());
        }
    }
}
