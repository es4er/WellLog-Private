# Java RMI 远程对象访问 — WMS 库存查询（A 模块）

> 本文档记录 WellLog WMS 项目中，基于 Java RMI 实现库存查询（`InventoryService.queryInventoryWithDetail`）的本次改造。
>
> **证据口径**：本文中的测试通过数量为文档历史记录；当前工作区未保留 `target/surefire-reports`，本次文档整理未重新执行测试。源码用例数量可通过测试源码核实。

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

### 2.1 改造前后对比

| 维度 | 改造前 | 改造后 | 证据/说明 |
|---|---|---|---|
| 调用边界 | 同 JVM 本地调用 | 引入 RMI 远程对象调用机制；本次测试在同一测试 JVM 内通过 Registry/Stub 验证 | `InventoryRmiQuery` 继承 `Remote`；跨 JVM/跨主机未验证 |
| 调用入口 | Controller 直接调用 `InventoryService` | 新增 `InventoryRmiClient` 独立入口 | `InventoryController` 仍直接调用 |
| 服务注册 | 无 | `InventoryRmiServer` 启动时创建 Registry、导出对象、绑定服务 | `@PostConstruct` |
| 返回数据 | `InvInventoryDetailVO` | `RmiInventoryDetailDTO` | DTO 实现 `Serializable` |
| 异常处理 | 业务异常 | `RemoteException` / `NotBoundException` 包装 | `InventoryRmiClient` 源码 |
| 业务复用 | `queryInventoryWithDetail()` | 同一方法、同一 SQL | 未改变业务逻辑 |
| 生产接入 | 原有 Controller 链路 | 服务端随应用启动；客户端未接入生产，仅测试调用 | 全仓检索未发现生产调用 |
| 性能数据 | 无 | 待测 | 无真实测量 |

### 2.2 生产接入与运行范围

- `InventoryController` 仍直接调用 `InventoryService.queryInventoryWithDetail()`，RMI 改造没有替换现有 Controller 调用链。
- `InventoryRmiClient` 当前只由 `InventoryRmiIntegrationTest` 调用，未接入任何生产 Controller 或业务服务。
- 本次集成测试在同一测试 JVM 中通过 RMI Registry 和 Stub 完成远程对象查找、方法调用及结果返回，验证了 RMI 的基本调用机制。测试同时注入 `InventoryRmiClient` 和 `InventoryRmiQueryImpl`，使用 `host=127.0.0.1`、Registry 端口 `1098`、导出端口 `1107`；默认运行配置为 Registry `1099`、导出端口 `1100`。
- 当前尚未验证独立 JVM 之间以及跨主机环境下的通信。

## 3. 核心调用流程

1. 客户端 `InventoryRmiClient.queryInventoryWithDetail()` 执行 `LocateRegistry.getRegistry(host, registryPort)` 获取 RMI Registry。
2. 通过 `registry.lookup(serviceName)` 获取远程对象（RMI Stub，实际为动态代理 `jdk.proxy2.$Proxy...` 实现远程接口）。
3. 将获取对象转换为 `InventoryRmiQuery` 接口，调用 `queryInventoryWithDetail()`。
4. RMI 服务端 `InventoryRmiServer` 已将 `InventoryRmiQueryImpl` 导出为远程对象，并将服务名绑定到 Registry；服务端经 `sun.rmi.server.UnicastServerRef.dispatch` 将调用分发到 `InventoryRmiQueryImpl`。
5. `InventoryRmiQueryImpl` 调用真实 `InventoryService.queryInventoryWithDetail()`。
6. MyBatis 执行 `InvInventoryMapper.selectListWithDetail()`，MySQL 查询返回 `InvInventoryDetailVO`。
7. 服务端将 VO 转换为 `RmiInventoryDetailDTO` 后返回；RMI 基于 `Serializable`（`serialVersionUID = 1L`）传输 DTO，客户端反序列化后返回列表。

### 3.1 Mermaid 调用流程图

```mermaid
flowchart LR
  subgraph prod [现有生产链路 - 未改造]
    C["InventoryController"] --> IS["InventoryService.queryInventoryWithDetail"]
  end
  subgraph rmi [RMI 独立链路 - 同一测试 JVM 内测试调用]
    T["同一测试 JVM 内测试"] --> CL["InventoryRmiClient"]
    CL -->|"LocateRegistry.getRegistry"| R[(RMI Registry<br/>测试 1098 / 默认 1099)]
    CL -->|"lookup(serviceName)"| R
    CL -->|"Stub 远程调用"| IMPL["InventoryRmiQueryImpl"]
    IMPL -->|"queryInventoryWithDetail"| IS
    IMPL -->|"VO 转 DTO"| DTO["RmiInventoryDetailDTO"]
    DTO -->|"序列化返回"| CL
  end
  SRV["InventoryRmiServer<br/>@PostConstruct"] -->|"createRegistry / rebind(serviceName)"| R
  SRV -->|"exportObject"| IMPL
  IS --> IMPLS["InventoryServiceImpl"]
  IMPLS --> M["InvInventoryMapper.selectListWithDetail"]
  M --> DB[(MySQL)]
```

## 4. 配置说明

- Registry 端口（默认）：`rmi.server.registry-port=1099`。
- 远程服务端口（默认）：`rmi.server.service-port=1100`（Registry 端口与导出端口不同，需二者不同）。
- 服务名称：`rmi.service.name=InventoryRmiQuery` / `rmi.client.service-name=InventoryRmiQuery`。
- 客户端配置：`rmi.client.host=127.0.0.1`、`rmi.client.registry-port=1099`。
- 集成测试独立端口：Registry `1098`（`rmi.server.registry-port=1098`）、导出端口 `1107`（`rmi.server.service-port=1107`），客户端 `rmi.client.registry-port=1098`，不占用默认 1099/1100。

## 5. 测试结果与功能验证

> 以下通过数量和日志为文档历史记录。当前工作区未保留 `target/surefire-reports`，本次未重新执行测试；源码中的 `@Test` 数量可以核实。

历史测试记录显示，第三项 Java RMI 远程对象访问的核心功能已通过验证；当前报告未保留，验收前需恢复或复核证据。

### 5.1 单元测试

- 测试类：`src/test/java/com/upc/wms/remote/rmi/InventoryRmiClientTest.java`。
- 执行命令：`.\mvnw.cmd -Dtest=InventoryRmiClientTest test`
- 历史记录：`Tests run: 4, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`；Maven 退出码 0。
- 覆盖：Registry lookup 参数校验、获取 `InventoryRmiQuery` 远程接口、查询返回 DTO 列表、远程调用异常包装、Registry 查找失败包装。

### 5.2 同一测试 JVM 内的 RMI 集成测试

- 测试类：`src/test/java/com/upc/wms/remote/rmi/InventoryRmiIntegrationTest.java`。
- 执行命令：`.\mvnw.cmd -Dtest=InventoryRmiIntegrationTest test`
- 首次执行因 Maven 进程未设置 `DB_PASSWORD` 导致 MySQL 连接失败；已修正当前 PowerShell 进程环境变量后重新执行。
- 历史记录：`Tests run: 1, Failures: 0, Errors: 0, Skipped: 0` → `BUILD SUCCESS`。
- 测试范围：在同一测试 JVM 内通过 Registry/Stub 调用，使用 `127.0.0.1:1098`（导出端口 `1107`）；不是独立 JVM 或跨主机验证。
- 真实验证日志（历史记录）：

```text
HikariPool-1 - Added connection com.mysql.cj.jdbc.ConnectionImpl
HikariPool-1 - Start completed.

RMI 服务注册成功: rmi://gjy:1098/InventoryRmiQuery

Started InventoryRmiIntegrationTest

Tests run: 1, Failures: 0, Errors: 0, Skipped: 0

BUILD SUCCESS
```

### 5.3 功能验证结论（历史记录）

- Spring Boot 测试上下文启动：通过。
- MySQL 数据库连接：通过（`HikariPool-1 - Added connection com.mysql.cj.jdbc.ConnectionImpl` / `Start completed`）。
- RMI Registry 创建与服务注册：通过（关键日志：`RMI 服务注册成功: rmi://gjy:1098/InventoryRmiQuery`）。
- RMI 客户端查找远程服务 / Stub 远程调用：通过。
- DTO 序列化与反序列化：通过。
- DEMO 库存数据断言：通过。
- 同一测试 JVM 内 RMI 调用链路验证（历史记录）：客户端 → RMI Registry → 远程 Stub → 服务端实现 → InventoryService → MyBatis → MySQL → DTO 返回客户端。

### 5.4 关键测试日志

5.2 节已完整展示 Registry 注册与测试通过日志，本节不再重复；测试证据仍以 5.2 节记录为准。

### 5.5 测试结果汇总

**历史测试记录显示，第三项 Java RMI 远程对象访问的核心功能已验证通过；当前 Surefire 报告未保留。**

| 检查项目 | 验证结果 |
|---|---|
| Spring Boot 测试上下文启动 | 通过（历史记录） |
| MySQL 数据库连接 | 通过（历史记录） |
| RMI Registry 创建与服务注册 | 通过（历史记录） |
| RMI 客户端查找远程服务 | 通过（历史记录） |
| Stub 远程调用 | 通过（历史记录） |
| DTO 序列化与反序列化 | 通过（历史记录） |
| DEMO 库存数据断言 | 通过（历史记录） |
| 同一测试 JVM 内 RMI 集成测试 | 1/1（历史记录） |

历史测试记录中的 DEMO 库存数据：

| 字段 | 验证值 |
|---|---|
| 物料编码 | DEMO-MAT-001 |
| 批次编号 | DEMO-BATCH-001 |
| 库位编码 | DEMO-A-01 |
| 可用库存 | 20 |

- 客户端单元测试 `InventoryRmiClientTest`：4/4 通过（历史记录）。
- 同一测试 JVM 内 RMI 集成测试 `InventoryRmiIntegrationTest`：1/1 通过（历史记录）。
- `.\mvnw.cmd clean compile`：BUILD SUCCESS（历史记录）。
- `.\mvnw.cmd -Dtest=InventoryRmiIntegrationTest test`：BUILD SUCCESS（历史记录）。
- 集成测试启动时出现 RabbitMQ 连接警告（`Broker not available` / `Connection refused`），不影响本次 RMI 调用与 MySQL 查询；该结论来自历史日志。

### 5.6 测试覆盖统计

| 测试类 | 层级 | 源码 `@Test` 数 | 历史执行结果（文档记录） | 当前证据状态 |
|---|---|---:|---|---|
| `InventoryRmiClientTest` | 单元 | 4 | 4/4 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryRmiIntegrationTest` | 集成 | 1 | 1/1 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| **合计** |  | **5** | **5/5 通过** | **历史记录，当前不可复核** |

### 5.7 实际运行结果

以下数据来自同一测试 JVM 内的历史 RMI 集成测试和单元测试断言，本次未重新执行：

| 项目 | 结果 | 来源 |
|---|---|---|
| Registry 创建与服务注册 | 成功 | 文档历史日志 |
| 客户端查找远程服务 | 成功 | 文档历史记录 |
| Stub 远程调用 | 成功 | 文档历史记录 |
| DTO 序列化/反序列化 | 成功 | 文档历史记录 |
| 物料编码 | `DEMO-MAT-001` | `InventoryRmiIntegrationTest` 断言 |
| 批次编号 | `DEMO-BATCH-001` | 同上 |
| 库位编码 | `DEMO-A-01` | 同上 |
| 可用库存 | `20` | 同上 |
| Registry lookup 次数 | 1 次 | `queryInventoryWithDetail_returnsDtoListFromRemoteStub` 单元测试断言 |
| 远程查询调用次数 | 1 次 | 同上 |

### 5.8 性能指标

| 指标 | 当前值 | 样本量 | 说明 |
|---|---|---:|---|
| Registry lookup 耗时 | 待测 | 0 | 无真实测量 |
| RMI 远程调用耗时 | 待测 | 0 | 无真实测量 |
| 平均耗时 | 待测 | 0 | 无真实测量 |
| P95 耗时 | 待测 | 0 | 无真实测量 |
| 生产调用次数 | 待测 | 0 | 未接入生产入口 |
| 成功率 | 待测 | 0 | 无生产统计数据 |
| 跨 JVM / 跨主机调用 | 待测 | 0 | 当前仅同一测试 JVM 内通过 Registry/Stub 验证 |

### 5.9 截图占位

当前工作区 `A/` 下没有图片文件，以下截图均待补。截图不得包含数据库密码或完整连接信息。

| 截图位置 | 建议图注 | 状态 |
|---|---|---|
| RMI 服务启动日志 | `RMI 服务注册成功: rmi://...:1098/InventoryRmiQuery` | 待补 |
| RMI 单元测试结果 | `InventoryRmiClientTest` 4 个用例执行结果 | 待补 |
| RMI 集成测试结果 | 同一测试 JVM 内 Registry/Stub 调用及 DEMO 数据断言结果 | 待补 |

## 6. 与前两项重构任务的衔接

- 反射机制：通过运行时获取方法并调用，实现动态方法访问（`InventoryReflectionInvoker`）。
- JDK 动态代理：通过代理对象增强库存服务调用（`InventoryQueryProxyFactory` + `InventoryServiceInvocationHandler`）。
- Java RMI：进一步将库存查询能力扩展为 RMI 远程对象（`InventoryRmiClient` / `InventoryRmiServer` / `InventoryRmiQuery` / `InventoryRmiQueryImpl` / `RmiInventoryDetailDTO`）；本次验证范围为同一测试 JVM 内的 Registry/Stub 调用。

三项技术由本地动态调用 → 代理增强 → 远程对象访问递进。

- **接入边界**：RMI 服务端会随 Spring 应用启动，但 `InventoryRmiClient` 未被现有 Controller 或业务服务调用；当前 RMI 客户端入口仅用于集成测试。

## 7. 总结

- 本次 RMI 改造复用现有 WMS 库存查询能力，新增服务端注册、传输 DTO、客户端调用等组件，未改动原有业务 SQL 与逻辑。
- RMI 核心链路（客户端 → Registry → Stub → 服务端实现 → InventoryService → MyBatis → MySQL → DTO 返回客户端）已有历史测试记录；测试范围为同一测试 JVM 内 Registry/Stub 调用，当前 Surefire 报告未保留，跨 JVM/跨主机未验证。
- 当前 RMI 客户端未接入生产 Controller，不能表述为“已替换现有库存查询入口”。
- 未夸大性能数据：RMI 耗时、调用次数、成功率均待测，本文不声称性能提升。
