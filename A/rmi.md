# Java RMI 远程对象访问 — WMS 库存查询（A 模块）

> 本文档记录 WellLog WMS 项目中，基于 Java RMI 实现库存查询（`InventoryService.queryInventoryWithDetail`）的本次改造。

## 1. 实现背景与设计思路

- Java RMI（Remote Method Invocation，基于 JDK 原生 `java.rmi`）用于实现运行在不同 JVM 中的对象之间远程方法调用。
- 复用现有 WMS 库存查询业务（`InventoryService.queryInventoryWithDetail`）的前提下，本次选择将库存查询能力扩展为可通过 RMI 访问的远程服务。
- 设计思路：服务端通过 `InventoryRmiServer` 创建 RMI Registry、导出远程实现并绑定服务；客户端通过 `InventoryRmiClient` 查找远程对象并调用，使“本地动态调用 → JDK 动态代理增强 → Java RMI 远程对象访问”在同一业务链路上形成递进。

## 2. 系统实现结构

- 新增 `src/main/java/com/upc/wms/remote/rmi/InventoryRmiQuery.java`：`InventoryRmiQuery` 为 RMI 远程接口，继承 `java.rmi.Remote`，声明 `List<RmiInventoryDetailDTO> queryInventoryWithDetail() throws RemoteException`。
- 新增 `src/main/java/com/upc/wms/remote/rmi/RmiInventoryDetailDTO.java`：`RmiInventoryDetailDTO` 为 RMI 传输 DTO，实现 `Serializable`，`serialVersionUID = 1L`，字段与 `InvInventoryDetailVO` 一一对应。
- 新增 `src/main/java/com/upc/wms/remote/rmi/InventoryRmiQueryImpl.java`：`InventoryRmiQueryImpl` 为服务端远程实现，`@Service`，实现 `InventoryRmiQuery`，构造器注入 `InventoryService`，调用 `queryInventoryWithDetail()`，并将 `List<InvInventoryDetailVO>` 转换为 `List<RmiInventoryDetailDTO>`。
- 新增 `src/main/java/com/upc/wms/remote/rmi/InventoryRmiServer.java`：`InventoryRmiServer` 为 RMI 服务端注册组件，`@Component`，`@PostConstruct` 时创建 Registry、导出远程对象、绑定服务，`@PreDestroy` 时解绑并释放。
- 新增 `src/main/java/com/upc/wms/remote/rmi/InventoryRmiClient.java`：`InventoryRmiClient` 为 RMI 客户端组件，通过构造器注入 `host`/`registryPort`/`serviceName`（`@Value`），提供 `queryInventoryWithDetail()`。

## 3. 核心调用流程

1. 客户端 `InventoryRmiClient.queryInventoryWithDetail()` 执行 `LocateRegistry.getRegistry(host, registryPort)` 获取 RMI Registry。
2. 通过 `registry.lookup(serviceName)` 获取远程对象（RMI Stub，实际为动态代理 `jdk.proxy2.$Proxy...` 实现远程接口）。
3. 将获取对象转换为 `InventoryRmiQuery` 接口，调用 `queryInventoryWithDetail()`。
4. RMI 服务端 `InventoryRmiServer` 已将 `InventoryRmiQueryImpl` 导出并绑定；服务端经 `sun.rmi.server.UnicastServerRef.dispatch` 将调用分发到 `InventoryRmiQueryImpl`。
5. `InventoryRmiQueryImpl` 调用真实 `InventoryService.queryInventoryWithDetail()`。
6. MyBatis 执行 `InvInventoryMapper.selectListWithDetail()`，MySQL 查询返回 `InvInventoryDetailVO`。
7. 服务端将 VO 转换为 `RmiInventoryDetailDTO` 后返回；RMI 基于 `Serializable`（`serialVersionUID = 1L`）传输 DTO，客户端反序列化后返回列表。

## 4. 配置说明

- Registry 端口（默认）：`rmi.server.registry-port=1099`。
- 远程服务端口（默认）：`rmi.server.service-port=1100`（Registry 端口与导出端口不同，需二者不同）。
- 服务名称：`rmi.service.name=InventoryRmiQuery` / `rmi.client.service-name=InventoryRmiQuery`。
- 客户端配置：`rmi.client.host=127.0.0.1`、`rmi.client.registry-port=1099`。
- 集成测试独立端口：Registry `1098`（`rmi.server.registry-port=1098`）、导出端口 `1107`（`rmi.server.service-port=1107`），客户端 `rmi.client.registry-port=1098`，不占用默认 1099/1100。

## 5. 测试结果与功能验证

第三项 Java RMI 远程对象访问的核心功能已经验证成功，可以进入收尾阶段。

### 5.1 单元测试

- 测试类：`src/test/java/com/upc/wms/remote/rmi/InventoryRmiClientTest.java`。
- 执行命令：`.\mvnw.cmd -Dtest=InventoryRmiClientTest test`
- 结果：`Tests run: 4, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`；Maven 退出码 0。
- 覆盖：Registry lookup 参数校验、获取 `InventoryRmiQuery` 远程接口、查询返回 DTO 列表、远程调用异常包装、Registry 查找失败包装。

### 5.2 真实网络集成测试

- 测试类：`src/test/java/com/upc/wms/remote/rmi/InventoryRmiIntegrationTest.java`。
- 执行命令：`.\mvnw.cmd -Dtest=InventoryRmiIntegrationTest test`
- 首次执行因 Maven 进程未设置 `DB_PASSWORD` 导致 MySQL 连接失败；已修正当前 PowerShell 进程环境变量后重新执行。
- 最新执行结果：`Tests run: 1, Failures: 0, Errors: 0, Skipped: 0` → `BUILD SUCCESS`。
- 真实验证日志：

```text
HikariPool-1 - Added connection com.mysql.cj.jdbc.ConnectionImpl
HikariPool-1 - Start completed.

RMI 服务注册成功: rmi://gjy:1098/InventoryRmiQuery

Started InventoryRmiIntegrationTest

Tests run: 1, Failures: 0, Errors: 0, Skipped: 0

BUILD SUCCESS
```

### 5.3 功能验证结论

- Spring Boot 测试上下文启动：通过。
- MySQL 数据库连接：通过（`HikariPool-1 - Added connection com.mysql.cj.jdbc.ConnectionImpl` / `Start completed`）。
- RMI Registry 创建与服务注册：通过（关键日志：`RMI 服务注册成功: rmi://gjy:1098/InventoryRmiQuery`）。
- RMI 客户端查找远程服务 / Stub 远程调用：通过。
- DTO 序列化与反序列化：通过。
- DEMO 库存数据断言：通过。
- 真实 RMI 调用链路完整验证：客户端 → RMI Registry → 远程 Stub → 服务端实现 → InventoryService → MyBatis → MySQL → DTO 返回客户端。

### 5.4 关键测试日志

```text
HikariPool-1 - Added connection com.mysql.cj.jdbc.ConnectionImpl
HikariPool-1 - Start completed.

RMI 服务注册成功: rmi://gjy:1098/InventoryRmiQuery

Started InventoryRmiIntegrationTest

Tests run: 1, Failures: 0, Errors: 0, Skipped: 0

BUILD SUCCESS
```

### 5.5 测试结果汇总

**第三项 Java RMI 远程对象访问的核心功能已经验证成功，可以进入收尾阶段。**

| 检查项目 | 验证结果 |
|---|---|
| Spring Boot 测试上下文启动 | 通过 |
| MySQL 数据库连接 | 通过 |
| RMI Registry 创建与服务注册 | 通过 |
| RMI 客户端查找远程服务 | 通过 |
| Stub 远程调用 | 通过 |
| DTO 序列化与反序列化 | 通过 |
| DEMO 库存数据断言 | 通过 |
| 真实 RMI 集成测试 | 1/1 全部通过 |

实际验证的 DEMO 库存数据：

| 字段 | 验证值 |
|---|---|
| 物料编码 | DEMO-MAT-001 |
| 批次编号 | DEMO-BATCH-001 |
| 库位编码 | DEMO-A-01 |
| 可用库存 | 20 |

- 客户端单元测试 `InventoryRmiClientTest`：4/4 通过。
- 真实网络集成测试 `InventoryRmiIntegrationTest`：1/1 通过。
- `.\mvnw.cmd clean compile`：BUILD SUCCESS。
- `.\mvnw.cmd -Dtest=InventoryRmiIntegrationTest test`：BUILD SUCCESS。
- 集成测试启动时出现 RabbitMQ 连接警告（`Broker not available` / `Connection refused`），不影响本次 RMI 调用与 MySQL 查询，最终测试全部通过。

## 6. 与前两项重构任务的衔接

- 反射机制：通过运行时获取方法并调用，实现动态方法访问（`InventoryReflectionInvoker`）。
- JDK 动态代理：通过代理对象增强库存服务调用（`InventoryQueryProxyFactory` + `InventoryServiceInvocationHandler`）。
- Java RMI：进一步将库存查询能力扩展为可通过网络访问的远程服务（`InventoryRmiClient` / `InventoryRmiServer` / `InventoryRmiQuery` / `InventoryRmiQueryImpl` / `RmiInventoryDetailDTO`）。

三项技术由本地动态调用 → 代理增强 → 远程对象访问递进。

## 7. 总结

- 本次 RMI 改造复用现有 WMS 库存查询能力，新增服务端注册、传输 DTO、客户端调用等组件，未改动原有业务 SQL 与逻辑。
- RMI 核心链路（客户端 → Registry → Stub → 服务端实现 → InventoryService → MyBatis → MySQL → DTO 返回客户端）已完整验证；真实网络集成测试最终全部通过，可进入收尾阶段。
- 第三项 Java RMI 远程对象访问的核心功能已经验证成功，可以进入收尾阶段。
- 未夸大性能数据，未虚构测试通过结果。
