package com.upc.wms.remote.ws.auth;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.time.Instant;
import java.util.Base64;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowable;

/**
 * {@link LoginApiWsAuthTokenProvider} 单元测试。
 * 使用本地模拟 HTTP 服务，不依赖数据库，不执行任何库存写入。
 */
class LoginApiWsAuthTokenProviderTest {

    // 运行时随机生成的占位凭据，仅用于本地模拟服务，非任何真实账号
    private static final String USERNAME = "test-user-" + UUID.randomUUID();
    private static final String PASSWORD = "test-pass-" + UUID.randomUUID();
    private static final String DEFAULT_ALLOWED_HOSTS = "localhost,127.0.0.1,::1";

    private final List<HttpServer> servers = new CopyOnWriteArrayList<>();

    @AfterEach
    void stopServers() {
        servers.forEach(server -> server.stop(0));
        servers.clear();
    }

    // ---------------------------------------------------------------- 缓存与刷新

    @Test
    void firstCallLogsInAndReturnsBearerToken() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        String token = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 3600) + "}");
        HttpServer server = startLoginServer(200, loginResponse(token), logins);

        String header = provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(endpoint(server));

        assertThat(header).isEqualTo("Bearer " + token);
        assertThat(logins).hasValue(1);
    }

    @Test
    void consecutiveCallsReuseCachedToken() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        String token = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 3600) + "}");
        HttpServer server = startLoginServer(200, loginResponse(token), logins);
        LoginApiWsAuthTokenProvider provider = provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD);

        String first = provider.authorizationHeaderFor(endpoint(server));
        String second = provider.authorizationHeaderFor(endpoint(server));

        assertThat(first).isEqualTo("Bearer " + token);
        assertThat(second).isEqualTo(first);
        assertThat(logins).hasValue(1);
    }

    @Test
    void tokenNearExpiryTriggersRelogin() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        String token = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 30) + "}");
        HttpServer server = startLoginServer(200, loginResponse(token), logins);
        LoginApiWsAuthTokenProvider provider = provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD);

        provider.authorizationHeaderFor(endpoint(server));
        provider.authorizationHeaderFor(endpoint(server));

        assertThat(logins).hasValue(2);
    }

    @Test
    void expMissingUsesFiveMinuteFallbackTtl() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        String token = jwt("{\"sub\":\"demo-user\"}");
        HttpServer server = startLoginServer(200, loginResponse(token), logins);
        LoginApiWsAuthTokenProvider provider = provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD);

        provider.authorizationHeaderFor(endpoint(server));
        provider.authorizationHeaderFor(endpoint(server));

        assertThat(logins).hasValue(1);
        Instant expiry = provider.cachedExpiryFor(endpoint(server));
        Instant now = Instant.now();
        assertThat(expiry).isAfter(now.plus(Duration.ofMinutes(4)));
        assertThat(expiry).isBefore(now.plus(Duration.ofMinutes(5)).plusSeconds(5));
    }

    @Test
    void differentOriginsUseSeparateCacheEntries() throws Exception {
        AtomicInteger loginsA = new AtomicInteger();
        AtomicInteger loginsB = new AtomicInteger();
        String tokenA = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 3600) + ",\"instance\":\"A\"}");
        String tokenB = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 3600) + ",\"instance\":\"B\"}");
        HttpServer serverA = startLoginServer(200, loginResponse(tokenA), loginsA);
        HttpServer serverB = startLoginServer(200, loginResponse(tokenB), loginsB);
        LoginApiWsAuthTokenProvider provider = provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD);

        assertThat(provider.authorizationHeaderFor(endpoint(serverA))).isEqualTo("Bearer " + tokenA);
        assertThat(provider.authorizationHeaderFor(endpoint(serverB))).isEqualTo("Bearer " + tokenB);
        assertThat(provider.authorizationHeaderFor(endpoint(serverA))).isEqualTo("Bearer " + tokenA);

        assertThat(loginsA).hasValue(1);
        assertThat(loginsB).hasValue(1);
    }

    // ---------------------------------------------------------------- URI 安全校验

    @Test
    void userinfoInUriIsRejected() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        HttpServer server = startLoginServer(200, loginResponse(jwt("{}")), logins);
        URI uri = URI.create("http://user:pass@127.0.0.1:" + port(server) + "/inventory/ws");

        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD).authorizationHeaderFor(uri))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("userinfo");
        assertThat(logins).hasValue(0);
    }

    @Test
    void nonHttpSchemeIsRejected() {
        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(URI.create("ftp://127.0.0.1/inventory/ws")))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("协议");
    }

    @Test
    void nonLoopbackHttpIsRejected() {
        assertThatThrownBy(() -> provider("example.test", USERNAME, PASSWORD)
                .authorizationHeaderFor(URI.create("http://example.test/inventory/ws")))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("HTTPS");
    }

    @Test
    void hostOutsideAllowListIsRejected() {
        assertThatThrownBy(() -> provider("localhost", USERNAME, PASSWORD)
                .authorizationHeaderFor(URI.create("https://not-allowed.example/inventory/ws")))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("允许列表");
    }

    @Test
    void queryAndFragmentAreRejected() {
        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(URI.create("http://127.0.0.1:1/inventory/ws?x=1")))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("query");

        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(URI.create("http://127.0.0.1:1/inventory/ws#part")))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("fragment");
    }

    @Test
    void ipv6HostIsNormalized() {
        assertThat(LoginApiWsAuthTokenProvider.normalizeHost("[::1]")).isEqualTo("::1");
        assertThat(LoginApiWsAuthTokenProvider.normalizeHost("LOCALHOST")).isEqualTo("localhost");
        assertThat(LoginApiWsAuthTokenProvider.normalizeHost("127.0.0.1")).isEqualTo("127.0.0.1");
    }

    @Test
    void ipv6LoopbackUriPassesValidationBeforeConnecting() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        HttpServer server = startLoginServer(200, loginResponse(jwt("{}")), logins);
        URI uri = URI.create("http://[::1]:" + port(server) + "/inventory/ws");

        Throwable error = catchThrowable(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(uri));

        assertThat(error).isInstanceOf(WsAuthenticationException.class);
        assertThat(error.getMessage()).contains("登录请求失败");
        assertThat(logins).hasValue(0);
    }

    // ---------------------------------------------------------------- 登录失败与安全

    @Test
    void loginBusinessFailureIsReportedClearly() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        HttpServer server = startLoginServer(200, "{\"code\":500,\"message\":\"bad credentials\",\"data\":null}", logins);

        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(endpoint(server)))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("code=500");
    }

    @Test
    void httpRedirectIsNotFollowed() throws Exception {
        AtomicInteger redirectHits = new AtomicInteger();
        AtomicInteger targetHits = new AtomicInteger();
        HttpServer target = startLoginServer(200, loginResponse(jwt("{}")), targetHits);
        HttpServer redirector = startRedirectServer(
                "http://127.0.0.1:" + port(target) + "/user/login", redirectHits);

        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(endpoint(redirector)))
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessageContaining("HTTP 302");

        assertThat(redirectHits).hasValue(1);
        assertThat(targetHits).hasValue(0);
    }

    @Test
    void missingCredentialsFailWithExplicitMessage() {
        assertThatThrownBy(() -> provider(DEFAULT_ALLOWED_HOSTS, "", "")
                .authorizationHeaderFor(URI.create("http://127.0.0.1:1/inventory/ws")))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("WS_AUTH_USERNAME")
                .hasMessageContaining("WS_AUTH_PASSWORD");
    }

    @Test
    void exceptionMessagesDoNotLeakCredentials() throws Exception {
        AtomicInteger logins = new AtomicInteger();
        String token = jwt("{\"exp\":" + (Instant.now().getEpochSecond() + 3600) + "}");
        HttpServer server = startLoginServer(200, "{\"code\":401,\"message\":\"denied\",\"data\":null}", logins);

        Throwable error = catchThrowable(() -> provider(DEFAULT_ALLOWED_HOSTS, USERNAME, PASSWORD)
                .authorizationHeaderFor(endpoint(server)));

        assertThat(error).isInstanceOf(WsAuthenticationException.class);
        assertThat(error.getMessage())
                .doesNotContain(USERNAME)
                .doesNotContain(PASSWORD)
                .doesNotContain(token);
    }

    // ---------------------------------------------------------------- 辅助方法

    private LoginApiWsAuthTokenProvider provider(String allowedHosts, String username, String password) {
        return new LoginApiWsAuthTokenProvider(
                username,
                password,
                "/user/login",
                allowedHosts,
                60L,
                1000L,
                1000L,
                new ObjectMapper());
    }

    private HttpServer startLoginServer(int status, String responseBody, AtomicInteger counter) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/user/login", exchange -> {
            counter.incrementAndGet();
            byte[] bytes = responseBody.getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json;charset=UTF-8");
            exchange.sendResponseHeaders(status, bytes.length);
            try (OutputStream outputStream = exchange.getResponseBody()) {
                outputStream.write(bytes);
            }
        });
        server.start();
        servers.add(server);
        return server;
    }

    private HttpServer startRedirectServer(String location, AtomicInteger counter) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/user/login", exchange -> {
            counter.incrementAndGet();
            exchange.getResponseHeaders().set("Location", location);
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });
        server.start();
        servers.add(server);
        return server;
    }

    private static URI endpoint(HttpServer server) {
        return URI.create("http://127.0.0.1:" + port(server) + "/inventory/ws");
    }

    private static int port(HttpServer server) {
        return server.getAddress().getPort();
    }

    private static String loginResponse(String token) {
        return "{\"code\":200,\"message\":\"success\",\"data\":{\"token\":\"" + token + "\"}}";
    }

    private static String jwt(String payloadJson) {
        Base64.Encoder encoder = Base64.getUrlEncoder().withoutPadding();
        String header = encoder.encodeToString(
                "{\"alg\":\"HS256\",\"typ\":\"JWT\"}".getBytes(StandardCharsets.UTF_8));
        String payload = encoder.encodeToString(payloadJson.getBytes(StandardCharsets.UTF_8));
        return header + "." + payload + ".signature";
    }
}
