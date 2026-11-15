# Java JDK 动态代理——功能对比文档

> **证据口径**：本文中的测试通过数量为文档历史记录；当前工作区未保留 `target/surefire-reports`，本次文档整理未重新执行测试。源码用例数量可通过测试源码核实。

## 1. 功能名称

Java JDK 动态代理（JDK Dynamic Proxy）：基于 JDK 原生 `java.lang.reflect.Proxy` 机制包装 `InventoryService` 接口。本任务本次主要针对库存查询场景验证代理调用、日志和异常处理机制；代理工厂作用于整个接口，未实现只读方法限制，也未替换 Spring 容器中的原始 `InventoryService` Bean。

## 2. 实现目的

- 复用现有 `InventoryService` 接口与实现，不改动任何业务代码（Service/Impl/Mapper/SQL/Controller）。
- 本次主要针对库存查询链路验证代理调用；代理对象覆盖整个 `InventoryService` 接口，未实现只读方法白名单或只读访问限制。
- 预留后续任务扩展空间（Java RMI / Web Service 等），代理层可作为接入点。

## 3. 实现前的情况

- 原有业务调用方直接注入 `InventoryService`，通过 Spring 管理的 Service Bean 调用 `InventoryServiceImpl.queryInventoryWithDetail`。
- 原有调用链路为：Controller → InventoryService → Mapper。
- 原有调用方式没有通过本次新增的 JDK 动态代理处理器统一封装方法调用日志、耗时统计和异常处理，相关功能需要额外编写代码实现。

## 4. 实现后的情况

- 新增 `InventoryQueryProxyFactory`：使用 `@Component` 注解，通过构造器注入真实 `InventoryService`，提供 `create()` 方法创建动态代理对象。
- 新增 `InventoryServiceInvocationHandler`：实现 `InvocationHandler` 接口，持有真实目标对象，负责拦截代理方法调用，并统一进行日志记录、耗时统计和异常处理。
- 在使用动态代理的调用场景中，调用链路为：`InventoryQueryProxyFactory.create()` → `Proxy.newProxyInstance()` → `InventoryServiceInvocationHandler.invoke()` → `method.invoke(target, args)` → `InventoryServiceImpl`。
- 本次实现新增了独立的代理调用入口，没有修改原有 Controller、Service、Mapper 等业务代码。原有业务调用方式保持不变，动态代理通过专门的工厂创建和调用。
- **生产接入现状**：`InventoryController` 仍直接调用 `InventoryService`；`InventoryQueryProxyFactory.create()` 创建的代理对象未被 Controller 或其他生产代码使用，也未替换 Spring 管理的 `InventoryService` Bean。当前代理调用入口仅由测试使用。

### 4.1 改造前后对比

| 维度 | 改造前 | 改造后 | 证据/说明 |
|---|---|---|---|
| 调用入口 | Controller 直接注入 `InventoryService` | 新增 `InventoryQueryProxyFactory.create()` 独立入口 | `InventoryController` 仍直接调用 |
| 调用方式 | 接口方法直接调用 | JDK 动态代理转发 | `Proxy.newProxyInstance()` |
| 核心类 | `InventoryController`、`InventoryService` | `InventoryQueryProxyFactory`、`InventoryServiceInvocationHandler` | 源码 |
| 横切逻辑 | 无统一日志/耗时统计 | Handler 统一记录方法名、状态、耗时 | Handler 源码 |
| 异常处理 | 业务异常直接抛出 | `RuntimeException`/`Error` 原样抛出，其他异常包装为 `RuntimeException` | 单元测试覆盖 |
| Spring Bean 关系 | 原 `InventoryService` Bean 不变 | 新代理对象不替换原 Bean | 源码 |
| 业务复用 | `queryInventoryWithDetail()` | 同一方法、同一 SQL | 未改变业务逻辑 |
| 生产接入 | 原有 Controller 链路 | 未接入，仅测试调用 | 全仓检索未发现生产调用 |
| 性能数据 | 无 | 仅单次 68 ms 日志，平均/P95 待测 | 样本量 1，不作性能结论 |

## 5. 核心实现类及其职责

### 5.1 InventoryServiceInvocationHandler

- 实现 `java.lang.reflect.InvocationHandler`。
- 构造器校验 `target` 非空，传入 null 时抛出 `IllegalArgumentException`。
- 通过 `method.invoke(target, args)` 调用真实 `InventoryService`。
- 使用 `System.nanoTime()` 统计方法执行耗时。
- 使用 Lombok `@Slf4j` 记录日志，包含方法名、执行状态和耗时毫秒数。
- 使用 try-finally 保证正常和异常场景下均能记录执行耗时与状态。
- 捕获 `InvocationTargetException`，解包后按类型处理：`RuntimeException` 和 `Error` 原样抛出，其他异常包装为 `RuntimeException`。

### 5.2 InventoryQueryProxyFactory

- 使用 `@Component` 注解，通过构造器注入真实 `InventoryService` Bean。
- `create()` 方法使用 `Proxy.newProxyInstance(InventoryService.class.getClassLoader(), new Class<?>[]{InventoryService.class}, new InventoryServiceInvocationHandler(inventoryService))` 创建代理对象，并返回 `InventoryService` 类型对象。
- 代理对象持有真实目标对象，不进行二次代理，避免递归代理。

## 6. 动态代理的工作流程

1. `InventoryQueryProxyFactory.create()` 创建动态代理。
2. 外部调用 `InventoryService` 类型代理对象的 `queryInventoryWithDetail()` 方法。
3. JDK 动态代理底层将方法调用转发给 `InventoryServiceInvocationHandler.invoke()`。
4. Handler 记录方法开始执行的时间。
5. 调用 `method.invoke(target, args)` 执行真实业务方法。
6. 在 finally 中计算执行耗时并记录日志；发生异常时，解包 `InvocationTargetException`：`RuntimeException`/`Error` 原样抛出，其他异常包装为 `RuntimeException`。

### 6.1 Mermaid 调用流程图

```mermaid
flowchart LR
  subgraph prod [现有生产链路 - 未改造]
    C["InventoryController"] --> S["InventoryService.queryInventoryWithDetail"]
  end
  subgraph demo [新增动态代理入口 - 当前仅测试调用]
    T["测试"] --> F["InventoryQueryProxyFactory.create"]
    F --> P["JDK 动态代理对象"]
    P --> H["InventoryServiceInvocationHandler.invoke"]
    H -->|"method.invoke(target, args)"| S
  end
  S --> I["InventoryServiceImpl"]
  I --> M["InvInventoryMapper.selectListWithDetail"]
  M --> DB[(MySQL)]
```

## 7. 方法调用日志和耗时统计机制

- 使用项目现有 Lombok `@Slf4j` 日志风格。
- 开始计时：`long startTime = System.nanoTime()`。
- finally 中计算耗时：`long costMs = (System.nanoTime() - startTime) / 1_000_000L`。
- 方法执行成功时，记录包含方法名、`SUCCESS` 状态和耗时的 info 日志。
- 方法执行异常时，记录包含方法名、`THROW` 状态和耗时的 error 日志。
- 日志统一包含方法名、执行状态和耗时（毫秒），便于定位方法调用情况和分析执行时间。

## 8. 异常传播处理机制

- 当 `method.invoke` 调用目标方法时发生异常，会抛出 `InvocationTargetException`。
- Handler 捕获异常并解包其 `cause`：
  - `RuntimeException`：原样抛出；
  - `Error`：原样抛出；
  - 其他异常：包装为 `RuntimeException` 后抛出。
- 不吞掉目标方法异常，也不改变正常调用的返回值，保证代理调用与真实目标方法之间的基本行为一致。

## 9. 单元测试和真实数据库集成测试结果

> 以下通过数量和日志为文档历史记录。当前工作区未保留 `target/surefire-reports`，本次未重新执行测试；源码中的 `@Test` 数量可以核实。

### 9.1 单元测试

采用 JUnit 5、Mockito 和 AssertJ 对动态代理核心组件进行测试。

- `InventoryServiceInvocationHandlerTest`：包含 4 个测试用例，文档记录全部通过（4/4），主要验证正常调用、目标方法调用次数、异常传播以及空目标校验。
- `InventoryQueryProxyFactoryTest`：包含 3 个测试用例，文档记录全部通过（3/3），主要验证代理对象创建、接口类型以及代理调用结果。

文档记录的单元测试合计为 **7/7 通过**。

### 9.2 真实数据库集成测试

通过 `InventoryQueryProxyIntegrationTest` 启动真实 Spring Boot 容器，注入 `InventoryQueryProxyFactory`，创建 JDK 动态代理，并调用真实 `InventoryService` 查询库存数据。

测试过程中，MySQL 数据库连接成功建立，动态代理能够正常调用真实库存查询方法。测试通过预设数据验证查询结果，包括物料编码 `DEMO-MAT-001`、批次编码 `DEMO-BATCH-001`、库位编码 `DEMO-A-01`，以及可用库存数量 `20`。

真实数据库集成测试共执行两次，文档记录两次均通过。测试过程中均完成了 Spring Boot 容器启动、MySQL 连接建立、代理方法调用及查询结果验证。

最近一次测试的关键日志如下：

```text
HikariPool-1 - Added connection
HikariPool-1 - Start completed.

InventoryService.queryInventoryWithDetail
invoked, status SUCCESS, cost 68 ms

Tests run: 1, Failures: 0, Errors: 0, Skipped: 0
BUILD SUCCESS
```

> 上述日志中的 `cost 68 ms` 是单次执行样例，样本量为 1，不能直接作为平均耗时或性能提升依据。

### 9.3 测试结果汇总

| 测试项目 | 执行情况 | 测试结果 |
|---|---:|---|
| InvocationHandler 单元测试 | 4 个用例 | 4/4 通过 |
| ProxyFactory 单元测试 | 3 个用例 | 3/3 通过 |
| 真实数据库集成测试 | 执行 2 次 | 2/2 通过 |
| **文档记录累计执行次数** | **9 次** | **历史记录全部通过** |

其中，单元测试包含 7 个不同测试用例，集成测试为 1 个测试用例；文档记录集成测试成功执行两次。因此，共有 **8 个不同测试用例，累计执行 9 次**。

此外，测试启动过程中出现 RabbitMQ 连接警告（`Broker not available` / `Connection refused`）。该问题未影响本次测试所需的 MySQL 数据库连接、动态代理调用和测试断言，最终 Maven 构建成功。

### 9.4 测试覆盖统计

| 测试类 | 层级 | 源码 `@Test` 数 | 历史执行结果（文档记录） | 当前证据状态 |
|---|---|---:|---|---|
| `InventoryServiceInvocationHandlerTest` | 单元 | 4 | 4/4 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryQueryProxyFactoryTest` | 单元 | 3 | 3/3 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryQueryProxyIntegrationTest` | 集成 | 1 | 执行 2 次，2/2 通过 | 无当前 Surefire 报告 |
| **合计** |  | **8 个唯一用例** | **7/7 单元 + 2/2 集成；累计执行 9 次** | **历史记录，当前不可复核** |

### 9.5 实际运行结果

以下数据来自真实数据库集成测试和文档历史日志，本次未重新执行：

| 项目 | 结果 | 来源 |
|---|---|---|
| 物料编码 | `DEMO-MAT-001` | `InventoryQueryProxyIntegrationTest` 断言 |
| 批次编号 | `DEMO-BATCH-001` | 同上 |
| 库位编码 | `DEMO-A-01` | 同上 |
| 可用库存 | `20` | 同上 |
| 目标方法调用次数 | 1 次 | `queryInventoryWithDetail_invokesTargetMethodOnce` 单元测试断言 |
| 单次代理调用日志 | `status SUCCESS, cost 68 ms` | 文档历史日志，样本量 1 |

### 9.6 性能指标

| 指标 | 当前值 | 样本量 | 说明 |
|---|---|---:|---|
| 单次代理调用耗时 | 68 ms（仅单次日志） | 1 | 不能作为平均值或性能结论 |
| 平均耗时 | 待测 | 0 | 无真实测量 |
| P95 耗时 | 待测 | 0 | 无真实测量 |
| 生产调用次数 | 待测 | 0 | 未接入生产入口 |
| 成功率 | 待测 | 0 | 无生产统计数据 |
| 相对直接调用的性能提升 | 待测 | 0 | 不得声称性能提升 |

### 9.7 截图占位

当前工作区 `A/` 下没有图片文件，以下截图均待补。截图不得包含数据库连接串、密码、Token 或其他凭据。

| 截图位置 | 建议图注 | 状态 |
|---|---|---|
| 动态代理调用日志 | `InventoryService.queryInventoryWithDetail invoked, status SUCCESS, cost ... ms` | 待补 |
| 动态代理单元测试结果 | 4 + 3 个单元测试执行结果 | 待补 |
| 真实数据库集成测试结果 | 代理查询 DEMO 数据及测试通过结果 | 待补 |

## 10. 本次功能的实际效果与总结

- 本次实现新增了独立的动态代理调用入口，将方法调用日志、执行耗时统计和异常处理集中封装在代理层，降低这些横切逻辑与业务代码之间的耦合，便于后续统一维护和扩展。
- 未改变原有业务逻辑，库存查询语义、SQL 和 VO 结构保持不变，也未修改原有 Controller、Service、Mapper 等业务代码。
- 动态代理主要改善了方法调用过程的统一管理能力，不代表业务执行性能得到提升。代理机制存在理论上的反射调用开销，但当前没有测量数据，本次不作性能提升或性能下降结论。
- 本次完成了 Java JDK 动态代理任务（任务 2）的设计、核心代码实现、单元测试、真实数据库集成验证及功能文档整理。文档历史记录中单元测试 7/7 通过，真实数据库集成测试两次执行均通过；当前工作区未保留对应 Surefire 报告。
- 本次实现为后续 Java RMI、Web Service 等远程调用和服务扩展任务提供了独立基础，但代理入口尚未接入生产 Controller，相关远程功能也不属于本次任务范围。