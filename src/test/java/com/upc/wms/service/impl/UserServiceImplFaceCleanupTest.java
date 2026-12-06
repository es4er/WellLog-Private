package com.upc.wms.service.impl;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import com.upc.wms.mapper.SysAuditLogMapper;
import com.upc.wms.mapper.SysPermissionMapper;
import com.upc.wms.mapper.SysRoleMapper;
import com.upc.wms.mapper.SysRolePermissionMapper;
import com.upc.wms.mapper.SysUserMapper;
import com.upc.wms.mapper.SysUserRoleMapper;
import com.upc.wms.mq.FaceCleanupPublisher;
import com.upc.wms.service.face.FaceAuthSettings;
import com.upc.wms.service.face.FaceConsentService;
import com.upc.wms.service.face.FaceServiceClient;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.time.LocalDateTime;

import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class UserServiceImplFaceCleanupTest {

    private SysUserMapper sysUserMapper;
    private SysUserRoleMapper sysUserRoleMapper;
    private FaceAuthSettings faceAuthSettings;
    private FaceServiceClient faceProfiles;
    private LoginSessionStore loginSessions;
    private FaceCleanupPublisher faceCleanupPublisher;
    private UserServiceImpl service;

    private static final LocalDateTime CREATED_AT = LocalDateTime.of(2026, 11, 29, 17, 22, 33);

    @BeforeEach
    void setUp() {
        sysUserMapper = mock(SysUserMapper.class);
        sysUserRoleMapper = mock(SysUserRoleMapper.class);
        faceAuthSettings = new FaceAuthSettings(true, "http://127.0.0.1:8091", "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4");
        faceProfiles = mock(FaceServiceClient.class);
        loginSessions = mock(LoginSessionStore.class);
        faceCleanupPublisher = mock(FaceCleanupPublisher.class);
        service = new UserServiceImpl(
                sysUserMapper,
                mock(SysRoleMapper.class),
                mock(SysPermissionMapper.class),
                sysUserRoleMapper,
                mock(SysRolePermissionMapper.class),
                mock(SysAuditLogMapper.class),
                mock(JwtUtil.class),
                faceAuthSettings,
                faceProfiles,
                loginSessions,
                faceCleanupPublisher,
                mock(FaceConsentService.class));

        SysUser user = new SysUser();
        user.setUserId(9001L);
        user.setCreatedAt(CREATED_AT);
        when(sysUserMapper.selectById(9001L)).thenReturn(user);
    }

    @Test
    void deleteUser_faceServiceAvailable_doesNotPublishCleanupTask() {
        service.deleteUser(9001L);

        verify(faceProfiles).delete(any(SysUser.class));
        verify(faceCleanupPublisher, never()).publish(any(), any());
    }

    @Test
    void deleteUser_faceServiceUnavailable_publishesCleanupTask() {
        doThrow(new BusinessException(503, "人脸识别服务暂不可用")).when(faceProfiles).delete(any(SysUser.class));

        service.deleteUser(9001L);

        verify(faceCleanupPublisher).publish(eq(9001L), eq(CREATED_AT.toString()));
    }

    @Test
    void deleteUser_faceServiceDisabled_skipsFaceCleanup() {
        faceAuthSettings = new FaceAuthSettings(false, "http://127.0.0.1:8091", "556b2b228b0041fd818bf8ad6f108017b19d21a499fe42a4868558fb5fcbdcd4");
        service = new UserServiceImpl(
                sysUserMapper,
                mock(SysRoleMapper.class),
                mock(SysPermissionMapper.class),
                sysUserRoleMapper,
                mock(SysRolePermissionMapper.class),
                mock(SysAuditLogMapper.class),
                mock(JwtUtil.class),
                faceAuthSettings,
                faceProfiles,
                loginSessions,
                faceCleanupPublisher,
                mock(FaceConsentService.class));

        service.deleteUser(9001L);

        verify(faceProfiles, never()).delete(any(SysUser.class));
        verify(faceCleanupPublisher, never()).publish(any(), any());
    }
}
