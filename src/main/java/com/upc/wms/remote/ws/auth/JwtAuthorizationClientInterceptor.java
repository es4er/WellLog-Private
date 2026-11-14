package com.upc.wms.remote.ws.auth;

import org.springframework.ws.client.WebServiceClientException;
import org.springframework.ws.client.support.interceptor.ClientInterceptorAdapter;
import org.springframework.ws.context.MessageContext;
import org.springframework.ws.transport.HeadersAwareSenderWebServiceConnection;
import org.springframework.ws.transport.WebServiceConnection;
import org.springframework.ws.transport.context.TransportContext;
import org.springframework.ws.transport.context.TransportContextHolder;

import java.io.IOException;
import java.net.URISyntaxException;

/**
 * SOAP HTTP 客户端鉴权拦截器。
 *
 * <p>在请求发送前通过传输层连接写入 {@code Authorization} 头，
 * 不修改 SOAP Envelope，也不修改 SAAJ MIME Header。</p>
 *
 * <p>v1 不实现 Token 失效、自动重试或 702 响应体嗅探；
 * 未覆写 {@code afterCompletion}，任何 SOAP Fault、网络异常、
 * 解析异常都不会触发 Token 缓存失效。</p>
 */
public class JwtAuthorizationClientInterceptor extends ClientInterceptorAdapter {

    private final WsAuthTokenProvider tokenProvider;

    public JwtAuthorizationClientInterceptor(WsAuthTokenProvider tokenProvider) {
        this.tokenProvider = tokenProvider;
    }

    @Override
    public boolean handleRequest(MessageContext messageContext) throws WebServiceClientException {
        TransportContext transportContext = TransportContextHolder.getTransportContext();
        if (transportContext == null) {
            return true;
        }
        WebServiceConnection connection = transportContext.getConnection();
        if (!(connection instanceof HeadersAwareSenderWebServiceConnection headersAwareConnection)) {
            // 非 HTTP 传输或连接不支持请求头：保持 SOAP 消息原样
            return true;
        }
        try {
            String authorizationHeader = tokenProvider.authorizationHeaderFor(connection.getUri());
            if (authorizationHeader != null && !authorizationHeader.isBlank()) {
                headersAwareConnection.addRequestHeader("Authorization", authorizationHeader);
            }
        } catch (URISyntaxException | IOException e) {
            throw new WsAuthenticationException("设置 SOAP 认证头失败", e);
        }
        return true;
    }
}
