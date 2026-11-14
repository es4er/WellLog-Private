package com.upc.wms.remote.ws;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import com.upc.wms.remote.ws.auth.JwtAuthorizationClientInterceptor;
import com.upc.wms.remote.ws.auth.NoRedirectClientHttpRequestFactory;
import com.upc.wms.remote.ws.auth.NoRedirectHttpUrlConnectionMessageSender;
import com.upc.wms.remote.ws.auth.WsAuthTokenProvider;
import com.upc.wms.remote.ws.auth.WsAuthenticationException;
import com.upc.wms.remote.ws.client.InventoryWsClient;
import com.upc.wms.remote.ws.client.InventoryWsClientImpl;
import com.upc.wms.remote.ws.config.WebServiceClientConfig;
import com.upc.wms.remote.ws.dto.WsInventoryDetailDTO;
import com.upc.wms.remote.ws.endpoint.InventoryWsEndpoint;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.context.ApplicationContext;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.oxm.jaxb.Jaxb2Marshaller;
import org.springframework.ws.client.WebServiceIOException;
import org.springframework.ws.client.core.WebServiceTemplate;
import org.springframework.ws.soap.SoapMessageCreationException;
import org.springframework.ws.soap.client.SoapFaultClientException;
import org.springframework.web.client.RestTemplate;

import java.io.IOException;
import java.io.OutputStream;
import java.math.BigDecimal;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * 阶段二-D：Web Service 真实 HTTP SOAP 集成测试。
 *
 * <p>覆盖范围：</p>
 * <ul>
 *   <li>正式服务端集成验证：Spring 上下文启动、SOAP Endpoint 注册、WSDL HTTP 访问与 SOAP 1.1 契约核验、
 *       通过真实 InventoryWsClient 执行 SOAP 查询（真实 JAXB marshal -> HTTP 传输 -> unmarshal 全链路）、
 *       与 REST 只读接口 /inventory/list-with-detail 的结果一致性对照。</li>
 *   <li>JWT 认证链路：REST 登录获取 Token、WSDL GET 携带 Bearer、SOAP POST 由拦截器自动携带 Bearer；
 *       REST 与 SOAP 复用同一个 {@link WsAuthTokenProvider} 缓存。</li>
 *   <li>客户端协议边界验证：合法 SOAP 空响应、合法 SOAP 1.1 Fault、服务不可用、匿名请求被 JWT 过滤器拒绝。</li>
 * </ul>
 *
 * <p>边界验证使用独立的本地 WebServiceTemplate（不挂 JWT 拦截器），不依赖数据库与认证凭据；
 * 正式服务端集成验证使用 {@code @SpringBootTest(webEnvironment = RANDOM_PORT)} 启动真实运行中的 SOAP 服务端，
 * 所有请求均指向当前 RANDOM_PORT，不使用固定 8088 端口。</p>
 *
 * <p>凭据只从 {@code WS_AUTH_USERNAME} / {@code WS_AUTH_PASSWORD} 环境变量读取，绝不硬编码；
 * 真实联调还需要 {@code DB_PASSWORD}。缺失时相关用例通过 JUnit Assumption 标记 BLOCKED 并跳过，
 * 不伪造通过结果。</p>
 */
@SpringBootTest(
        webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
        properties = {
                // 测试专用 RMI 端口，避免与运行中的服务（1099/1100）冲突
                "rmi.server.registry-port=1097",
                "rmi.server.service-port=1106",
                "rmi.client.host=127.0.0.1",
                "rmi.client.registry-port=1097",
                "rmi.client.service-name=InventoryRmiQuery",
                // 启用 D-3-3 的 SOAP JWT 认证配置（拦截器 + 禁止重定向 Sender）
                "wms.webservice.client.auth.enabled=true"
        })
class InventoryWsIntegrationTest {

    private static final String SOAP_NAMESPACE = "http://ws.remote.wms.upc.com/";
    private static final String WSDL_PATH = "/inventory/ws/inventoryWs.wsdl";
    private static final String SOAP_PATH = "/inventory/ws";
    private static final String DEMO_ITEM_CODE = "DEMO-MAT-001";
    private static final String DEMO_BATCH_NO = "DEMO-BATCH-001";
    private static final String DEMO_LOCATION_CODE = "DEMO-A-01";
    private static final BigDecimal DEMO_AVAILABLE_QTY = BigDecimal.valueOf(20);
    private static final String UNREACHABLE_SOAP_URI = "http://127.0.0.1:59999/inventory/ws";

    private static final String SOAP_REQUEST_BODY = """
            <?xml version="1.0" encoding="UTF-8"?>
            <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                              xmlns:ws="http://ws.remote.wms.upc.com/">
                <soapenv:Body>
                    <ws:queryInventoryWithDetailRequest/>
                </soapenv:Body>
            </soapenv:Envelope>
            """;

    private static final String EMPTY_RESPONSE_BODY = """
            <?xml version="1.0" encoding="UTF-8"?>
            <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
                <soapenv:Body>
                    <queryInventoryWithDetailResponse xmlns="http://ws.remote.wms.upc.com/"/>
                </soapenv:Body>
            </soapenv:Envelope>
            """;

    private static final String SOAP_FAULT_BODY = """
            <?xml version="1.0" encoding="UTF-8"?>
            <soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
                <soapenv:Body>
                    <soapenv:Fault>
                        <faultcode>soapenv:Server</faultcode>
                        <faultstring>inventory demo fault</faultstring>
                    </soapenv:Fault>
                </soapenv:Body>
            </soapenv:Envelope>
            """;

    @LocalServerPort
    private int port;

    @Autowired
    private InventoryWsClient inventoryWsClient;

    @Autowired
    private WebServiceTemplate webServiceTemplate;

    @Autowired
    private WsAuthTokenProvider wsAuthTokenProvider;

    @Autowired
    private ObjectMapper objectMapper;

    @Autowired
    private ApplicationContext applicationContext;

    private final RestTemplate restTemplate = new RestTemplate();

    /** WSDL 请求使用禁止重定向的工厂，避免携带 JWT 时被 3xx 自动转发。 */
    private final RestTemplate noRedirectRestTemplate =
            new RestTemplate(new NoRedirectClientHttpRequestFactory());

    @BeforeEach
    void setUp() {
        webServiceTemplate.setDefaultUri(soapEndpoint());
    }

    @Test
    void springContextLoadsAndSoapServerBeansRegistered() {
        assertThat(applicationContext.getBeanNamesForType(WebServiceTemplate.class, true, true))
                .contains("inventoryWsWebServiceTemplate");
        assertThat(applicationContext.getBeanNamesForType(Jaxb2Marshaller.class, true, true))
                .contains("inventoryWsJaxb2Marshaller");
        assertThat(applicationContext.getBeanNamesForType(InventoryWsEndpoint.class, true, true))
                .contains("inventoryWsEndpoint");

        // D-3-3 认证装配：Provider 唯一，拦截器与禁止重定向 Sender 已注册并挂到模板
        assertThat(applicationContext.getBeansOfType(WsAuthTokenProvider.class))
                .as("WsAuthTokenProvider 必须唯一，不得重复注册")
                .hasSize(1);
        assertThat(applicationContext.getBeanNamesForType(JwtAuthorizationClientInterceptor.class, true, true))
                .contains("inventoryWsJwtAuthorizationInterceptor");
        assertThat(applicationContext.getBeanNamesForType(NoRedirectHttpUrlConnectionMessageSender.class, true, true))
                .contains("inventoryWsNoRedirectMessageSender");
        assertThat(webServiceTemplate.getInterceptors())
                .as("SOAP 客户端模板必须装配 JWT 拦截器")
                .isNotNull()
                .hasSize(1);
        assertThat(webServiceTemplate.getInterceptors()[0])
                .isInstanceOf(JwtAuthorizationClientInterceptor.class);
        assertThat(webServiceTemplate.getMessageSenders())
                .as("SOAP 客户端模板必须装配禁止重定向 Sender")
                .hasSize(1);
        assertThat(webServiceTemplate.getMessageSenders()[0])
                .isInstanceOf(NoRedirectHttpUrlConnectionMessageSender.class);
    }

    @Test
    void wsdlAccessibleOverHttpVerifiedSoap11BindingAndOperation() throws Exception {
        assumeRealChainAvailable();
        String bearer = bearerToken();

        HttpHeaders headers = new HttpHeaders();
        headers.set(HttpHeaders.AUTHORIZATION, bearer);
        ResponseEntity<String> wsdlResponse = noRedirectRestTemplate.exchange(
                baseUrl() + WSDL_PATH, HttpMethod.GET, new HttpEntity<>(headers), String.class);

        assertThat(wsdlResponse.getStatusCode().is2xxSuccessful())
                .as("WSDL GET 失败：HTTP %s", wsdlResponse.getStatusCode().value())
                .isTrue();
        String wsdl = wsdlResponse.getBody();
        assertThat(wsdl).as("WSDL 响应为空").isNotNull();
        assertNotJwtRejected(wsdl, "WSDL GET");
        assertThat(wsdl).contains("http://schemas.xmlsoap.org/wsdl/soap/");
        assertThat(wsdl).contains("http://schemas.xmlsoap.org/soap/http");
        assertThat(wsdl).contains(SOAP_NAMESPACE);
        assertThat(wsdl).contains("queryInventoryWithDetail");
    }

    @Test
    void anonymousWsdlRequestIsRejectedAs702AndNotTreatedAsSuccess() throws Exception {
        ResponseEntity<String> response = noRedirectRestTemplate.getForEntity(
                baseUrl() + WSDL_PATH, String.class);

        assertThat(response.getStatusCode().value())
                .as("匿名 WSDL 请求应返回 HTTP 200 的 JWT 错误包")
                .isEqualTo(200);
        String body = response.getBody();
        assertThat(body).as("匿名 WSDL 响应为空").isNotNull();
        JsonNode root = objectMapper.readTree(body);
        assertThat(root.path("code").asInt())
                .as("匿名 WSDL 请求未被 JWT 过滤器拒绝，响应=%s", body)
                .isEqualTo(702);
        assertThat(body)
                .as("不得把 702 错误包误判为 WSDL")
                .doesNotContain("wsdl:definitions")
                .doesNotContain("http://schemas.xmlsoap.org/wsdl/");
    }

    @Test
    void realSoapQueryViaInventoryWsClientReturnsDemoData() throws Exception {
        assumeRealChainAvailable();

        List<WsInventoryDetailDTO> result = querySoap();

        assertThat(result).isNotNull();
        WsInventoryDetailDTO demo = result.stream()
                .filter(dto -> DEMO_ITEM_CODE.equals(dto.getItemCode()))
                .findFirst()
                .orElseThrow(() -> new AssertionError("未查询到演示物料 " + DEMO_ITEM_CODE + " 的库存明细"));
        assertThat(demo.getBatchNo()).isEqualTo(DEMO_BATCH_NO);
        assertThat(demo.getLocationCode()).isEqualTo(DEMO_LOCATION_CODE);
        assertThat(demo.getAvailableQty()).isEqualByComparingTo(DEMO_AVAILABLE_QTY);
        assertThat(demo.getInventoryId()).isNotNull();
        assertThat(demo.getWarehouseId()).isNotNull();
        assertThat(demo.getLocationId()).isNotNull();
        assertThat(demo.getItemId()).isNotNull();
        assertThat(demo.getBatchId()).isNotNull();
        assertThat(demo.getItemName()).isNotNull();
        assertThat(demo.getOnhandQty()).isNotNull();
        assertThat(demo.getReservedQty()).isNotNull();
        assertThat(demo.getFrozenQty()).isNotNull();
        assertThat(demo.getInventoryStatus()).isNotNull();
    }

    @Test
    void soapQueryResultConsistentWithRestListWithDetail() throws Exception {
        assumeRealChainAvailable();
        String bearer = bearerToken();

        HttpHeaders restHeaders = new HttpHeaders();
        restHeaders.set(HttpHeaders.AUTHORIZATION, bearer);
        HttpEntity<Void> restEntity = new HttpEntity<>(restHeaders);
        ResponseEntity<String> restResponse = restTemplate.exchange(
                baseUrl() + "/inventory/list-with-detail", HttpMethod.GET, restEntity, String.class);
        assertThat(restResponse.getStatusCode().is2xxSuccessful())
                .as("REST 库存查询失败：HTTP %s", restResponse.getStatusCode().value())
                .isTrue();
        JsonNode restRoot = objectMapper.readTree(restResponse.getBody());
        assertThat(restRoot.get("code").asInt())
                .as("REST 库存查询失败：code=%s", restRoot.path("code").asInt())
                .isEqualTo(200);

        JsonNode restData = restRoot.get("data");
        assertThat(restData.isArray()).isTrue();
        List<WsInventoryDetailDTO> restList = new ArrayList<>();
        for (JsonNode vo : restData) {
            restList.add(objectMapper.convertValue(vo, WsInventoryDetailDTO.class));
        }

        List<WsInventoryDetailDTO> soapList = querySoap();

        Map<Long, WsInventoryDetailDTO> restByInventoryId = new HashMap<>();
        for (WsInventoryDetailDTO dto : restList) {
            if (dto.getInventoryId() != null) {
                restByInventoryId.put(dto.getInventoryId(), dto);
            }
        }
        for (WsInventoryDetailDTO soapDto : soapList) {
            WsInventoryDetailDTO restDto = restByInventoryId.get(soapDto.getInventoryId());
            assertThat(restDto)
                    .as("REST 未查询到 SOAP 返回的 inventoryId=%s 的库存明细", soapDto.getInventoryId())
                    .isNotNull();
            assertSameKeyFields(soapDto, restDto);
        }
        assertThat(restByInventoryId)
                .as("REST/SOAP 业务数据不一致：inventoryId 集合大小不同")
                .hasSize(soapList.size());
    }

    @Test
    void anonymousSoapRequestIsRejectedAs702AndNotTreatedAsSuccess() throws Exception {
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.TEXT_XML);
        headers.set("SOAPAction", "\"\"");
        ResponseEntity<String> rawResponse = restTemplate.postForEntity(
                baseUrl() + SOAP_PATH, new HttpEntity<>(SOAP_REQUEST_BODY, headers), String.class);

        assertThat(rawResponse.getStatusCode().value())
                .as("匿名 SOAP 请求应返回 HTTP 200 的 JWT 错误包")
                .isEqualTo(200);
        String rawBody = rawResponse.getBody();
        assertThat(rawBody).as("匿名 SOAP 响应为空").isNotNull();
        JsonNode root = objectMapper.readTree(rawBody);
        assertThat(root.path("code").asInt())
                .as("匿名 SOAP 请求未被 JWT 过滤器拒绝，响应=%s", rawBody)
                .isEqualTo(702);

        // 702 JSON 不得被 SOAP 客户端误判为空数据或成功
        InventoryWsClient anonymousClient = boundaryClient(soapEndpoint());
        assertThatThrownBy(anonymousClient::queryInventoryWithDetail)
                .as("702 JSON 不得被误判为 SOAP 成功")
                .isInstanceOf(SoapMessageCreationException.class)
                .hasMessageContaining("application/json");
    }

    @Test
    void emptySoapResponseReturnsEmptyList() throws Exception {
        HttpServer server = startLocalSoapServer(200, EMPTY_RESPONSE_BODY);
        try {
            InventoryWsClient boundaryClient = boundaryClient(
                    "http://127.0.0.1:" + server.getAddress().getPort() + SOAP_PATH);
            List<WsInventoryDetailDTO> result = boundaryClient.queryInventoryWithDetail();
            assertThat(result).isNotNull().isEmpty();
        } finally {
            server.stop(0);
        }
    }

    @Test
    void soapFaultOverHttpThrowsSoapFaultClientException() throws Exception {
        HttpServer server = startLocalSoapServer(500, SOAP_FAULT_BODY);
        try {
            InventoryWsClient boundaryClient = boundaryClient(
                    "http://127.0.0.1:" + server.getAddress().getPort() + SOAP_PATH);
            assertThatThrownBy(boundaryClient::queryInventoryWithDetail)
                    .isInstanceOf(SoapFaultClientException.class);
        } finally {
            server.stop(0);
        }
    }

    @Test
    void serviceUnavailableThrowsTransportException() {
        InventoryWsClient boundaryClient = boundaryClient(UNREACHABLE_SOAP_URI);
        assertThatThrownBy(boundaryClient::queryInventoryWithDetail)
                .isInstanceOf(WebServiceIOException.class);
    }

    private String baseUrl() {
        return "http://127.0.0.1:" + port;
    }

    private String soapEndpoint() {
        return baseUrl() + SOAP_PATH;
    }

    /**
     * 真实联调需要 REST 登录凭据与数据库。
     * 缺失时跳过并标记 BLOCKED，不读取、不打印变量值。
     */
    private static void assumeRealChainAvailable() {
        assumeTrue(hasText(System.getenv("WS_AUTH_USERNAME")),
                "BLOCKED: 缺少环境变量 WS_AUTH_USERNAME，无法执行真实认证联调");
        assumeTrue(hasText(System.getenv("WS_AUTH_PASSWORD")),
                "BLOCKED: 缺少环境变量 WS_AUTH_PASSWORD，无法执行真实认证联调");
        assumeTrue(hasText(System.getenv("DB_PASSWORD")),
                "BLOCKED: 缺少环境变量 DB_PASSWORD，真实登录与数据一致性校验需要数据库");
    }

    private static boolean hasText(String value) {
        return value != null && !value.isBlank();
    }

    /**
     * REST 与 SOAP 共用同一个 {@link WsAuthTokenProvider} Bean：
     * 此处获取的 Bearer 与 SOAP 拦截器使用同一缓存，不会重复登录。
     */
    private String bearerToken() {
        assumeRealChainAvailable();
        try {
            return wsAuthTokenProvider.authorizationHeaderFor(URI.create(soapEndpoint()));
        } catch (WsAuthenticationException e) {
            throw new AssertionError(
                    "登录失败：REST /user/login 未能获取 JWT（" + e.getMessage() + "）", e);
        }
    }

    /**
     * 真实 SOAP 调用，区分 JWT 认证失败与 SOAP 协议失败。
     */
    private List<WsInventoryDetailDTO> querySoap() {
        try {
            return inventoryWsClient.queryInventoryWithDetail();
        } catch (SoapMessageCreationException e) {
            if (String.valueOf(e.getMessage()).contains("application/json")) {
                throw new AssertionError(
                        "JWT 认证失败：SOAP 端点返回 JSON（可能为 702），未建立 SOAP 链路", e);
            }
            throw new AssertionError("SOAP 协议失败：响应无法解析", e);
        } catch (WsAuthenticationException e) {
            throw new AssertionError(
                    "JWT 认证失败：无法获取 Token（" + e.getMessage() + "）", e);
        }
    }

    /**
     * 若响应是 JWT 错误包（JSON code=702），明确失败，避免误判为 WSDL 获取成功。
     */
    private void assertNotJwtRejected(String body, String scene) {
        if (body == null) {
            return;
        }
        String trimmed = body.trim();
        if (!trimmed.startsWith("{")) {
            return;
        }
        try {
            JsonNode root = objectMapper.readTree(trimmed);
            if (root.path("code").asInt(0) == 702) {
                throw new AssertionError("JWT 认证失败：" + scene + " 返回 code=702（token无效或已过期）");
            }
        } catch (JsonProcessingException ignored) {
            // 非 JSON 内容，按 WSDL/SOAP 文本继续校验
        }
    }

    /**
     * 边界测试使用的独立模板：不挂 JWT 拦截器，避免缺少凭据或数据库时把协议边界用例全部 BLOCKED。
     */
    private InventoryWsClient boundaryClient(String endpoint) {
        WebServiceTemplate template = new WebServiceTemplate();
        template.setMarshaller(webServiceTemplate.getMarshaller());
        template.setUnmarshaller(webServiceTemplate.getUnmarshaller());
        template.setMessageFactory(webServiceTemplate.getMessageFactory());
        template.setMessageSender(new NoRedirectHttpUrlConnectionMessageSender());
        template.setDefaultUri(endpoint);
        return new InventoryWsClientImpl(template);
    }

    private void assertSameKeyFields(WsInventoryDetailDTO soapDto, WsInventoryDetailDTO restDto) {
        assertThat(soapDto.getInventoryId()).isEqualTo(restDto.getInventoryId());
        assertThat(soapDto.getWarehouseId()).isEqualTo(restDto.getWarehouseId());
        assertThat(soapDto.getLocationId()).isEqualTo(restDto.getLocationId());
        assertThat(soapDto.getItemId()).isEqualTo(restDto.getItemId());
        assertThat(soapDto.getBatchId()).isEqualTo(restDto.getBatchId());
        assertThat(soapDto.getItemCode()).isEqualTo(restDto.getItemCode());
        assertThat(soapDto.getItemName()).isEqualTo(restDto.getItemName());
        assertThat(soapDto.getBatchNo()).isEqualTo(restDto.getBatchNo());
        assertThat(soapDto.getLocationCode()).isEqualTo(restDto.getLocationCode());
        assertThat(soapDto.getOnhandQty()).isEqualByComparingTo(restDto.getOnhandQty());
        assertThat(soapDto.getAvailableQty()).isEqualByComparingTo(restDto.getAvailableQty());
        assertThat(soapDto.getReservedQty()).isEqualByComparingTo(restDto.getReservedQty());
        assertThat(soapDto.getFrozenQty()).isEqualByComparingTo(restDto.getFrozenQty());
        assertThat(soapDto.getInventoryStatus()).isEqualTo(restDto.getInventoryStatus());
    }

    private HttpServer startLocalSoapServer(int status, String responseBody) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 5);
        server.createContext("/", exchange -> respond(exchange, status, responseBody));
        server.start();
        return server;
    }

    private void respond(HttpExchange exchange, int status, String responseBody) throws IOException {
        byte[] bytes = responseBody.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "text/xml;charset=UTF-8");
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream outputStream = exchange.getResponseBody()) {
            outputStream.write(bytes);
        }
    }
}
