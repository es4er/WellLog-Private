package com.upc.wms.remote.ws.auth;

import org.springframework.ws.transport.http.HttpUrlConnectionMessageSender;

import java.io.IOException;
import java.net.HttpURLConnection;

/**
 * 禁止 Spring-WS SOAP 客户端跟随 HTTP 重定向。
 * 防止 Authorization 头被 3xx 响应转发到其他主机。
 * 其余连接配置完全沿用 {@link HttpUrlConnectionMessageSender}。
 */
public class NoRedirectHttpUrlConnectionMessageSender extends HttpUrlConnectionMessageSender {

    @Override
    protected void prepareConnection(HttpURLConnection connection) throws IOException {
        super.prepareConnection(connection);
        connection.setInstanceFollowRedirects(false);
    }
}
