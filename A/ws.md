# Web Service 功能（任务 4）技术文档

> 本文档基于当前工作区实际代码、测试文件与配置整理，内容与实现保持一致，不虚构实现，不包含任何真实密码、Token、密码哈希或 `infra/.env` 内容。
>
> **证据口径**：本文中的 35 个单元测试、9 个集成测试及 44/44 结果为文档历史记录；当前工作区未保留 `target/surefire-reports`，本次文档整理未重新执行测试。源码用例数量可通过测试源码核实。

---

## 1. 功能目标与技术方案

### 1.1 功能目标

在 WellLog WMS 中通过 Web Service 提供**库存明细查询**能力，使外部系统或本系统内部组件可以通过标准的 SOAP 协议远程查询库存明细；同时为 SOAP 客户端调用集成 **JWT 认证**，确保只有经过认证的请求才能访问服务端 SOAP 接口。

核心设计约束：

- 服务端仅暴露**只读**库存明细查询，不触碰任何库存写入逻辑。
- 客户端只通过 SOAP 远程查询，同样不涉及库存写入。
- 认证凭据只从环境变量读取，不硬编码在代码或配置中。

### 1.2 技术方案

| 技术点 | 选型与用途 |
|---|---|
| SOAP 协议 | SOAP 1.1 |
| Web Service 框架 | Spring Web Services（Spring-WS），基于 `spring-boot-starter-web-services` |
| 契约定义 | XSD（`wsdl/InventoryWsService.xsd`），由 `DefaultWsdl11Definition` 自动生成 WSDL |
| 编解码 | Jakarta JAXB（`@XmlRootElement`、`@XmlElement`、`@XmlJavaTypeAdapter`） |
| 服务端 | `@Endpoint` + `@PayloadRoot` + `@ResponsePayload` |
| 客户端 | Spring `WebServiceTemplate` + `Jaxb2Marshaller` |
| 认证 | REST `/user/login` 换取 JWT → HTTP `Authorization: Bearer` 头 → 服务端 `JwtAuthenticationFilter` 校验 |

### 1.3 整体架构

```
+---------------------+                 +---------------------+
|      客户端          |                 |      服务端          |
|---------------------|                 |---------------------|
| InventoryWsClient   |  SOAP 1.1        | InventoryWsEndpoint |
|   (接口)            | ---------------> |   @PayloadRoot      |
| InventoryWsClientImpl|   HTTP POST      |        |            |
| WebServiceTemplate  |  /inventory/ws   |        v            |
|  + Marshaller       |  (Authorization) | InventoryService    |
|  + JWT 拦截器        |                 |  queryInventoryWithDetail()
|  + 禁止重定向 Sender |                 |        v            |
+---------------------+                 | InvInventoryDetailVO |
        |                                |   -> WsInventoryDetailDTO
        |  REST /user/login              +---------------------+
        +-----------------> UserController -> UserServiceImpl -> 签发 JWT
```

- 服务端将已有的 `InventoryService.queryInventoryWithDetail()` 结果转换为 SOAP 契约 DTO。
- 客户端通过 `WebServiceTemplate` 编解码，向服务端发起 SOAP 请求。
- 认证环节：客户端先经 `/user/login` 获取 JWT，再由拦截器注入 `Authorization` 头。

### 1.4 改造前后对比

| 维度 | 改造前 | 改造后 | 证据/说明 |
|---|---|---|---|
| 调用方式 | REST `GET /inventory/list-with-detail` | SOAP `POST /inventory/ws` | 源码与 XSD |
| 协议与数据 | HTTP + JSON | SOAP 1.1 + XML | `InventoryWsService.xsd` |
| 服务端入口 | `InventoryController` | `InventoryWsEndpoint` | `@Endpoint` / `@PayloadRoot` |
| 客户端入口 | 无 SOAP 客户端 | `InventoryWsClientImpl` | `WebServiceTemplate` |
| 数据形态 | `InvInventoryDetailVO` JSON | `WsInventoryDetailDTO` XML | JAXB 映射 |
| 认证 | 现有 JWT 过滤器 | SOAP 客户端 JWT + 服务端 `JwtAuthenticationFilter` | D-3 认证链路 |
| 业务复用 | `InventoryService.queryInventoryWithDetail()` | 同一只读方法 | 未新增库存业务逻辑 |
| 生产接入 | 原 REST Controller 链路 | SOAP 服务端已注册；SOAP 客户端未接入 Controller | 全仓检索未发现业务调用 |
| 性能数据 | 无 | 待测 | 无真实测量 |

---

## 2. 服务端实现（2-B）

### 2.1 Endpoint

`InventoryWsEndpoint`（`com.upc.wms.remote.ws.endpoint`）：

- 标注 `@Endpoint`。
- 通过 `@PayloadRoot(localPart = "queryInventoryWithDetailRequest", namespace = "http://ws.remote.wms.upc.com/")` 绑定 SOAP 请求。
- 方法 `queryInventoryWithDetail` 使用 `@RequestPayload` / `@ResponsePayload`。

处理流程：

1. 调用 `InventoryService.queryInventoryWithDetail()`，得到 `List<InvInventoryDetailVO>`。
2. 逐条转换为 `WsInventoryDetailDTO`（字段一一映射）。
3. 返回 `QueryInventoryWithDetailResponse`。

### 2.2 请求 / 响应 DTO

- `QueryInventoryWithDetailRequest`：无参数的请求根元素，`@XmlRootElement(name = "queryInventoryWithDetailRequest", namespace = "http://ws.remote.wms.upc.com/")`。
- `QueryInventoryWithDetailResponse`：响应根元素 `queryInventoryWithDetailResponse`，使用 `@XmlElementWrapper` + `@XmlElement` 定义可重复的 `inventoryDetail` 元素。
- `WsInventoryDetailDTO`：库存明细传输 DTO，字段与 `InvInventoryDetailVO` 一一对应：
  - 主键与关联 ID：`inventoryId`、`warehouseId`、`locationId`、`itemId`、`batchId`
  - 业务字段：`itemCode`、`itemName`、`batchNo`、`locationCode`
  - 数量字段：`onhandQty`、`availableQty`、`reservedQty`、`frozenQty`（`BigDecimal`）
  - 状态与时间：`inventoryStatus`、`lastTxnAt`（`LocalDateTime`）
- `LocalDateTimeAdapter`：`XmlAdapter<String, LocalDateTime>`，使用 `DateTimeFormatter.ISO_LOCAL_DATE_TIME` 将 `LocalDateTime` 与 `xs:dateTime` 相互转换。

### 2.3 XSD 契约

`wsdl/InventoryWsService.xsd`：

- `targetNamespace` 与 `elementFormDefault="qualified"` 均为 `http://ws.remote.wms.upc.com/`。
- 请求元素：`queryInventoryWithDetailRequest`（无参数复杂类型）。
- 响应元素：`queryInventoryWithDetailResponse`，内含 `inventoryDetail`（`minOccurs="0" maxOccurs="unbounded"`）。
- `WsInventoryDetailDTO` 复杂类型字段类型：`xs:long`、`xs:string`、`xs:decimal`、`xs:dateTime`。

### 2.4 WSDL 配置

`WebServiceConfig`（`com.upc.wms.remote.ws.config`）：

- `inventoryWsSchema()`：`SimpleXsdSchema`，从 `classpath:wsdl/InventoryWsService.xsd` 加载。
- `inventoryWs()`：`DefaultWsdl11Definition`，设置：
  - `portTypeName = InventoryWsServicePortType`
  - `serviceName = InventoryWsService`
  - `targetNamespace = http://ws.remote.wms.upc.com/`
  - `setCreateSoap11Binding(true)`、`setCreateSoap12Binding(false)`（仅 SOAP 1.1）

### 2.5 与 InventoryService 集成

- Endpoint 直接注入 `InventoryService`，仅调用其只读方法 `queryInventoryWithDetail()`（返回 `List<InvInventoryDetailVO>`，无参数）。
- 没有新增任何库存业务逻辑，也没有调用库存写入方法，业务查询完全复用现有服务。

---

## 3. 客户端实现（2-C）

### 3.1 接口与实现

- `InventoryWsClient`（接口）：`List<WsInventoryDetailDTO> queryInventoryWithDetail();`
- `InventoryWsClientImpl`（`@Service`）：
  - 注入 `WebServiceTemplate`。
  - 构造空的 `QueryInventoryWithDetailRequest`。
  - 调用 `webServiceTemplate.marshalSendAndReceive(defaultUri, request)`。
  - 将返回值强转为 `QueryInventoryWithDetailResponse`，取出 `inventoryDetail` 列表；响应或列表为 null 时返回空列表。

### 3.2 WebServiceTemplate 与 Marshaller

`WebServiceClientConfig`（`com.upc.wms.remote.ws.config`）：

- `inventoryWsJaxb2Marshaller()`：`Jaxb2Marshaller`，绑定 `QueryInventoryWithDetailRequest`、`QueryInventoryWithDetailResponse`、`WsInventoryDetailDTO`。
- `inventoryWsWebServiceTemplate()`：
  - 设置 Marshaller / Unmarshaller。
  - 设置 `SaajSoapMessageFactory`，`SoapVersion.SOAP_11`，并显式 `afterPropertiesSet()`。
  - 设置 `defaultUri`。
  - 认证启用时挂载禁止重定向 Sender 与 JWT 拦截器（见第 4 章）。

### 3.3 服务地址配置

- 配置项 `wms.webservice.client.default-uri`，默认值 `http://localhost:8088/inventory/ws`。
- 客户端把该地址作为 SOAP 请求的目标端点。
- **生产接入现状**：`InventoryWsClientImpl` 已注册为 Spring `@Service`，但当前未被 `InventoryController` 或其他生产业务代码调用；SOAP 客户端调用主要出现在集成测试中，不能表述为“已替换现有 REST 查询入口”。

---

## 4. JWT 认证集成（D-3-1 至 D-3-4）

### 4.1 Token Provider（D-3-1）

`LoginApiWsAuthTokenProvider`（实现 `WsAuthTokenProvider`）：

- 凭据来源：`@Value("${WS_AUTH_USERNAME:}")`、`@Value("${WS_AUTH_PASSWORD:}")`。
- 登录前安全校验：协议仅 `http`/`https`、禁止 `userinfo`、禁止 `query`/`fragment`、主机允许列表、非本机必须 `https`、登录路径合法性。
- 登录 URI 派生：由 SOAP 端点 origin + `login-path`（默认 `/user/login`）构造。
- 缓存：按登录 URI origin 分桶，`ConcurrentHashMap` + `synchronized` 单飞登录。
- 提前刷新：`exp` 前 `refresh-ahead-seconds`（默认 60 秒）内视为需要重新登录。
- TTL 解析：解码 JWT payload 的 `exp`；缺失或非法时使用 5 分钟兜底 TTL（不校验签名，仅用于客户端 TTL 判断）。
- 登录请求：`RestClient` + JDK `HttpClient`，`Redirect.NEVER`，连接/读取超时可配置。
- 返回值：`"Bearer " + token`。
- 安全：`WsAuthenticationException` 的消息不包含用户名、密码或 Token。

### 4.2 JWT HTTP Header 拦截器（D-3-2）

`JwtAuthorizationClientInterceptor`（继承 `ClientInterceptorAdapter`）：

- 在 `handleRequest` 中通过 `TransportContextHolder` 获取 `WebServiceConnection`。
- 若连接为 `HeadersAwareSenderWebServiceConnection`，调用 `WsAuthTokenProvider.authorizationHeaderFor(connection.getUri())` 并将结果写入 `Authorization` 头。
- 只写传输层请求头，不修改 SOAP Envelope，也不写 MIME Header。
- 非 HTTP 传输连接保持原样（返回 true，不做处理）。
- 未覆写 `afterCompletion`，不因 SOAP 结果清除 Token 缓存。

### 4.3 禁止 HTTP 重定向（D-3-2）

- `NoRedirectHttpUrlConnectionMessageSender`：继承 Spring-WS `HttpUrlConnectionMessageSender`，在 `prepareConnection` 中 `setInstanceFollowRedirects(false)`，用于 SOAP 客户端，防止 `Authorization` 头被 3xx 转发到其他主机。
- `NoRedirectClientHttpRequestFactory`：继承 `SimpleClientHttpRequestFactory`，在 `prepareConnection` 中 `setInstanceFollowRedirects(false)`，用于登录客户端与 WSDL GET。

### 4.4 Spring 条件化装配（D-3-3）

`WebServiceClientConfig` 中：

- `inventoryWsNoRedirectMessageSender()`：`@ConditionalOnProperty(prefix = "wms.webservice.client.auth", name = "enabled", havingValue = "true")`。
- `inventoryWsJwtAuthorizationInterceptor(WsAuthTokenProvider)`：同样条件化，复用 `@Component` 管理的唯一 Provider，不重复注册 Provider。
- `inventoryWsWebServiceTemplate`：使用 `ObjectProvider` 按启用状态决定是否挂载 Sender 与拦截器；未启用时保持 Spring-WS 默认行为。
- `application.yaml` 新增 `wms.webservice.client.auth.*` 配置段，`enabled` 默认 `false`。

### 4.5 完整调用链

#### 认证 SOAP 调用链

```
InventoryWsClientImpl.queryInventoryWithDetail()
  -> WebServiceTemplate.marshalSendAndReceive(defaultUri, request)
     -> JwtAuthorizationClientInterceptor.handleRequest()
        -> WsAuthTokenProvider.authorizationHeaderFor(connection.getUri())
           -> LoginApiWsAuthTokenProvider:
             1) requireCredentials()          // 校验 WS_AUTH_USERNAME / WS_AUTH_PASSWORD
             2) loginUriFor(wsEndpoint)       // URI 安全校验 + 派生登录地址
             3) 缓存命中且未到期 -> 直接返回缓存 Token
             4) 否则 synchronized 单飞登录:
                POST /user/login {userCode, password}
                -> UserController.login -> UserServiceImpl.login
                   (密码校验成功 -> 签发 JWT)
             5) 校验 code=200，取出 data.token
             6) 解析 exp 计算 TTL（缺失/非法则 5 分钟兜底，不验签）
             7) 缓存并返回 "Bearer <token>"
        -> 连接写入 Authorization: Bearer <token>
     -> NoRedirectHttpUrlConnectionMessageSender（禁用重定向）
        -> HTTP POST /inventory/ws（携带 Authorization 头）
           -> JwtAuthenticationFilter 校验 Token（无效 -> 200 + JSON 702）
           -> InventoryWsEndpoint -> InventoryService.queryInventoryWithDetail()
           -> SOAP 响应
```

#### 认证 WSDL 调用链（D-3-4 集成测试）

```
bearerToken() -> WsAuthTokenProvider.authorizationHeaderFor(soapEndpoint)
  （与 SOAP 共用同一个 Provider Bean 与缓存）
-> RestTemplate(NoRedirectClientHttpRequestFactory)
   .exchange(GET /inventory/ws/inventoryWs.wsdl, Authorization: Bearer <token>)
-> JwtAuthenticationFilter 校验 -> 返回 WSDL 文档
```

#### REST / SOAP 一致性

- 在集成测试中，REST 请求的 Bearer 与 SOAP 请求的 Token 均通过同一个 `WsAuthTokenProvider` Bean 获取：REST 侧由测试直接调用 Provider 取得 Bearer，SOAP 侧由拦截器调用同一 Provider；二者共享同一份缓存（缓存键为登录 URI origin），因此不会重复登录。
- 说明：这里的“共用 Provider”发生在测试场景中，用于换取 REST 与 SOAP 两路请求的 Token；并非指业务代码中存在一个“已集成 Provider 的 REST 客户端”。
- 一致性测试用同一 Bearer 分别调用 REST `/inventory/list-with-detail` 与 SOAP，再按 `inventoryId` 对齐逐字段比较。

### 4.6 匿名访问的 702 响应行为

- 服务端 `JwtAuthenticationFilter` 对需要认证的路径（含 `/inventory/ws/**`）校验 `Authorization` 头中的 Token。
- 无 Token 或 Token 无效时，返回 **HTTP 200 + JSON `code=702`**（不是 HTTP 401/403）。
- 当前 v1 客户端没有实现专门的 702 识别逻辑，不会因此主动清除 Token 缓存，也不会触发自动重试。
- 集成测试验证的是：匿名 SOAP 请求返回的 702 响应是 JSON（`Content-Type: application/json`）而非 SOAP XML，Spring-WS 解析时抛出 `SoapMessageCreationException`，从而确保匿名请求**不会被误判为合法的 SOAP 响应或成功的空数据**（`anonymousSoapRequestIsRejectedAs702AndNotTreatedAsSuccess`）。

### 4.7 Mermaid 认证 SOAP 调用流程图

```mermaid
flowchart LR
  subgraph rest [现有 REST 链路 - 未改为 SOAP]
    C["InventoryController"] --> S["InventoryService.queryInventoryWithDetail"]
  end
  subgraph ws [Web Service 独立链路 - 客户端当前仅测试调用]
    T["测试 / InventoryWsIntegrationTest"] --> WC["InventoryWsClientImpl"]
    WC --> WST["WebServiceTemplate"]
    WST --> JWT["JwtAuthorizationClientInterceptor"]
    JWT --> P["WsAuthTokenProvider / LoginApiWsAuthTokenProvider"]
    P -->|"POST /user/login"| U["UserController.login"]
    U -->|"JWT"| P
    P -->|"Bearer Token"| JWT
    JWT -->|"Authorization: Bearer"| N["NoRedirectHttpUrlConnectionMessageSender"]
    N -->|"SOAP POST /inventory/ws"| F["JwtAuthenticationFilter"]
    F --> E["InventoryWsEndpoint"]
    E --> S
  end
  S --> I["InventoryServiceImpl"]
  I --> M["InvInventoryMapper.selectListWithDetail"]
  M --> DB[(MySQL)]
```

> 图中 `Authorization: Bearer` 仅表示请求头位置，不包含真实 Token；截取请求时也必须脱敏。

---

## 5. 配置与运行说明

### 5.1 application.yaml 相关配置

```yaml
spring:
  webservices:
    path: /inventory/ws

wms:
  webservice:
    client:
      default-uri: http://localhost:8088/inventory/ws
      auth:
        enabled: false
        login-path: /user/login
        allowed-hosts: localhost,127.0.0.1,::1
        refresh-ahead-seconds: 60
        connect-timeout-ms: 2000
        read-timeout-ms: 5000
```

- `wms.webservice.client.auth.enabled`：是否启用 SOAP 客户端 JWT 认证，默认关闭以保持原客户端行为。
- `login-path`：登录接口路径，与现有 `/user/login` 对齐。
- `allowed-hosts`：允许登录的主机列表，仅本机允许 HTTP，其他主机必须 HTTPS。
- 账号密码**不写入配置文件**，仅通过环境变量提供。

### 5.2 环境变量用途

| 变量 | 用途 |
|---|---|
| `WS_AUTH_USERNAME` | SOAP 客户端登录用户名（对应 `sys_user.user_code`） |
| `WS_AUTH_PASSWORD` | SOAP 客户端登录密码 |
| `DB_PASSWORD` | Spring 数据源数据库密码（`spring.datasource.password`） |

> 以上变量值属于敏感信息，本文档不写入任何具体值。

### 5.3 启动与访问

- 服务默认端口：`8088`（`server.port`）。
- SOAP 端点：`/inventory/ws`。
- WSDL 地址（默认运行配置）：`http://localhost:8088/inventory/ws/inventoryWs.wsdl`（由 `DefaultWsdl11Definition` Bean 名 `inventoryWs` 生成）。集成测试使用 `RANDOM_PORT` 随机端口，不固定 8088。
- 访问 WSDL / SOAP 需携带有效 JWT（`Authorization: Bearer <token>`），否则返回 200 + JSON 702。

---

## 6. 测试与验证结果

> 以下为文档历史记录。当前工作区 `target/surefire-reports` 不存在，本次文档整理未重新运行任何测试；源码中的 `@Test` 数量可以核实，历史通过结果不能视为本次复核结果。

### 6.1 2-B / 2-C 已有测试结果

| 测试类 | 用例数 | 历史结果 |
|---|---|---|
| `InventoryWsEndpointTest`（2-B） | 2 | PASS（0/0/0，文档记录） |
| `InventoryWsClientImplTest`（2-C） | 4 | PASS（0/0/0，文档记录） |
| `WsInventoryDetailJAXBTest`（JAXB 编解码） | 3 | PASS（0/0/0，文档记录） |
| `XsdInventoryWsConsistencyTest`（XSD 契约一致性） | 1 | PASS（0/0/0，文档记录） |

- `InventoryWsEndpointTest`：验证 Endpoint 把 `InvInventoryDetailVO` 转换为响应 DTO（含演示物料字段）、空列表返回空响应。
- `InventoryWsClientImplTest`：验证客户端返回列表、空列表、SOAP Fault 传播、传输异常传播。
- `WsInventoryDetailJAXBTest`：验证 DTO 编组 / 解组、响应重复元素编组。
- `XsdInventoryWsConsistencyTest`：验证 XSD 含目标命名空间、请求/响应根元素、`inventoryDetail`、`maxOccurs="unbounded"`、关键字段。

### 6.2 Web Service 单元测试（35 个）

当前文档记录的 Web Service 单元测试合计 **35 个**，历史结果为全部通过（0 failures / 0 errors / 0 skipped）：

| 测试类 | 分类 | 用例数 |
|---|---|---:|
| `LoginApiWsAuthTokenProviderTest` | D-3-1 | 16 |
| `JwtAuthorizationClientInterceptorTest` | D-3-2 | 9 |
| **D-3 小计** | **D-3** | **25** |
| `InventoryWsClientImplTest` | 2-C | 4 |
| `WsInventoryDetailJAXBTest` | 2-B/2-C | 3 |
| `InventoryWsEndpointTest` | 2-B | 2 |
| `XsdInventoryWsConsistencyTest` | 2-B/2-C | 1 |
| **2-B/2-C 小计** | **2-B/2-C** | **10** |
| **合计** |  | **35** |

D-3-1 关键覆盖：首次登录返回 Bearer、连续调用复用缓存、临近过期重新登录、exp 缺失 5 分钟兜底、不同 origin 分桶、URI 安全校验（userinfo / 非 http 协议 / 非本机 http / 主机允许列表 / query / fragment）、IPv6 规范化与回环校验、登录业务失败清晰上报、重定向不跟随、缺凭据显式报错、异常不泄露凭据。

D-3-2 关键覆盖：SOAP 请求发送 Authorization 头、认证信息不写入 Envelope / MIME Header、Provider 失败即中断且不发送请求、仅写传输层头、非 Header 连接保持原样、SOAP Fault 不清缓存、网络异常不清缓存、SOAP 不跟随重定向且目标收不到凭据、REST 工厂不跟随重定向。

### 6.3 D-3-4 集成测试（9 个，含真实认证与边界用例）

`InventoryWsIntegrationTest` 历史报告：`tests=9 failures=0 errors=0 skipped=0`（报告时间 2026-11-14 21:52:38，当前报告未保留）。

| 测试方法 | 历史结果 | 覆盖点 |
|---|---|---|
| `springContextLoadsAndSoapServerBeansRegistered` | PASS（文档记录） | 上下文、Endpoint、唯一 Provider、拦截器、Sender、模板装配 |
| `soapFaultOverHttpThrowsSoapFaultClientException` | PASS（文档记录） | SOAP Fault 边界 |
| `wsdlAccessibleOverHttpVerifiedSoap11BindingAndOperation` | PASS（文档记录） | JWT 登录 + 认证 WSDL GET + 禁止重定向 |
| `anonymousWsdlRequestIsRejectedAs702AndNotTreatedAsSuccess` | PASS（文档记录） | 匿名 WSDL 拒绝（200+702） |
| `serviceUnavailableThrowsTransportException` | PASS（文档记录） | 服务不可用边界 |
| `realSoapQueryViaInventoryWsClientReturnsDemoData` | PASS（文档记录） | 认证 SOAP 全链路 + 演示数据 |
| `soapQueryResultConsistentWithRestListWithDetail` | PASS（文档记录） | REST/SOAP 一致性 |
| `emptySoapResponseReturnsEmptyList` | PASS（文档记录） | 合法空 SOAP 响应 |
| `anonymousSoapRequestIsRejectedAs702AndNotTreatedAsSuccess` | PASS（文档记录） | 匿名 SOAP 拒绝（200+702，不误判成功） |

- 其中 `wsdlAccessibleOverHttpVerifiedSoap11BindingAndOperation`、`realSoapQueryViaInventoryWsClientReturnsDemoData`、`soapQueryResultConsistentWithRestListWithDetail` 为真实认证链路用例（3 个）；其余 6 个为装配/边界用例。
- 历史报告为 **9/9、0 skipped**，表示当时真实登录、认证 WSDL、认证 SOAP、一致性用例均实际执行；当前无报告可复核。
- `InventoryWsIntegrationTest` 中的真实联调用例使用 `assumeRealChainAvailable()`；缺少 `WS_AUTH_USERNAME`、`WS_AUTH_PASSWORD` 或 `DB_PASSWORD` 时会跳过并标记 BLOCKED，不会读取或打印变量值。
- 测试只读查询库存，不执行库存写入；成功登录会按既有登录逻辑产生审计记录并更新 `last_login_at`，这属于登录固有副作用。

### 6.4 汇总口径与测试覆盖统计

| 测试类 | 层级 | 源码 `@Test` 数 | 历史执行结果（文档记录） | 当前证据状态 |
|---|---|---:|---|---|
| `InventoryWsEndpointTest` | 单元 | 2 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryWsClientImplTest` | 单元 | 4 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `WsInventoryDetailJAXBTest` | 单元 | 3 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `XsdInventoryWsConsistencyTest` | 单元 | 1 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `LoginApiWsAuthTokenProviderTest` | 单元 | 16 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `JwtAuthorizationClientInterceptorTest` | 单元 | 9 | PASS，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryWsIntegrationTest` | 集成 | 9 | 9/9，0 skipped，报告时间 2026-11-14 21:52:38 | 无当前 Surefire 报告 |
| **合计** |  | **44（35 单元 + 9 集成）** | **44/44 通过** | **历史记录，当前不可复核** |

- 历史报告记录的汇总为 **44/44 通过**（35 个单元测试 + 9 个集成测试）。
- 该 44/44 是**历史报告记录**，本文档不宣称本次重新运行了全部测试，也不宣称当前工作区仍保留该报告。
- 此前“单元回归 35/35 连续多次通过”属于历史记录，本次文档整理未重新运行验证。
- D-3-3 没有独立测试类，其装配证据主要来自 `springContextLoadsAndSoapServerBeansRegistered`，未单独计入用例数。

### 6.5 实际运行结果

以下为文档历史记录中的集成测试结果（含真实认证链路与边界用例），本次未重新执行：

| 场景 | 结果 | 来源/说明 |
|---|---|---|
| WSDL 访问 | `http://127.0.0.1:<随机端口>/inventory/ws/inventoryWs.wsdl` | 历史集成测试（`RANDOM_PORT`） |
| 认证 SOAP 查询 | 返回 DEMO 库存明细 | `realSoapQueryViaInventoryWsClientReturnsDemoData` |
| 物料编码 | `DEMO-MAT-001` | 集成测试断言 |
| 批次编号 | `DEMO-BATCH-001` | 集成测试断言 |
| 库位编码 | `DEMO-A-01` | 集成测试断言 |
| 可用库存 | `20` | 集成测试断言 |
| REST/SOAP 一致性 | 按 `inventoryId` 对齐，关键字段一致 | `soapQueryResultConsistentWithRestListWithDetail` |
| 匿名 SOAP 请求 | HTTP 200 + JSON 702，不被误判为成功 | `anonymousSoapRequestIsRejectedAs702AndNotTreatedAsSuccess` |
| 匿名 WSDL 请求 | HTTP 200 + JSON 702 | `anonymousWsdlRequestIsRejectedAs702AndNotTreatedAsSuccess` |
| SOAP Fault | 抛出 `SoapFaultClientException` | `soapFaultOverHttpThrowsSoapFaultClientException` |
| 服务不可用 | 传输异常 | `serviceUnavailableThrowsTransportException` |

### 6.6 性能指标

| 指标 | 当前值 | 样本量 | 说明 |
|---|---|---:|---|
| SOAP 单次往返耗时 | 待测 | 0 | 无真实测量 |
| 首次登录 + SOAP 调用耗时 | 待测 | 0 | 无真实测量 |
| 缓存 Token 后 SOAP 调用耗时 | 待测 | 0 | 无真实测量 |
| 平均耗时 | 待测 | 0 | 无真实测量 |
| P95 耗时 | 待测 | 0 | 无真实测量 |
| WSDL 获取耗时 | 待测 | 0 | 无真实测量 |
| 生产调用次数/成功率 | 待测 | 0 | 客户端未接入生产入口 |
| 相对 REST 的性能提升 | 待测 | 0 | 不得声称性能提升 |

### 6.7 截图占位

当前工作区 `A/` 下没有图片文件，以下截图均待补。截图中的 `Authorization`、JWT、账号和数据库信息必须脱敏。

| 截图位置 | 建议图注 | 状态 |
|---|---|---|
| WSDL 页面 | `inventoryWs.wsdl` 的 SOAP 1.1 binding 与 `queryInventoryWithDetail` 操作 | 待补 |
| 认证 SOAP 请求/响应 | `POST /inventory/ws` 请求与 DEMO 库存响应，`Authorization: Bearer <redacted>` | 待补 |
| 匿名 SOAP 请求 | HTTP 200 + JSON 702 响应 | 待补 |
| 测试报告 | `InventoryWsIntegrationTest` 9/9 及单元测试汇总 | 待补 |

### 6.8 效果分析

- Web Service 提供了标准 SOAP 1.1 契约，服务端复用现有 `InventoryService`，没有新增库存业务逻辑或写入逻辑。
- JWT 认证链路覆盖登录、Token 缓存、传输层请求头注入和禁止重定向；匿名 702、SOAP Fault、服务不可用等边界已有历史测试记录。
- 代价包括 XML/JAXB 编解码、SOAP 协议封装和 Token 获取；当前没有逐次调用耗时、调用次数或生产成功率数据，不能声称性能提升。
- SOAP 客户端当前未接入现有 Controller，属于独立能力；现有 REST 查询链路保持不变。

---

## 7. 已知限制与遗留问题

1. **`httpRedirectIsNotFollowed` 历史偶发失败**
   - 历史最新记录为 PASS；当前 Surefire 报告未保留，无法复核。历史上有偶发失败（曾在完整回归中出现 1 次、隔离运行 5 次中出现 2 次）。
   - 尚未定位到确定性根因，可能与本地 `com.sun.net.httpserver.HttpServer` / JDK `HttpClient` 的时序或响应处理有关。
   - 属于独立遗留事项，未在 D-3 阶段修复，建议单独跟踪。

2. **Token 缓存没有登录次数断言**
   - 集成测试验证了 Provider Bean 唯一、REST 与 SOAP 共用同一缓存，但没有直接断言“实际登录次数为 1”。

3. **v1 不自动重试、不因异常清除缓存**
   - SOAP Fault、网络异常、702 响应均不会触发 Token 缓存失效或自动重试（代码注释已声明为 v1 边界）。

4. **Token `exp` 仅用于客户端 TTL 判断，不在客户端验签**
   - 客户端只解码 JWT payload 的 `exp` 计算缓存 TTL，不校验签名；真实签名与有效性由服务端 `JwtUtil.parseToken` 完成。

5. **匿名访问返回 HTTP 200 + JSON 702**
   - `JwtAuthenticationFilter` 对无 Token / Token 无效的请求返回 HTTP 200 + JSON `code=702`，不是 HTTP 401/403。
   - 当前 v1 客户端没有专门的 702 识别逻辑，不会因 702 主动清除 Token 缓存或重试；该响应因是 JSON 而非 SOAP XML，会使 Spring-WS 解析失败（抛出 `SoapMessageCreationException`），集成测试据此断言匿名请求不会被误判为合法 SOAP 响应或成功的空数据。

6. **登录产生审计记录与 `last_login_at` 更新**
   - 成功登录会按既有登录逻辑写 SUCCESS 审计记录并更新 `sys_user.last_login_at`；这是登录功能固有副作用，不属于库存写入。

7. **Token 缓存为进程内缓存**
   - 缓存基于 `ConcurrentHashMap`，按登录 URI origin 隔离，不跨 JVM 共享；多实例部署会各自登录。

8. **认证开关默认关闭**
   - `wms.webservice.client.auth.enabled=false` 时保持原有客户端行为，启用后才挂拦截器与禁止重定向发送器。

9. **测试证据未保留与集成测试可跳过**
   - 当前工作区未保留 `target/surefire-reports`，44/44 为历史记录；验收前需恢复历史报告或经审批后补测。
   - `InventoryWsIntegrationTest` 依赖真实登录凭据与数据库环境，缺少环境变量时会跳过，因此“9/9、0 skipped”不能脱离当时环境复现。
   - 成功登录会产生审计记录并更新 `last_login_at`，不应仅为补齐性能数据而重复执行。

10. **SOAP 客户端未接入生产 Controller**
   - `InventoryWsClientImpl` 当前未被业务 Controller 调用；现有库存查询入口仍是 REST `GET /inventory/list-with-detail`。
   - SOAP 客户端属于独立能力，不能表述为“已替换现有 REST 查询入口”。

---

## 8. 文件清单

### 服务端（2-B）

- `src/main/java/com/upc/wms/remote/ws/endpoint/InventoryWsEndpoint.java`
- `src/main/java/com/upc/wms/remote/ws/dto/QueryInventoryWithDetailRequest.java`
- `src/main/java/com/upc/wms/remote/ws/dto/QueryInventoryWithDetailResponse.java`
- `src/main/java/com/upc/wms/remote/ws/dto/WsInventoryDetailDTO.java`
- `src/main/java/com/upc/wms/remote/ws/adapter/LocalDateTimeAdapter.java`
- `src/main/java/com/upc/wms/remote/ws/config/WebServiceConfig.java`
- `src/main/resources/wsdl/InventoryWsService.xsd`

### 客户端（2-C）

- `src/main/java/com/upc/wms/remote/ws/client/InventoryWsClient.java`
- `src/main/java/com/upc/wms/remote/ws/client/InventoryWsClientImpl.java`
- `src/main/java/com/upc/wms/remote/ws/config/WebServiceClientConfig.java`

### 认证（D-3-1 / D-3-2）

- `src/main/java/com/upc/wms/remote/ws/auth/WsAuthTokenProvider.java`
- `src/main/java/com/upc/wms/remote/ws/auth/WsAuthenticationException.java`
- `src/main/java/com/upc/wms/remote/ws/auth/LoginApiWsAuthTokenProvider.java`
- `src/main/java/com/upc/wms/remote/ws/auth/JwtAuthorizationClientInterceptor.java`
- `src/main/java/com/upc/wms/remote/ws/auth/NoRedirectHttpUrlConnectionMessageSender.java`
- `src/main/java/com/upc/wms/remote/ws/auth/NoRedirectClientHttpRequestFactory.java`

### 配置

- `src/main/resources/application.yaml`（新增 `wms.webservice.client.auth.*` 与 `wms.webservice.client.default-uri`）

### 测试

- `src/test/java/com/upc/wms/remote/ws/endpoint/InventoryWsEndpointTest.java`
- `src/test/java/com/upc/wms/remote/ws/client/InventoryWsClientImplTest.java`
- `src/test/java/com/upc/wms/remote/ws/dto/WsInventoryDetailJAXBTest.java`
- `src/test/java/com/upc/wms/remote/ws/XsdInventoryWsConsistencyTest.java`
- `src/test/java/com/upc/wms/remote/ws/auth/LoginApiWsAuthTokenProviderTest.java`
- `src/test/java/com/upc/wms/remote/ws/auth/JwtAuthorizationClientInterceptorTest.java`
- `src/test/java/com/upc/wms/remote/ws/InventoryWsIntegrationTest.java`
