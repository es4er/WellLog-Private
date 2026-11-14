package com.upc.wms.remote.ws.auth;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.upc.wms.remote.ws.client.InventoryWsClientImpl;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailRequest;
import com.upc.wms.remote.ws.dto.QueryInventoryWithDetailResponse;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.ResponseEntity;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.web.client.RestTemplate;
import org.springframework.ws.WebServiceMessage;
import org.springframework.ws.WebServiceMessageFactory;
import org.springframework.ws.client.WebServiceIOException;
import org.springframework.ws.client.core.WebServiceTemplate;
import org.springframework.ws.client.support.interceptor.ClientInterceptor;
import org.springframework.ws.context.DefaultMessageContext;
import org.springframework.ws.soap.SoapVersion;
import org.springframework.ws.soap.client.SoapFaultClientException;
import org.springframework.ws.soap.saaj.SaajSoapMessageFactory;
import org.springframework.ws.transport.HeadersAwareSenderWebServiceConnection;
import org.springframework.ws.transport.WebServiceConnection;
import org.springframework.ws.transport.context.DefaultTransportContext;
import org.springframework.ws.transport.context.TransportContextHolder;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.Base64;
import java.util.Collections;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.assertj.core.api.Assertions.catchThrowable;

/**
 * {@link JwtAuthorizationClientInterceptor} 以及重定向防护的集成测试。
 *
 * <p>测试使用本地 {@link HttpServer} 和 D-3-1 的
 * {@link LoginApiWsAuthTokenProvider}，不依赖真实数据库、不访问共享环境。</p>
 */
class JwtAuthorizationClientInterceptorTest {

    private static final String ENDPOINT_PATH = "/inventory/ws";
    private static final String SOAP_NS = "http://ws.remote.wms.upc.com/";

    private static final String EMPTY_RESPONSE = """
            <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:ws="%s">
              <soapenv:Body>
                <ws:queryInventoryWithDetailResponse/>
              </soapenv:Body>
            </soapenv:Envelope>
            """.formatted(SOAP_NS);

    private static final String SOAP_FAULT = """
            <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
              <soapenv:Body>
                <soapenv:Fault>
                  <faultcode>soapenv:Server</faultcode>
                  <faultstring>boom</faultstring>
                </soapenv:Fault>
              </soapenv:Body>
            </soapenv:Envelope>
            """;

    private final List<HttpServer> servers = new CopyOnWriteArrayList<>();

    @AfterEach
    void stopServers() {
        servers.forEach(server -> server.stop(0));
        servers.clear();
        TransportContextHolder.setTransportContext(null);
    }

    // ---------------------------------------------------------------- 正常鉴权

    @Test
    void sendsAuthorizationHeaderOnSoapHttpRequest() throws Exception {
        AtomicReference<String> authorization = new AtomicReference<>();
        AtomicReference<String> requestBody = new AtomicReference<>();
        HttpServer server = startServer(exchange -> {
            authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            requestBody.set(readBody(exchange));
            respond(exchange, 200, "text/xml;charset=UTF-8", EMPTY_RESPONSE);
        });

        StubTokenProvider provider = StubTokenProvider.returning("Bearer test-token-value");
        InventoryWsClientImpl client = clientFor(endpoint(server), provider);

        assertThat(client.queryInventoryWithDetail()).isEmpty();
        assertThat(authorization).hasValue("Bearer test-token-value");
        assertThat(provider.calls()).hasValue(1);
        assertThat(requestBody.get()).contains("queryInventoryWithDetailRequest");
    }

    @Test
    void doesNotWriteAuthorizationIntoSoapEnvelopeOrMimeHeaders() throws Exception {
        AtomicReference<String> authorization = new AtomicReference<>();
        AtomicReference<String> requestBody = new AtomicReference<>();
        AtomicReference<String> contentType = new AtomicReference<>();
        AtomicReference<String> mimeVersion = new AtomicReference<>();
        HttpServer server = startServer(exchange -> {
            authorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            contentType.set(exchange.getRequestHeaders().getFirst("Content-Type"));
            mimeVersion.set(exchange.getRequestHeaders().getFirst("MIME-Version"));
            requestBody.set(readBody(exchange));
            respond(exchange, 200, "text/xml;charset=UTF-8", EMPTY_RESPONSE);
        });

        StubTokenProvider provider = StubTokenProvider.returning("Bearer test-token-value");
        InventoryWsClientImpl client = clientFor(endpoint(server), provider);

        assertThat(client.queryInventoryWithDetail()).isEmpty();

        // 认证信息只出现在 HTTP 传输头
        assertThat(authorization).hasValue("Bearer test-token-value");

        // SOAP 消息保持 text/xml，不存在 multipart 或 MIME Header
        assertThat(contentType.get()).startsWith("text/xml");
        assertThat(contentType.get()).doesNotContain("multipart");
        assertThat(mimeVersion.get()).isNull();

        // Envelope 中没有 Authorization / Bearer
        String body = requestBody.get();
        assertThat(body).contains("queryInventoryWithDetailRequest");
        assertThat(body).doesNotContain("Authorization");
        assertThat(body).doesNotContain("Bearer");
        assertThat(body).doesNotContain("test-token-value");
    }

    @Test
    void providerFailurePropagatesAndRequestIsNotSent() throws Exception {
        AtomicInteger hits = new AtomicInteger();
        HttpServer server = startServer(exchange -> {
            hits.incrementAndGet();
            respond(exchange, 200, "text/xml;charset=UTF-8", EMPTY_RESPONSE);
        });

        WsAuthenticationException failure = new WsAuthenticationException("token unavailable");
        StubTokenProvider provider = StubTokenProvider.failing(failure);
        InventoryWsClientImpl client = clientFor(endpoint(server), provider);

        assertThatThrownBy(client::queryInventoryWithDetail)
                .isInstanceOf(WsAuthenticationException.class)
                .hasMessage("token unavailable");
        assertThat(hits).hasValue(0);
    }

    // ------------------------------------------------ 传输层 Header / 非 HTTP 传输

    @Test
    void writesAuthorizationOnlyToTransportConnection() {
        RecordingHeadersConnection connection = new RecordingHeadersConnection(URI.create("http://127.0.0.1:18080/inventory/ws"));
        StubTokenProvider provider = StubTokenProvider.returning("Bearer transport-token");
        JwtAuthorizationClientInterceptor interceptor = new JwtAuthorizationClientInterceptor(provider);

        DefaultMessageContext messageContext = new DefaultMessageContext(newSaajFactory());
        WebServiceMessage requestBefore = messageContext.getRequest();
        try {
            TransportContextHolder.setTransportContext(new DefaultTransportContext(connection));
            assertThat(interceptor.handleRequest(messageContext)).isTrue();
        } finally {
            TransportContextHolder.setTransportContext(null);
        }

        assertThat(connection.requestHeaders()).containsEntry("Authorization", "Bearer transport-token");
        assertThat(provider.calls()).hasValue(1);
        // 拦截器不会替换或重建 SOAP 请求消息
        assertThat(messageContext.getRequest()).isSameAs(requestBefore);
    }

    @Test
    void nonHeaderAwareConnectionIsLeftUntouched() {
        NonHeaderAwareConnection connection = new NonHeaderAwareConnection(URI.create("file:///tmp/inventory.soap"));
        StubTokenProvider provider = StubTokenProvider.returning("Bearer transport-token");
        JwtAuthorizationClientInterceptor interceptor = new JwtAuthorizationClientInterceptor(provider);

        boolean result;
        try {
            TransportContextHolder.setTransportContext(new DefaultTransportContext(connection));
            result = interceptor.handleRequest(new DefaultMessageContext(newSaajFactory()));
        } finally {
            TransportContextHolder.setTransportContext(null);
        }

        assertThat(result).isTrue();
        assertThat(provider.calls()).hasValue(0);
        assertThat(connection.sendCount()).isZero();
    }

    // ------------------------------------------------------ Fault / 网络异常不失效

    @Test
    void soapFaultDoesNotInvalidateCachedToken() throws Exception {
        AtomicInteger loginHits = new AtomicInteger();
        AtomicInteger soapHits = new AtomicInteger();
        String token = jwtWithExpiry(Instant.now().plusSeconds(3600));
        HttpServer server = startServer(exchange -> {
            if (exchange.getRequestURI().getPath().endsWith("/user/login")) {
                loginHits.incrementAndGet();
                respond(exchange, 200, "application/json",
                        "{\"code\":200,\"data\":{\"token\":\"" + token + "\"}}");
                return;
            }
            int hit = soapHits.incrementAndGet();
            if (hit == 1) {
                respond(exchange, 500, "text/xml;charset=UTF-8", SOAP_FAULT);
            } else {
                respond(exchange, 200, "text/xml;charset=UTF-8", EMPTY_RESPONSE);
            }
        });

        LoginApiWsAuthTokenProvider provider = realProvider();
        InventoryWsClientImpl client = clientFor(endpoint(server), provider);

        assertThatThrownBy(client::queryInventoryWithDetail)
                .isInstanceOf(SoapFaultClientException.class);

        // SOAP Fault 之后 Token 缓存仍然有效，不会重新登录
        assertThat(client.queryInventoryWithDetail()).isEmpty();
        assertThat(loginHits).hasValue(1);
        assertThat(soapHits).hasValue(2);
    }

    @Test
    void networkExceptionDoesNotInvalidateToken() throws Exception {
        int closedPort;
        try (ServerSocket socket = new ServerSocket(0)) {
            closedPort = socket.getLocalPort();
        }
        StubTokenProvider provider = StubTokenProvider.returning("Bearer offline-token");
        WebServiceTemplate template = newTemplate(provider);
        template.setDefaultUri("http://127.0.0.1:" + closedPort + ENDPOINT_PATH);
        InventoryWsClientImpl client = new InventoryWsClientImpl(template);

        // 每次调用只在发送前获取一次 Token；传输失败不会触发任何失效/重试动作
        assertThatThrownBy(client::queryInventoryWithDetail).isInstanceOf(WebServiceIOException.class);
        assertThat(provider.calls()).hasValue(1);

        assertThatThrownBy(client::queryInventoryWithDetail).isInstanceOf(WebServiceIOException.class);
        assertThat(provider.calls()).hasValue(2);
    }

    // ------------------------------------------------------------ 重定向防护

    @Test
    void soapRequestDoesNotFollowRedirectAndTargetReceivesNoCredentials() throws Exception {
        AtomicInteger targetHits = new AtomicInteger();
        AtomicReference<String> targetAuthorization = new AtomicReference<>();
        HttpServer target = startServer(exchange -> {
            targetHits.incrementAndGet();
            targetAuthorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            respond(exchange, 200, "text/xml;charset=UTF-8", EMPTY_RESPONSE);
        });

        AtomicInteger redirectHits = new AtomicInteger();
        AtomicReference<String> redirectAuthorization = new AtomicReference<>();
        HttpServer redirector = startServer(exchange -> {
            redirectHits.incrementAndGet();
            redirectAuthorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
            exchange.getResponseHeaders().add("Location", endpoint(target) + "/redirected");
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });

        StubTokenProvider provider = StubTokenProvider.returning("Bearer redirect-token");
        InventoryWsClientImpl client = clientFor(endpoint(redirector), provider);

        Throwable error = catchThrowable(client::queryInventoryWithDetail);

        assertThat(error)
                .as("302 响应没有可解析的 SOAP Body，客户端必须失败")
                .isNotNull();
        // 原始请求携带认证信息，但不会被转发到重定向目标
        assertThat(redirectHits).hasValue(1);
        assertThat(redirectAuthorization).hasValue("Bearer redirect-token");
        assertThat(targetHits).hasValue(0);
        assertThat(targetAuthorization.get()).isNull();
    }

    @Test
    void noRedirectClientHttpRequestFactoryDoesNotFollowRedirects() throws Exception {
        AtomicInteger targetHits = new AtomicInteger();
        HttpServer target = startServer(exchange -> {
            targetHits.incrementAndGet();
            respond(exchange, 200, "text/plain", "target");
        });

        AtomicInteger redirectHits = new AtomicInteger();
        HttpServer redirector = startServer(exchange -> {
            redirectHits.incrementAndGet();
            exchange.getResponseHeaders().add("Location", endpoint(target) + "/target");
            exchange.sendResponseHeaders(302, -1);
            exchange.close();
        });

        RestTemplate restTemplate = new RestTemplate(new NoRedirectClientHttpRequestFactory());

        ResponseEntity<String> response = restTemplate.getForEntity(endpoint(redirector), String.class);

        assertThat(response.getStatusCode().value()).isEqualTo(HttpURLConnection.HTTP_MOVED_TEMP);
        assertThat(redirectHits).hasValue(1);
        assertThat(targetHits).hasValue(0);
    }

    // ---------------------------------------------------------------- helpers

    private InventoryWsClientImpl clientFor(String endpoint, WsAuthTokenProvider provider) {
        WebServiceTemplate template = newTemplate(provider);
        template.setDefaultUri(endpoint);
        return new InventoryWsClientImpl(template);
    }

    private WebServiceTemplate newTemplate(WsAuthTokenProvider provider) {
        WebServiceTemplate template = new WebServiceTemplate();
        template.setMarshaller(newMarshaller());
        template.setUnmarshaller(newMarshaller());
        template.setMessageFactory(newSaajFactory());
        template.setMessageSender(new NoRedirectHttpUrlConnectionMessageSender());
        template.setInterceptors(new ClientInterceptor[]{new JwtAuthorizationClientInterceptor(provider)});
        return template;
    }

    private static Jaxb2Marshaller newMarshaller() {
        Jaxb2Marshaller marshaller = new Jaxb2Marshaller();
        marshaller.setClassesToBeBound(
                QueryInventoryWithDetailRequest.class,
                QueryInventoryWithDetailResponse.class,
                WsInventoryDetailDTO.class);
        try {
            marshaller.afterPropertiesSet();
        } catch (Exception e) {
            throw new IllegalStateException("JAXB Marshaller 初始化失败", e);
        }
        return marshaller;
    }

    private static SaajSoapMessageFactory newSaajFactory() {
        SaajSoapMessageFactory factory = new SaajSoapMessageFactory();
        factory.setSoapVersion(SoapVersion.SOAP_11);
        factory.afterPropertiesSet();
        return factory;
    }

    private static LoginApiWsAuthTokenProvider realProvider() {
        return new LoginApiWsAuthTokenProvider(
                "it-user-" + UUID.randomUUID(),
                "it-pass-" + UUID.randomUUID(),
                "/user/login",
                "localhost,127.0.0.1,::1",
                60L,
                2000L,
                5000L,
                new ObjectMapper());
    }

    private static String jwtWithExpiry(Instant expiry) {
        Base64.Encoder encoder = Base64.getUrlEncoder().withoutPadding();
        String header = encoder.encodeToString("{\"alg\":\"HS256\"}".getBytes(StandardCharsets.UTF_8));
        String payload = encoder.encodeToString(
                ("{\"exp\":" + expiry.getEpochSecond() + "}").getBytes(StandardCharsets.UTF_8));
        return header + "." + payload + ".signature";
    }

    private static String endpoint(HttpServer server) {
        return "http://127.0.0.1:" + server.getAddress().getPort() + ENDPOINT_PATH;
    }

    private HttpServer startServer(ExchangeHandler handler) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            try (exchange) {
                handler.handle(exchange);
            } catch (RuntimeException e) {
                throw e;
            } catch (Exception e) {
                throw new IllegalStateException("模拟服务处理失败", e);
            }
        });
        server.start();
        servers.add(server);
        return server;
    }

    private static String readBody(HttpExchange exchange) throws IOException {
        try (InputStream in = exchange.getRequestBody()) {
            return new String(in.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    private static void respond(HttpExchange exchange, int status, String contentType, String body)
            throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().add("Content-Type", contentType);
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    @FunctionalInterface
    private interface ExchangeHandler {
        void handle(HttpExchange exchange) throws Exception;
    }

    /** 记录传输层请求头的假连接。 */
    private static final class RecordingHeadersConnection implements HeadersAwareSenderWebServiceConnection {

        private final URI uri;
        private final Map<String, String> requestHeaders = new LinkedHashMap<>();

        private RecordingHeadersConnection(URI uri) {
            this.uri = uri;
        }

        @Override
        public void addRequestHeader(String name, String value) {
            requestHeaders.put(name, value);
        }

        @Override
        public Iterator<String> getResponseHeaderNames() {
            return Collections.emptyIterator();
        }

        @Override
        public Iterator<String> getResponseHeaders(String name) {
            return Collections.emptyIterator();
        }

        @Override
        public void send(WebServiceMessage message) {
        }

        @Override
        public WebServiceMessage receive(WebServiceMessageFactory messageFactory) {
            return null;
        }

        @Override
        public URI getUri() {
            return uri;
        }

        @Override
        public boolean hasError() {
            return false;
        }

        @Override
        public String getErrorMessage() {
            return null;
        }

        @Override
        public void close() {
        }

        private Map<String, String> requestHeaders() {
            return requestHeaders;
        }
    }

    /** 不支持 Header 的非 HTTP 连接。 */
    private static final class NonHeaderAwareConnection implements WebServiceConnection {

        private final URI uri;
        private final AtomicInteger sendCount = new AtomicInteger();

        private NonHeaderAwareConnection(URI uri) {
            this.uri = uri;
        }

        @Override
        public void send(WebServiceMessage message) {
            sendCount.incrementAndGet();
        }

        @Override
        public WebServiceMessage receive(WebServiceMessageFactory messageFactory) {
            return null;
        }

        @Override
        public URI getUri() {
            return uri;
        }

        @Override
        public boolean hasError() {
            return false;
        }

        @Override
        public String getErrorMessage() {
            return null;
        }

        @Override
        public void close() {
        }

        private int sendCount() {
            return sendCount.get();
        }
    }

    /** 可记录调用次数的 Token Provider。 */
    private static final class StubTokenProvider implements WsAuthTokenProvider {

        private final AtomicInteger calls = new AtomicInteger();
        private final String header;
        private final WsAuthenticationException failure;

        private StubTokenProvider(String header, WsAuthenticationException failure) {
            this.header = header;
            this.failure = failure;
        }

        private static StubTokenProvider returning(String header) {
            return new StubTokenProvider(header, null);
        }

        private static StubTokenProvider failing(WsAuthenticationException failure) {
            return new StubTokenProvider(null, failure);
        }

        @Override
        public String authorizationHeaderFor(URI wsEndpoint) {
            calls.incrementAndGet();
            if (failure != null) {
                throw failure;
            }
            return header;
        }

        private AtomicInteger calls() {
            return calls;
        }
    }
}
