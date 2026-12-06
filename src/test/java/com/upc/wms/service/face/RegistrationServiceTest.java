package com.upc.wms.service.face;

import com.upc.wms.common.BusinessException;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.FaceServiceClient.Profile;
import com.upc.wms.service.face.RegistrationService.Registration;
import com.upc.wms.service.face.RegistrationService.RegistrationStatus;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.data.redis.core.ValueOperations;

import java.time.Duration;
import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.startsWith;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

class RegistrationServiceTest {

    private StringRedisTemplate redis;
    @SuppressWarnings("unchecked")
    private ValueOperations<String, String> values;
    private UserService users;
    private FaceServiceClient faceProfiles;
    private FaceConsentService consents;
    private RegistrationService service;

    @BeforeEach
    void setUp() {
        redis = mock(StringRedisTemplate.class);
        values = mock(ValueOperations.class);
        users = mock(UserService.class);
        faceProfiles = mock(FaceServiceClient.class);
        consents = mock(FaceConsentService.class);
        service = new RegistrationService(redis, users, faceProfiles, consents);
    }

    @Test
    void initiate_createsAccountAndIssuesShortLivedRegistration() {
        when(users.findUserByCode("demo")).thenReturn(null);
        SysUser created = new SysUser();
        created.setUserId(9001L);
        when(users.addUser(any(SysUser.class), eq("password1"))).thenReturn(created);
        when(redis.opsForValue()).thenReturn(values);

        Registration result = service.initiate("demo", "张三", "password1", null, null, null);

        assertThat(result.userId()).isEqualTo(9001L);
        assertThat(result.registrationId()).isNotBlank();
        verify(values).set(startsWith("wms:register:"), eq("9001"), eq(Duration.ofMinutes(30)));
    }

    @Test
    void initiate_withRole_assignsSelectedRole() {
        when(users.findUserByCode("demo")).thenReturn(null);
        SysUser created = new SysUser();
        created.setUserId(9001L);
        when(users.addUser(any(SysUser.class), eq("password1"))).thenReturn(created);
        when(redis.opsForValue()).thenReturn(values);
        com.upc.wms.entity.SysRole role = new com.upc.wms.entity.SysRole();
        role.setRoleId(9005L);
        role.setRoleCode("QUALITY");
        when(users.listRoles()).thenReturn(List.of(role));

        service.initiate("demo", "张三", "password1", null, null, 9005L);

        verify(users).assignRole(9001L, 9005L);
    }

    @Test
    void initiate_adminRole_isRejected() {
        when(users.findUserByCode("demo")).thenReturn(null);
        SysUser created = new SysUser();
        created.setUserId(9001L);
        when(users.addUser(any(SysUser.class), eq("password1"))).thenReturn(created);
        com.upc.wms.entity.SysRole role = new com.upc.wms.entity.SysRole();
        role.setRoleId(9002L);
        role.setRoleCode("ADMIN");
        when(users.listRoles()).thenReturn(List.of(role));

        assertThatThrownBy(() -> service.initiate("demo", "张三", "password1", null, null, 9002L))
                .isInstanceOf(BusinessException.class)
                .hasMessageContaining("无效的岗位");
    }

    @Test
    void initiate_duplicateUserCode_isRejected() {
        when(users.findUserByCode("demo")).thenReturn(new SysUser());

        assertThatThrownBy(() -> service.initiate("demo", "张三", "password1", null, null, null))
                .isInstanceOf(BusinessException.class)
                .hasMessageContaining("账号已存在");
    }

    @Test
    void bindFace_enrollsAndRecordsConsentForResolvedAccount() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.get("wms:register:reg-1")).thenReturn("9001");
        SysUser user = new SysUser();
        user.setUserId(9001L);
        when(users.getUserById(9001L)).thenReturn(user);
        Profile profile = new Profile(true, "2026-01-01T10:00:00Z");
        when(faceProfiles.enroll(eq(user), any())).thenReturn(profile);

        Profile result = service.bindFace("reg-1", List.of("frontFrame"));

        assertThat(result.enrolled()).isTrue();
        verify(consents).recordConsent(9001L);
    }

    @Test
    void bindFace_expiredRegistration_isRejected() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.get("wms:register:reg-1")).thenReturn(null);

        assertThatThrownBy(() -> service.bindFace("reg-1", List.of("frontFrame")))
                .isInstanceOf(BusinessException.class)
                .hasMessageContaining("已失效");
    }

    @Test
    void status_reportsAccountAndFaceState() {
        when(redis.opsForValue()).thenReturn(values);
        when(values.get("wms:register:reg-1")).thenReturn("9001");
        SysUser user = new SysUser();
        user.setUserId(9001L);
        when(users.getUserById(9001L)).thenReturn(user);
        com.upc.wms.entity.FaceConsent consent = new com.upc.wms.entity.FaceConsent();
        when(consents.find(9001L)).thenReturn(consent);

        RegistrationStatus status = service.status("reg-1");

        assertThat(status.accountCreated()).isTrue();
        assertThat(status.faceEnrolled()).isTrue();
    }
}
