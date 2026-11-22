package com.upc.wms.controller;

import com.sun.net.httpserver.HttpServer;
import com.upc.wms.entity.SysUser;
import com.upc.wms.service.UserService;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.time.LocalDateTime;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class KnowledgeControllerTest {
    private final UserService users = mock(UserService.class);
    private final AtomicReference<String> forwardedRoles = new AtomicReference<>();
    private final AtomicReference<String> forwardedAccess = new AtomicReference<>();
    private final AtomicReference<String> forwardedQuery = new AtomicReference<>();
    private HttpServer upstream;
    private MockMvc mvc;
    private SysUser user;

    @BeforeEach
    void setup() throws Exception {
        upstream = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        upstream.createContext("/", exchange -> {
            forwardedRoles.set(exchange.getRequestHeaders().getFirst("X-Knowledge-Roles"));
            forwardedAccess.set(exchange.getRequestHeaders().getFirst("X-Knowledge-System-Access"));
            forwardedQuery.set(exchange.getRequestURI().getRawQuery());
            byte[] response = "{\"ok\":true}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, response.length);
            exchange.getResponseBody().write(response);
            exchange.close();
        });
        upstream.start();
        user = new SysUser();
        user.setUserId(1L);
        user.setUserStatus("ENABLED");
        user.setDeletedFlag(0);
        user.setCreatedAt(LocalDateTime.of(2026, 1, 1, 0, 0));
        when(users.getUserById(1L)).thenReturn(user);
        KnowledgeController controller = new KnowledgeController(users,
                "http://127.0.0.1:" + upstream.getAddress().getPort(), "test-knowledge-service-key-at-least-32-characters");
        mvc = MockMvcBuilders.standaloneSetup(controller).build();
    }

    @AfterEach
    void stop() { upstream.stop(0); }

    @Test
    void browserCannotForgeAdministratorOrOtherRoleHeaders() throws Exception {
        when(users.hasRole(1L, "WAREHOUSE")).thenReturn(true);
        mvc.perform(get("/api/knowledge/settings").requestAttr("userId", 1L)
                        .header("X-Knowledge-Roles", "ADMIN,INVENTORY")
                        .header("X-Knowledge-System-Access", "write"))
                .andExpect(status().isOk());
        assertEquals("WAREHOUSE", forwardedRoles.get());
        assertEquals("read", forwardedAccess.get());
    }

    @Test
    void administratorIdentityIsDerivedFromDatabaseRoles() throws Exception {
        when(users.hasRole(1L, "ADMIN")).thenReturn(true);
        mvc.perform(get("/api/knowledge/documents").requestAttr("userId", 1L)
                        .param("library", "role").param("roleCode", "INVENTORY"))
                .andExpect(status().isOk());
        assertEquals("ADMIN", forwardedRoles.get());
        assertEquals("write", forwardedAccess.get());
    }

    @Test
    void missingOrInvalidRoleSelectionIsRejectedBeforeForwarding() throws Exception {
        MockMultipartFile file = new MockMultipartFile("file", "policy.md", "text/markdown", "policy".getBytes());
        mvc.perform(multipart("/api/knowledge/documents").file(file).requestAttr("userId", 1L)
                        .param("library", "role"))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/knowledge/documents").requestAttr("userId", 1L)
                        .param("library", "role").param("roleCode", "invented"))
                .andExpect(status().isBadRequest());
        assertNull(forwardedRoles.get());
    }

    @Test
    void disabledAccountsCannotReachTheDocumentService() throws Exception {
        user.setUserStatus("DISABLED");
        mvc.perform(get("/api/knowledge/settings").requestAttr("userId", 1L))
                .andExpect(status().isForbidden());
        assertNull(forwardedRoles.get());
    }

    @Test
    void graphUsesTrustedRolesAndEncodesSearchAsData() throws Exception {
        when(users.hasRole(1L, "INVENTORY")).thenReturn(true);
        mvc.perform(get("/api/knowledge/graph").requestAttr("userId", 1L)
                        .param("library", "role").param("roleCode", "INVENTORY")
                        .param("q", "防水接头&roleCode=ADMIN").header("X-Knowledge-Roles", "ADMIN"))
                .andExpect(status().isOk());
        assertEquals("INVENTORY", forwardedRoles.get());
        String decoded = java.net.URLDecoder.decode(forwardedQuery.get(), StandardCharsets.UTF_8);
        assertTrue(decoded.contains("防水接头&roleCode=ADMIN"));
        assertTrue(forwardedQuery.get().contains("%26roleCode%3DADMIN"));
    }

    @Test
    void invalidGraphLimitsAndDocumentIdsNeverReachService() throws Exception {
        mvc.perform(get("/api/knowledge/graph").requestAttr("userId", 1L).param("limit", "301"))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/knowledge/graph").requestAttr("userId", 1L).param("q", "a".repeat(101)))
                .andExpect(status().isBadRequest());
        mvc.perform(get("/api/knowledge/graph").requestAttr("userId", 1L).param("documentId", "../private"))
                .andExpect(status().isNotFound());
        assertNull(forwardedRoles.get());
    }
}
