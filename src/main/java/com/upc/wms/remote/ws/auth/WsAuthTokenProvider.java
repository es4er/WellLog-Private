package com.upc.wms.remote.ws.auth;

import java.net.URI;

/**
 * SOAP 调用所需的 JWT 授权提供者。
 * 仅负责返回 Authorization 头值，不负责 Header 注入（由客户端拦截器完成）。
 */
public interface WsAuthTokenProvider {

    /**
     * 获取访问指定 SOAP 端点所需的 Authorization 头值。
     *
     * @param wsEndpoint SOAP 端点 URI，用于派生登录地址与缓存键
     * @return 形如 "Bearer {token}" 的头值，永不为 null
     */
    String authorizationHeaderFor(URI wsEndpoint);
}
