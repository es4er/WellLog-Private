package com.upc.wms.dashboard;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import io.jsonwebtoken.Claims;
import io.jsonwebtoken.Jwts;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketMessage;
import org.springframework.web.socket.WebSocketSession;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class OperationsScreenSocketTest {
    private final ObjectMapper json = new ObjectMapper();
    private final OperationsScreenService service = mock(OperationsScreenService.class);
    private final OperationsScreenAccess access = mock(OperationsScreenAccess.class);
    private final JwtUtil jwt = mock(JwtUtil.class);
    private final LoginSessionStore sessions = mock(LoginSessionStore.class);
    private final WebSocketSession session = mock(WebSocketSession.class);
    private final List<JsonNode> messages = new ArrayList<>();
    private OperationsScreenSocket socket;

    @BeforeEach
    void setup() throws Exception {
        when(session.getId()).thenReturn("screen-session");
        when(session.isOpen()).thenReturn(true);
        doAnswer(invocation -> {
            WebSocketMessage<?> message = invocation.getArgument(0);
            messages.add(json.readTree(message.getPayload().toString()));
            return null;
        }).when(session).sendMessage(any());
        Claims claims = Jwts.claims(Map.of("userId", 1L));
        claims.setExpiration(new Date(System.currentTimeMillis() + 60_000));
        when(jwt.parseToken("valid-token")).thenReturn(claims);
        when(sessions.fingerprint("valid-token")).thenReturn("fingerprint");
        when(sessions.isAllowed(eq("fingerprint"), eq(false), eq(1L), any())).thenReturn(true);
        when(service.snapshot(null, "latest")).thenReturn(snapshot(null, "latest"));
        socket = new OperationsScreenSocket(service, access, jwt, sessions, json);
        socket.afterConnectionEstablished(session);
    }

    @AfterEach
    void stop() { socket.stop(); }

    @Test
    void connectingDoesNotExposeAnyBusinessData() {
        assertTrue(messages.isEmpty());
        verifyNoInteractions(service, access);
    }

    @Test
    void subscriptionBeforeAuthenticationIsRejected() throws Exception {
        socket.handleTextMessage(session, new TextMessage("{\"type\":\"subscribe\"}"));
        assertEquals(401, messages.get(0).path("code").asInt());
        verifyNoInteractions(service);
        verify(session).close(argThat(status -> status.getCode() == 1008));
    }

    @Test
    void successfulAuthenticationStartsSnapshotsAndRegularUpdates() throws Exception {
        authenticate();
        assertEquals("authenticated", messages.get(0).path("type").asText());
        assertEquals("snapshot", messages.get(1).path("type").asText());
        socket.publishUpdates();
        assertEquals("snapshot", messages.get(2).path("type").asText());
        assertTrue(messages.get(2).path("sequence").asLong() > messages.get(1).path("sequence").asLong());
        verify(access, times(2)).requireAccess(1L, false);
    }

    @Test
    void anUnprivilegedTokenCannotObtainASnapshot() throws Exception {
        doThrow(new BusinessException(403, "forbidden")).when(access).requireAccess(1L, false);
        authenticate();
        assertEquals(403, messages.get(0).path("code").asInt());
        verifyNoInteractions(service);
    }

    @Test
    void revokingASessionStopsFurtherSnapshots() throws Exception {
        authenticate();
        when(sessions.isAllowed(eq("fingerprint"), eq(false), eq(1L), any())).thenReturn(false);
        socket.publishUpdates();
        assertEquals(401, messages.get(2).path("code").asInt());
        verify(service, times(1)).snapshot(null, "latest");
        verify(session).close(argThat(status -> status.getCode() == 1008));
    }

    @Test
    void aValidatedSubscriptionCanChangeWarehouseAndPeriod() throws Exception {
        authenticate();
        when(service.snapshot(2L, "30d")).thenReturn(snapshot(2L, "30d"));
        socket.handleTextMessage(session, new TextMessage("{\"type\":\"subscribe\",\"warehouseId\":2,\"range\":\"30d\"}"));
        assertEquals(2L, messages.get(2).path("data").path("warehouseId").asLong());
        assertEquals("30d", messages.get(2).path("data").path("range").asText());
    }

    @Test
    void invalidFiltersNeverReachTheDatabase() throws Exception {
        authenticate();
        socket.handleTextMessage(session, new TextMessage("{\"type\":\"subscribe\",\"warehouseId\":-1}"));
        assertEquals(400, messages.get(2).path("code").asInt());
        verify(service, times(1)).snapshot(null, "latest");
    }

    @Test
    void inventoryPreviewContextIsCheckedOnEveryUpdate() throws Exception {
        socket.handleTextMessage(session, new TextMessage(
                "{\"type\":\"authenticate\",\"token\":\"valid-token\",\"demoRole\":\"inventory\"}"));
        socket.publishUpdates();
        assertEquals("snapshot", messages.get(2).path("type").asText());
        verify(access, times(2)).requireAccess(1L, true);
    }

    @Test
    void aDifferentDemoRoleDoesNotGrantInventoryPreview() throws Exception {
        doThrow(new BusinessException(403, "forbidden")).when(access).requireAccess(1L, false);
        socket.handleTextMessage(session, new TextMessage(
                "{\"type\":\"authenticate\",\"token\":\"valid-token\",\"demoRole\":\"warehouse\"}"));
        assertEquals(403, messages.get(0).path("code").asInt());
        verifyNoInteractions(service);
    }

    private void authenticate() throws Exception {
        socket.handleTextMessage(session, new TextMessage("{\"type\":\"authenticate\",\"token\":\"valid-token\"}"));
    }
    private static OperationsScreenSnapshot snapshot(Long warehouse, String range) {
        return new OperationsScreenSnapshot("2026-11-21T20:00:00+08:00", warehouse, "warehouse", range,
                new OperationsScreenSnapshot.Period("2026-11-15", "2026-11-21", "7 days", false),
                List.of(), new OperationsScreenSnapshot.Summary(0, 0, 0, 0, 0, 0, BigDecimal.ZERO, 0, 0, 0, 0, 0, 0),
                List.of(), List.of(), List.of(), List.of(), List.of(), List.of());
    }
}
