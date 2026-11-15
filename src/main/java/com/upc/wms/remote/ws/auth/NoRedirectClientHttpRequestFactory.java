package com.upc.wms.remote.ws.auth;

import org.springframework.http.client.SimpleClientHttpRequestFactory;

import java.io.IOException;
import java.net.HttpURLConnection;

/**
 * 禁止登录客户端跟随 HTTP 重定向。
 * 防止登录凭据被 3xx 响应转发到其他主机。
 * 其余连接配置完全沿用 {@link SimpleClientHttpRequestFactory}。
 */
public class NoRedirectClientHttpRequestFactory extends SimpleClientHttpRequestFactory {

    @Override
    protected void prepareConnection(HttpURLConnection connection, String httpMethod) throws IOException {
        super.prepareConnection(connection, httpMethod);
        connection.setInstanceFollowRedirects(false);
    }
}
