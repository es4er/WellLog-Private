package com.upc.wms.controller;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.GlobalExceptionHandler;
import com.upc.wms.entity.SysUser;
import com.upc.wms.filter.JwtAuthenticationFilter;
import com.upc.wms.service.UserService;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;

class AccountControllerTest {
    private final UserService users = mock(UserService.class);
    private final LoginSessionStore sessions = mock(LoginSessionStore.class);
    private MockMvc mvc;
    private String token;
    private SysUser user;

    @BeforeEach
    void configure() {
        JwtUtil jwt = new JwtUtil();
        token = jwt.generateToken(7L, "Warehouse user");
        when(sessions.fingerprint(token)).thenReturn("account-session");
        when(sessions.isAllowed(eq("account-session"), eq(false), eq(7L), any())).thenReturn(true);
        user = new SysUser();
        user.setUserId(7L);
        user.setUserCode("WAREHOUSE");
        user.setUserName("原姓名");
        user.setUserStatus("ENABLED");
        user.setDeletedFlag(0);
        user.setPasswordHash("must-never-be-returned");
        when(users.getUserById(7L)).thenReturn(user);
        when(users.updateProfile(eq(7L), anyString(), anyString(), anyString())).thenAnswer(call -> {
            user.setUserName(call.getArgument(1));
            user.setPhone(call.getArgument(2));
            user.setEmail(call.getArgument(3));
            return user;
        });
        mvc = MockMvcBuilders.standaloneSetup(new AccountController(users))
                .setControllerAdvice(new GlobalExceptionHandler())
                .addFilters(new JwtAuthenticationFilter(jwt, new ObjectMapper(), sessions)).build();
    }

    @Test
    void ordinaryUserCanReadOwnProfileWithoutExposingCredentials() throws Exception {
        mvc.perform(get("/user/profile").header("Authorization", "Bearer " + token))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.userId").value(7))
                .andExpect(jsonPath("$.data.passwordHash").doesNotExist());
        verify(users, never()).hasRole(any(), anyString());
    }

    @Test
    void bodyCannotSelectAnotherUserOrChangeAccountPrivileges() throws Exception {
        mvc.perform(put("/user/profile").header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"userId\":999,\"userName\":\" 新姓名 \",\"phone\":\" +86 13800000000 \",\"email\":\" demo@example.com \",\"roleIds\":[1],\"userCode\":\"ADMIN\",\"deptName\":\"admin\",\"passwordHash\":\"changed\",\"userStatus\":\"DISABLED\"}"))
                .andExpect(jsonPath("$.code").value(200))
                .andExpect(jsonPath("$.data.userId").value(7))
                .andExpect(jsonPath("$.data.userCode").value("WAREHOUSE"))
                .andExpect(jsonPath("$.data.userStatus").value("ENABLED"))
                .andExpect(jsonPath("$.data.userName").value("新姓名"))
                .andExpect(jsonPath("$.data.passwordHash").doesNotExist());
        verify(users).updateProfile(7L, "新姓名", "+86 13800000000", "demo@example.com");
        verify(users, never()).updateUser(any());
        verify(users, never()).getUserById(999L);
    }

    @Test
    void emptyOptionalFieldsAreSavedAsEmptyValues() throws Exception {
        mvc.perform(put("/user/profile").header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON)
                        .content("{\"userName\":\"姓名\",\"phone\":null,\"email\":\"  \"}"))
                .andExpect(jsonPath("$.code").value(200));
        verify(users).updateProfile(7L, "姓名", "", "");
    }

    @ParameterizedTest
    @ValueSource(strings = {
            "{\"userName\":\" \"}",
            "{\"userName\":\"姓名\",\"email\":\"bad-address\"}",
            "{\"userName\":\"姓名\",\"phone\":\"invalid\"}"
    })
    void invalidFieldsNeverReachPersistence(String body) throws Exception {
        mvc.perform(put("/user/profile").header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON).content(body))
                .andExpect(jsonPath("$.code").value(400));
        verify(users, never()).updateProfile(any(), anyString(), anyString(), anyString());
    }

    @Test
    void anonymousRequestsCannotReadOrUpdate() throws Exception {
        mvc.perform(get("/user/profile")).andExpect(jsonPath("$.code").value(702));
        mvc.perform(put("/user/profile").contentType(MediaType.APPLICATION_JSON).content("{}"))
                .andExpect(jsonPath("$.code").value(702));
        verifyNoInteractions(users);
    }

    @Test
    void disabledAndDeletedAccountsCannotReadOrUpdate() throws Exception {
        user.setUserStatus("DISABLED");
        mvc.perform(get("/user/profile").header("Authorization", "Bearer " + token))
                .andExpect(jsonPath("$.code").value(403));
        user.setUserStatus("ENABLED");
        user.setDeletedFlag(1);
        mvc.perform(put("/user/profile").header("Authorization", "Bearer " + token)
                        .contentType(MediaType.APPLICATION_JSON).content("{\"userName\":\"姓名\"}"))
                .andExpect(jsonPath("$.code").value(403));
        verify(users, never()).updateProfile(any(), anyString(), anyString(), anyString());
    }
}
