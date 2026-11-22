package com.upc.wms.dashboard;

import org.springframework.context.annotation.Configuration;
import org.springframework.web.socket.config.annotation.EnableWebSocket;
import org.springframework.web.socket.config.annotation.WebSocketConfigurer;
import org.springframework.web.socket.config.annotation.WebSocketHandlerRegistry;

@Configuration
@EnableWebSocket
public class OperationsScreenSocketConfig implements WebSocketConfigurer {
    private final OperationsScreenSocket socket;
    public OperationsScreenSocketConfig(OperationsScreenSocket socket) { this.socket = socket; }

    @Override
    public void registerWebSocketHandlers(WebSocketHandlerRegistry registry) {
        registry.addHandler(socket, "/ws/operations-screen")
                .setAllowedOriginPatterns("http://127.0.0.1:*", "http://localhost:*");
    }
}
