package com.upc.wms.remote.ws.auth;

/**
 * SOAP 客户端 JWT 鉴权异常。
 * 异常消息中不得包含用户名、密码或 Token。
 */
public class WsAuthenticationException extends RuntimeException {

    public WsAuthenticationException(String message) {
        super(message);
    }

    public WsAuthenticationException(String message, Throwable cause) {
        super(message, cause);
    }
}
