package com.upc.wms.dashboard;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class OperationsScreenAccessTest {
    @Test
    void anEnabledInventoryAdministratorCanReadTheScreen() {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("ENABLED");
        user.setDeletedFlag(0);
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, "INVENTORY")).thenReturn(true);
        assertDoesNotThrow(() -> new OperationsScreenAccess(users).requireAccess(1L));
    }

    @ParameterizedTest
    @ValueSource(strings = {"ADMIN", "PMC", "WAREHOUSE", "QUALITY", "WORKER"})
    void otherRolesCannotReadWarehouseWideMetrics(String role) {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("ENABLED");
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, role)).thenReturn(true);
        BusinessException error = assertThrows(BusinessException.class,
                () -> new OperationsScreenAccess(users).requireAccess(1L));
        assertEquals(403, error.getCode());
    }

    @Test
    void aDisabledInventoryAdministratorCannotKeepReading() {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("DISABLED");
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, "INVENTORY")).thenReturn(true);
        BusinessException error = assertThrows(BusinessException.class,
                () -> new OperationsScreenAccess(users).requireAccess(1L));
        assertEquals(401, error.getCode());
    }

    @Test
    void anAdministratorCanPreviewOnlyInTheInventoryContext() {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("ENABLED");
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, "ADMIN")).thenReturn(true);
        OperationsScreenAccess access = new OperationsScreenAccess(users);
        assertEquals(403, assertThrows(BusinessException.class, () -> access.requireAccess(1L)).getCode());
        assertDoesNotThrow(() -> access.requireAccess(1L, true));
    }

    @ParameterizedTest
    @ValueSource(strings = {"PMC", "WAREHOUSE", "QUALITY", "WORKER"})
    void otherBusinessRolesCannotClaimInventoryPreview(String role) {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("ENABLED");
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, role)).thenReturn(true);
        assertEquals(403, assertThrows(BusinessException.class,
                () -> new OperationsScreenAccess(users).requireAccess(1L, true)).getCode());
    }

    @Test
    void aDisabledAdministratorCannotPreview() {
        UserService users = mock(UserService.class);
        SysUser user = new SysUser();
        user.setUserStatus("DISABLED");
        when(users.getUserById(1L)).thenReturn(user);
        when(users.hasRole(1L, "ADMIN")).thenReturn(true);
        assertEquals(401, assertThrows(BusinessException.class,
                () -> new OperationsScreenAccess(users).requireAccess(1L, true)).getCode());
    }
}
