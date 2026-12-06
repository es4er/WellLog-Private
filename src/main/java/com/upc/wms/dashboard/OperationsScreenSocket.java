package com.upc.wms.dashboard;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.upc.wms.common.BusinessException;
import com.upc.wms.service.face.LoginSessionStore;
import com.upc.wms.util.JwtUtil;
import io.jsonwebtoken.Claims;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import org.springframework.stereotype.Component;
import org.springframework.web.socket.CloseStatus;
import org.springframework.web.socket.TextMessage;
import org.springframework.web.socket.WebSocketSession;
import org.springframework.web.socket.handler.ConcurrentWebSocketSessionDecorator;
import org.springframework.web.socket.handler.TextWebSocketHandler;

import java.io.IOException;
import java.time.Instant;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;

/** A connection carries no business data until its first-message JWT authentication succeeds. */
@Component
public class OperationsScreenSocket extends TextWebSocketHandler {
    private static final int REFRESH_MS = 5000;
    private final OperationsScreenService service;
    private final OperationsScreenAccess access;
    private final JwtUtil jwt;
    private final LoginSessionStore sessions;
    private final ObjectMapper json;
    private final Map<String, Connection> connections = new ConcurrentHashMap<>();
    private final AtomicLong sequence = new AtomicLong();
    private final ScheduledExecutorService executor = Executors.newScheduledThreadPool(2, task -> {
        Thread thread = new Thread(task, "operations-screen");
        thread.setDaemon(true);
        return thread;
    });

    public OperationsScreenSocket(OperationsScreenService service, OperationsScreenAccess access,
                                  JwtUtil jwt, LoginSessionStore sessions, ObjectMapper json) {
        this.service = service;
        this.access = access;
        this.jwt = jwt;
        this.sessions = sessions;
        this.json = json;
    }

    @PostConstruct
    public void start() { executor.scheduleWithFixedDelay(this::publishUpdates, 5, 5, TimeUnit.SECONDS); }

    @PreDestroy
    public void stop() {
        executor.shutdownNow();
        connections.values().forEach(connection -> close(connection, new CloseStatus(1001, "SERVER_STOPPING")));
        connections.clear();
    }

    @Override
    public void afterConnectionEstablished(WebSocketSession session) throws Exception {
        if (connections.size() >= 128) {
            session.close(new CloseStatus(1013, "BUSY"));
            return;
        }
        session.setTextMessageSizeLimit(8192);
        Connection connection = new Connection(new ConcurrentWebSocketSessionDecorator(session, 2000, 512 * 1024));
        connections.put(session.getId(), connection);
        connection.timeout = executor.schedule(() -> {
            if (connection.identity == null) close(connection, new CloseStatus(1008, "AUTH_REQUIRED"));
        }, 5, TimeUnit.SECONDS);
    }

    @Override
    protected void handleTextMessage(WebSocketSession session, TextMessage message) throws Exception {
        Connection connection = connections.get(session.getId());
        if (connection == null) return;
        try {
            if (message.getPayloadLength() > 8192) throw new BusinessException(400, "订阅消息过大");
            JsonNode request = json.readTree(message.getPayload());
            if (request == null || !request.isObject()) throw new BusinessException(400, "订阅消息格式错误");
            String type = request.path("type").asText();
            if (connection.identity == null) {
                if (!"authenticate".equals(type)) throw new BusinessException(401, "请先验证登录状态");
                authenticate(connection, request);
                return;
            }
            requireValid(connection.identity);
            switch (type) {
                case "subscribe" -> {
                    Selection selection = selection(request);
                    OperationsScreenSnapshot snapshot = service.snapshot(selection.warehouseId(), selection.range());
                    connection.selection = selection;
                    sendSnapshot(connection, snapshot);
                }
                case "ping" -> send(connection, Map.of("type", "pong"));
                default -> throw new BusinessException(400, "不支持的订阅消息");
            }
        } catch (BusinessException error) {
            sendError(connection, error.getCode(), error.getMessage());
            if (error.getCode() == 401 || error.getCode() == 403 || connection.identity == null) {
                close(connection, new CloseStatus(1008, "AUTH_REQUIRED"));
            }
        } catch (Exception error) {
            sendError(connection, connection.identity == null ? 401 : 500,
                    connection.identity == null ? "登录验证失败，请重新登录" : "暂时无法更新数据，请稍后重试");
            if (connection.identity == null) close(connection, new CloseStatus(1008, "AUTH_REQUIRED"));
        }
    }

    private void authenticate(Connection connection, JsonNode request) throws Exception {
        String token = request.path("token").asText();
        if (token.isBlank() || token.length() > 4096) throw new BusinessException(401, "缺少有效登录令牌");
        Claims claims;
        try { claims = jwt.parseToken(token); }
        catch (Exception error) { throw new BusinessException(401, "登录状态已失效，请重新登录"); }
        Long userId = claims.get("userId", Long.class);
        if (userId == null || claims.getExpiration() == null) throw new BusinessException(401, "登录令牌无效");
        Identity identity = new Identity(userId, sessions.fingerprint(token), JwtUtil.isFaceSession(claims),
                claims.getExpiration().getTime(), claims.getIssuedAt() == null ? null : claims.getIssuedAt().toInstant(),
                "inventory".equals(request.path("demoRole").asText()));
        requireValid(identity);
        Selection selection = selection(request);
        OperationsScreenSnapshot snapshot = service.snapshot(selection.warehouseId(), selection.range());
        connection.selection = selection;
        connection.identity = identity;
        if (connection.timeout != null) connection.timeout.cancel(false);
        send(connection, Map.of("type", "authenticated", "refreshInterval", REFRESH_MS));
        sendSnapshot(connection, snapshot);
    }

    private void requireValid(Identity identity) {
        if (identity.expiresAt() <= System.currentTimeMillis()
                || !sessions.isAllowed(identity.fingerprint(), identity.face(), identity.userId(), identity.issuedAt())) {
            throw new BusinessException(401, "登录状态已失效，请重新登录");
        }
        access.requireAccess(identity.userId(), identity.inventoryPreview());
    }

    private Selection selection(JsonNode request) {
        JsonNode warehouse = request.get("warehouseId");
        if (warehouse != null && !warehouse.isNull() && (!warehouse.isIntegralNumber() || !warehouse.canConvertToLong())) {
            throw new BusinessException(400, "请选择有效仓库");
        }
        Long warehouseId = warehouse == null || warehouse.isNull() ? null : warehouse.longValue();
        String range = request.has("range") ? request.path("range").asText() : "latest";
        OperationsScreenService.validateSelection(warehouseId, range);
        return new Selection(warehouseId, range);
    }

    void publishUpdates() {
        Map<Selection, OperationsScreenSnapshot> snapshots = new HashMap<>();
        for (Connection connection : connections.values()) {
            if (connection.identity == null) continue;
            try {
                if (!connection.socket.isOpen()) { connections.remove(connection.socket.getId()); continue; }
                requireValid(connection.identity);
                Selection selected = connection.selection;
                OperationsScreenSnapshot snapshot = snapshots.computeIfAbsent(selected,
                        key -> service.snapshot(key.warehouseId(), key.range()));
                sendSnapshot(connection, snapshot);
            } catch (BusinessException error) {
                sendError(connection, error.getCode(), error.getMessage());
                if (error.getCode() == 401 || error.getCode() == 403) close(connection, new CloseStatus(1008, "AUTH_EXPIRED"));
            } catch (Exception error) {
                sendError(connection, 503, "数据暂未更新，正在等待服务恢复");
            }
        }
    }

    private void sendSnapshot(Connection connection, OperationsScreenSnapshot snapshot) throws IOException {
        send(connection, Map.of("type", "snapshot", "sequence", sequence.incrementAndGet(), "data", snapshot));
    }
    private void send(Connection connection, Object payload) throws IOException {
        if (connection.socket.isOpen()) connection.socket.sendMessage(new TextMessage(json.writeValueAsString(payload)));
    }
    private void sendError(Connection connection, int code, String message) {
        try { send(connection, Map.of("type", "error", "code", code, "message", message)); }
        catch (Exception ignored) { close(connection, CloseStatus.SERVER_ERROR); }
    }
    private void close(Connection connection, CloseStatus status) {
        connections.remove(connection.socket.getId());
        if (connection.timeout != null) connection.timeout.cancel(false);
        try { connection.socket.close(status); } catch (IOException ignored) { }
    }
    @Override
    public void afterConnectionClosed(WebSocketSession session, CloseStatus status) {
        Connection connection = connections.remove(session.getId());
        if (connection != null && connection.timeout != null) connection.timeout.cancel(false);
    }
    @Override
    public void handleTransportError(WebSocketSession session, Throwable exception) {
        Connection connection = connections.get(session.getId());
        if (connection != null) close(connection, CloseStatus.SERVER_ERROR);
    }
    private record Identity(long userId, String fingerprint, boolean face, long expiresAt, Instant issuedAt, boolean inventoryPreview) {}
    private record Selection(Long warehouseId, String range) {}
    private static class Connection {
        final WebSocketSession socket;
        volatile Identity identity;
        volatile Selection selection;
        ScheduledFuture<?> timeout;
        Connection(WebSocketSession socket) { this.socket = socket; }
    }
}
