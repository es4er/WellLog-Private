package com.upc.wms.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.common.GlobalExceptionHandler;
import com.upc.wms.dto.LoginResponse;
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
import com.upc.wms.util.JwtUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;

class FaceAuthControllerTest {
    private static final String CHALLENGE = "498090b4-5741-4982-9493-96f17ed4a076";
    private static final String FRAME_ARRAY = "[\"f1\",\"f2\",\"f3\",\"f4\",\"f5\",\"f6\"]";
    private static final List<String> FRAMES = List.of("f1", "f2", "f3", "f4", "f5", "f6");

    private final FaceAuthState state = mock(FaceAuthState.class);
    private final FaceServiceClient engine = mock(FaceServiceClient.class);
    private final LoginSessionStore sessions = mock(LoginSessionStore.class);
    private final UserService users = mock(UserService.class);
    private final FaceConsentService consents = mock(FaceConsentService.class);
    private final FaceReEnrollService reEnrolls = mock(FaceReEnrollService.class);
    private final FaceStatsService stats = mock(FaceStatsService.class);
    private final JwtUtil jwt = new JwtUtil();
    private MockMvc mvc;
    private String passwordToken;

    @BeforeEach
    void configure() {
        ObjectMapper mapper = new ObjectMapper();
        var settings = new FaceAuthSettings(true, "http://127.0.0.1:8091", "test-service-key-with-at-least-32-characters");
        var controller = new FaceAuthController(settings, state, engine, sessions, users, mapper, consents, reEnrolls, stats);
        mvc = MockMvcBuilders.standaloneSetup(controller, new LoginSessionController(sessions))
                .setControllerAdvice(new GlobalExceptionHandler())
                .addFilters(new JwtAuthenticationFilter(jwt, mapper, sessions))
                .build();

        SysUser user = new SysUser();
        user.setUserId(7L);
        user.setUserCode("DEMO");
        user.setUserStatus("ENABLED");
        user.setDeletedFlag(0);
        when(users.findUserByCode("DEMO")).thenReturn(user);
        when(users.getUserById(7L)).thenReturn(user);
        when(consents.isEnabled(7L)).thenReturn(true);

        passwordToken = jwt.generateToken(7L, "Demo");
        when(sessions.fingerprint(passwordToken)).thenReturn("password-session");
        when(sessions.isAllowed(eq("password-session"), eq(false), eq(7L), any())).thenReturn(true);
    }

    @Test
    void faceLoginReturnsExistingLoginShapeAndActivatesSessionOnlyForMatchedAccount() throws Exception {
        when(state.create("login:user:7")).thenReturn(new Challenge(CHALLENGE, 90));
        mvc.perform(post("/user/face/login/challenge").contentType(MediaType.APPLICATION_JSON)
                        .content("{\"userCode\":\"DEMO\"}"))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.expiresIn").value(90))
                .andExpect(jsonPath("$.data.direction").doesNotExist());

        when(engine.matches(argThat(user -> user.getUserId().equals(7L)), eq(FRAMES))).thenReturn(true);
        LoginResponse login = new LoginResponse();
        login.setToken(jwt.generateFaceToken(7L, "Demo"));
        login.setPrimaryRoleCode("WAREHOUSE");
        when(users.loginWithVerifiedFace(7L)).thenReturn(login);

        mvc.perform(post("/user/face/login").contentType(MediaType.APPLICATION_JSON).content(loginCapture()))
                .andExpect(jsonPath("$.data.token").value(login.getToken()))
                .andExpect(jsonPath("$.data.primaryRoleCode").value("WAREHOUSE"));
        verify(sessions).activateFaceSession(eq(login.getToken()), eq(7L));
        verify(state).consume(CHALLENGE, "login:user:7");
    }

    @Test
    void mismatchNeverIssuesSession() throws Exception {
        mvc.perform(post("/user/face/login").contentType(MediaType.APPLICATION_JSON).content(loginCapture()))
                .andExpect(jsonPath("$.code").value(400))
                .andExpect(jsonPath("$.data").doesNotExist());
        verify(users, never()).loginWithVerifiedFace(7L);
        verify(sessions, never()).activateFaceSession(anyString(), any());
    }

    @Test
    void enrollmentRequiresPasswordAndBindsCaptureToTheAuthenticatedSession() throws Exception {
        String binding = "profile:7:password-session";
        when(state.create(binding)).thenReturn(new Challenge(CHALLENGE, 90));
        mvc.perform(post("/user/face/profile/challenge").header("Authorization", "Bearer " + passwordToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"password\":\"demo\"}"))
                .andExpect(jsonPath("$.data.challengeId").value(CHALLENGE));
        verify(users).confirmPassword(7L, "demo");

        when(engine.enroll(argThat(user -> user.getUserId().equals(7L)), eq(FRAMES))).thenReturn(new Profile(true, "2026-01-01T10:00:00Z"));
        mvc.perform(put("/user/face/profile").header("Authorization", "Bearer " + passwordToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"challengeId\":\"" + CHALLENGE + "\",\"consent\":true,\"frames\":" + FRAME_ARRAY + "}"))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.enrolled").value(true));
        verify(state).consume(CHALLENGE, binding);
        verify(sessions).revokeAllFaceSessions(7L);
        verify(consents).recordConsent(7L);

        mvc.perform(delete("/user/face/profile").header("Authorization", "Bearer " + passwordToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"password\":\"demo\"}"))
                .andExpect(jsonPath("$.code").value(200));
        verify(engine).delete(argThat(user -> user.getUserId().equals(7L)));
        verify(sessions, times(2)).revokeAllFaceSessions(7L);
        verify(consents).revokeConsent(7L);
    }

    @Test
    void enrollmentFailure_recordsFailAuditEvent() throws Exception {
        String binding = "profile:7:password-session";
        when(state.create(binding)).thenReturn(new Challenge(CHALLENGE, 90));
        when(engine.enroll(argThat(user -> user.getUserId().equals(7L)), eq(FRAMES)))
                .thenThrow(new BusinessException(503, "人脸识别服务暂不可用"));

        mvc.perform(post("/user/face/profile/challenge").header("Authorization", "Bearer " + passwordToken)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"password\":\"demo\"}"))
                .andExpect(jsonPath("$.data.challengeId").value(CHALLENGE));

        mvc.perform(put("/user/face/profile").header("Authorization", "Bearer " + passwordToken)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"challengeId\":\"" + CHALLENGE + "\",\"consent\":true,\"frames\":" + FRAME_ARRAY + "}"))
                .andExpect(jsonPath("$.code").value(503));

        ArgumentCaptor<SysAuditLog> captor = ArgumentCaptor.forClass(SysAuditLog.class);
        verify(users).recordAuditLog(captor.capture());
        assertThat(captor.getValue().getOperationType()).isEqualTo("FACE_ENROLL");
        assertThat(captor.getValue().getOperationResult()).isEqualTo("FAIL");
        assertThat(captor.getValue().getObjectType()).isEqualTo("FACE_PROFILE");
    }

    @Test
    void profileAndAdministrationEndpointsEnforceAccessBeforeSidecarCalls() throws Exception {
        mvc.perform(get("/user/face/profile")).andExpect(jsonPath("$.code").value(702));
        mvc.perform(delete("/user/face/admin/12").header("Authorization", "Bearer " + passwordToken))
                .andExpect(jsonPath("$.code").value(403));
        verifyNoInteractions(engine);
    }

    @Test
    void statusReportsEnabledAndAvailableWithoutLogin() throws Exception {
        when(engine.healthy()).thenReturn(true);

        mvc.perform(get("/user/face/status"))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.enabled").value(true))
                .andExpect(jsonPath("$.data.available").value(true))
                .andExpect(jsonPath("$.data.checkedAt").exists());
    }

    @Test
    void statusReportsUnavailableWhenFaceServiceDown() throws Exception {
        when(engine.healthy()).thenReturn(false);

        mvc.perform(get("/user/face/status"))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.enabled").value(true))
                .andExpect(jsonPath("$.data.available").value(false));
    }

    @Test
    void logoutRevokesTheCurrentFaceSessionAndFilterRejectsSubsequentRequests() throws Exception {
        String faceToken = jwt.generateFaceToken(7L, "Demo");
        when(sessions.fingerprint(faceToken)).thenReturn("face-session");
        when(sessions.isAllowed(eq("face-session"), eq(true), eq(7L), any())).thenReturn(true, false);

        mvc.perform(post("/user/logout").header("Authorization", "Bearer " + faceToken))
                .andExpect(jsonPath("$.code").value(200));
        verify(sessions).revoke(eq("face-session"), eq(true), any());

        mvc.perform(get("/user/face/profile").header("Authorization", "Bearer " + faceToken))
                .andExpect(jsonPath("$.code").value(702));
        verifyNoInteractions(engine);
    }

    private String loginCapture() {
        return "{\"userCode\":\"DEMO\",\"challengeId\":\"" + CHALLENGE + "\",\"frames\":" + FRAME_ARRAY + "}";
    }

    @Test
    void loginAndEnrollmentRejectMissingBlankTooFewOrOversizedFrames() throws Exception {
        for (String frames : List.of("null", "[]", "[\"\"]", "[null]", "[\"f1\",\"f2\"]",
                "[\"" + "a".repeat(666_669) + "\"]")) {
            String capture = "{\"challengeId\":\"" + CHALLENGE + "\",\"frames\":" + frames;
            mvc.perform(post("/user/face/login").contentType(MediaType.APPLICATION_JSON)
                            .content(capture + ",\"userCode\":\"DEMO\"}"))
                    .andExpect(jsonPath("$.code").value(400))
                    .andExpect(jsonPath("$.message").value("请完成眨眼和张嘴动作后重试"));
            mvc.perform(put("/user/face/profile").header("Authorization", "Bearer " + passwordToken)
                            .contentType(MediaType.APPLICATION_JSON).content(capture + ",\"consent\":true}"))
                    .andExpect(jsonPath("$.code").value(400))
                    .andExpect(jsonPath("$.message").value("请完成眨眼和张嘴动作后重试"));
        }
        verifyNoInteractions(engine);
        verify(users, never()).loginWithVerifiedFace(any());
    }
}
