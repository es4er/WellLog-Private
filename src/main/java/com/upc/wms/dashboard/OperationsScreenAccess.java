package com.upc.wms.dashboard;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import org.springframework.stereotype.Component;

@Component
public class OperationsScreenAccess {
    private final UserService users;

    public OperationsScreenAccess(UserService users) { this.users = users; }

    public void requireAccess(Long userId) {
        requireAccess(userId, false);
    }

    public void requireAccess(Long userId, boolean inventoryPreview) {
        SysUser user = userId == null ? null : users.getUserById(userId);
        if (user == null || !"ENABLED".equals(user.getUserStatus())
                || Integer.valueOf(1).equals(user.getDeletedFlag())) {
            throw new BusinessException(401, "登录状态已失效，请重新登录");
        }
        if (!users.hasRole(userId, "INVENTORY")
                && !(inventoryPreview && users.hasRole(userId, "ADMIN"))) {
            throw new BusinessException(403, "仓储运营大屏仅限库存管理员访问");
        }
    }
}
