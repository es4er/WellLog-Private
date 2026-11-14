package com.upc.wms.remote.ws.auth;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import java.net.URI;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Arrays;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.stream.Collectors;

/**
 * 基于现有 /user/login 接口获取 JWT 的 SOAP 授权提供者。
 *
 * <p>第一版（v1）仅实现：exp 提前 60 秒主动刷新、按登录 origin 缓存、synchronized 单飞登录。
 * 不实现任何异常触发的缓存失效、不实现自动重试、不实现 702 响应体嗅探。</p>
 *
 * <p>安全约束：凭据仅来自 WS_AUTH_USERNAME / WS_AUTH_PASSWORD 环境变量；
 * 登录前校验协议、userinfo、query、fragment、主机允许列表与 HTTPS 要求；
 * 日志与异常不输出用户名、密码或 Token。</p>
 */
@Component
public class LoginApiWsAuthTokenProvider implements WsAuthTokenProvider {

    /** exp 缺失或无法解析时使用的保守 TTL。 */
    static final Duration FALLBACK_TTL = Duration.ofMinutes(5);

    private static final Set<String> LOOPBACK_HOSTS = Set.of("localhost", "127.0.0.1", "::1");

    private final String username;
    private final String password;
    private final String loginPath;
    private final Set<String> allowedHosts;
    private final long refreshAheadSeconds;
    private final ObjectMapper objectMapper;
    private final RestClient loginClient;

    /** 按登录 URI origin 区分缓存。 */
    private final Map<String, CachedToken> cache = new ConcurrentHashMap<>();
    private final Object loginLock = new Object();

    public LoginApiWsAuthTokenProvider(
            @Value("${WS_AUTH_USERNAME:}") String username,
            @Value("${WS_AUTH_PASSWORD:}") String password,
            @Value("${wms.webservice.client.auth.login-path:/user/login}") String loginPath,
            @Value("${wms.webservice.client.auth.allowed-hosts:localhost,127.0.0.1,::1}") String allowedHosts,
            @Value("${wms.webservice.client.auth.refresh-ahead-seconds:60}") long refreshAheadSeconds,
            @Value("${wms.webservice.client.auth.connect-timeout-ms:2000}") long connectTimeoutMs,
            @Value("${wms.webservice.client.auth.read-timeout-ms:5000}") long readTimeoutMs,
            ObjectMapper objectMapper) {
        this.username = username == null ? "" : username;
        this.password = password == null ? "" : password;
        this.loginPath = loginPath;
        this.allowedHosts = Arrays.stream(allowedHosts.split(","))
                .map(String::trim)
                .filter(host -> !host.isEmpty())
                .map(LoginApiWsAuthTokenProvider::normalizeHost)
                .collect(Collectors.toUnmodifiableSet());
        this.refreshAheadSeconds = refreshAheadSeconds;
        this.objectMapper = objectMapper;

        HttpClient httpClient = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofMillis(connectTimeoutMs))
                .followRedirects(HttpClient.Redirect.NEVER)
                .build();
        JdkClientHttpRequestFactory requestFactory = new JdkClientHttpRequestFactory(httpClient);
        requestFactory.setReadTimeout(Duration.ofMillis(readTimeoutMs));
        this.loginClient = RestClient.builder().requestFactory(requestFactory).build();
    }

    @Override
    public String authorizationHeaderFor(URI wsEndpoint) {
        requireCredentials();
        URI loginUri = loginUriFor(wsEndpoint);
        String cacheKey = originKey(loginUri);

        CachedToken cached = cache.get(cacheKey);
        if (isUsable(cached)) {
            return cached.headerValue();
        }
        synchronized (loginLock) {
            cached = cache.get(cacheKey);
            if (isUsable(cached)) {
                return cached.headerValue();
            }
            CachedToken fresh = login(loginUri);
            cache.put(cacheKey, fresh);
            return fresh.headerValue();
        }
    }

    /**
     * 仅供同包测试观察缓存过期时间，不参与业务逻辑。
     */
    Instant cachedExpiryFor(URI wsEndpoint) {
        CachedToken cached = cache.get(originKey(loginUriFor(wsEndpoint)));
        return cached == null ? null : cached.expiresAt();
    }

    private void requireCredentials() {
        if (username.isBlank() || password.isBlank()) {
            throw new IllegalStateException(
                    "未配置环境变量 WS_AUTH_USERNAME / WS_AUTH_PASSWORD，无法获取 SOAP 调用所需 JWT");
        }
    }

    private URI loginUriFor(URI wsEndpoint) {
        if (wsEndpoint == null) {
            throw new WsAuthenticationException("SOAP 端点 URI 不能为空");
        }
        String scheme = wsEndpoint.getScheme();
        String rawHost = wsEndpoint.getHost();
        if (scheme == null || rawHost == null || rawHost.isBlank()) {
            throw new WsAuthenticationException("SOAP 端点 URI 缺少协议或主机");
        }
        if (wsEndpoint.getUserInfo() != null) {
            throw new WsAuthenticationException("SOAP 端点 URI 禁止包含 userinfo");
        }
        if (wsEndpoint.getRawQuery() != null || wsEndpoint.getRawFragment() != null) {
            throw new WsAuthenticationException("SOAP 端点 URI 禁止包含 query 或 fragment");
        }
        String normalizedScheme = scheme.toLowerCase(Locale.ROOT);
        if (!"http".equals(normalizedScheme) && !"https".equals(normalizedScheme)) {
            throw new WsAuthenticationException("不支持的 SOAP 端点协议: " + normalizedScheme);
        }
        String host = normalizeHost(rawHost);
        boolean loopback = LOOPBACK_HOSTS.contains(host);
        if (!loopback && !allowedHosts.contains(host)) {
            throw new WsAuthenticationException("登录目标主机不在允许列表: " + host);
        }
        if (!"https".equals(normalizedScheme) && !loopback) {
            throw new WsAuthenticationException("非本机登录目标必须使用 HTTPS: " + host);
        }
        if (loginPath == null || !loginPath.startsWith("/") || loginPath.contains("://")) {
            throw new WsAuthenticationException("登录路径配置非法");
        }
        return URI.create(normalizedScheme + "://" + formatAuthority(host, wsEndpoint.getPort()) + loginPath);
    }

    private CachedToken login(URI loginUri) {
        Map<String, String> payload = new LinkedHashMap<>();
        payload.put("userCode", username);
        payload.put("password", password);

        String responseBody;
        try {
            responseBody = loginClient.post()
                    .uri(loginUri)
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(payload)
                    .exchange((request, response) -> {
                        int status = response.getStatusCode().value();
                        if (status < 200 || status >= 300) {
                            throw new WsAuthenticationException("登录失败：HTTP " + status);
                        }
                        return new String(response.getBody().readAllBytes(), StandardCharsets.UTF_8);
                    });
        } catch (WsAuthenticationException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new WsAuthenticationException("登录请求失败", e);
        }

        JsonNode root;
        try {
            root = objectMapper.readTree(responseBody);
        } catch (Exception e) {
            throw new WsAuthenticationException("登录响应解析失败", e);
        }
        int code = root.path("code").asInt(-1);
        if (code != 200) {
            throw new WsAuthenticationException("登录失败：code=" + code);
        }
        String token = root.path("data").path("token").asText("");
        if (token.isBlank()) {
            throw new WsAuthenticationException("登录响应缺少 data.token");
        }

        Instant issuedAt = Instant.now();
        return new CachedToken("Bearer " + token, resolveExpiry(token, issuedAt));
    }

    /**
     * 解析 JWT payload 中的 exp（不校验签名、不使用 JWT Secret）。
     * exp 缺失或非法时返回 5 分钟保守 TTL。
     */
    private Instant resolveExpiry(String token, Instant issuedAt) {
        String[] parts = token.split("\\.");
        if (parts.length >= 2) {
            try {
                byte[] payloadBytes = Base64.getUrlDecoder().decode(parts[1]);
                long exp = objectMapper.readTree(payloadBytes).path("exp").asLong(0L);
                if (exp > 0L) {
                    return Instant.ofEpochSecond(exp);
                }
            } catch (Exception ignored) {
                // exp 缺失或非法：回退到保守 TTL
            }
        }
        return issuedAt.plus(FALLBACK_TTL);
    }

    private boolean isUsable(CachedToken cached) {
        return cached != null
                && Instant.now().isBefore(cached.expiresAt().minusSeconds(refreshAheadSeconds));
    }

    private static String originKey(URI loginUri) {
        return loginUri.getScheme().toLowerCase(Locale.ROOT) + "://" + loginUri.getAuthority();
    }

    /**
     * 规范化主机名：统一小写，并去除 IPv6 字面量两侧的方括号。
     */
    static String normalizeHost(String host) {
        String value = host.toLowerCase(Locale.ROOT);
        if (value.startsWith("[") && value.endsWith("]")) {
            value = value.substring(1, value.length() - 1);
        }
        return value;
    }

    private static String formatAuthority(String host, int port) {
        String authority = host.contains(":") ? "[" + host + "]" : host;
        return port == -1 ? authority : authority + ":" + port;
    }

    private record CachedToken(String headerValue, Instant expiresAt) {
    }
}
