# Java JDK 动态代理——功能对比文档

## 1. 功能名称

Java JDK 动态代理（JDK Dynamic Proxy）：基于 JDK 原生 `java.lang.reflect.Proxy` 机制，为 `InventoryService` 创建动态代理，统一封装库存查询等只读业务方法的调用。

## 2. 实现目的

- 复用现有 `InventoryService` 接口与实现，不改动任何业务代码（Service/Impl/Mapper/SQL/Controller）。
- 为库存查询等只读链路提供统一的动态调用入口。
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

## 5. 核心实现类及其职责

### 5.1 InventoryServiceInvocationHandler

- 实现 `java.lang.reflect.InvocationHandler`。
- 构造器校验 `target` 非空，传入 null 时抛出 `IllegalArgumentException`。
- 通过 `method.invoke(target, args)` 调用真实 `InventoryService`。
- 使用 `System.nanoTime()` 统计方法执行耗时。
- 使用 Lombok `@Slf4j` 记录日志，包含方法名、执行状态和耗时毫秒数。
- 使用 try-finally 保证正常和异常场景下均能记录执行耗时与状态。
- 捕获 `InvocationTargetException`，解包后传播原始异常：`RuntimeException` 和 `Error` 原样抛出，其他异常包装为 `RuntimeException`。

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
6. 在 finally 中计算执行耗时并记录日志；发生异常时，解包 `InvocationTargetException` 并传播原始异常。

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

### 9.1 单元测试

采用 JUnit 5、Mockito 和 AssertJ 对动态代理核心组件进行测试。

- `InventoryServiceInvocationHandlerTest`：包含 4 个测试用例，全部通过（4/4），主要验证正常调用、目标方法调用次数、异常传播以及空目标校验。
- `InventoryQueryProxyFactoryTest`：包含 3 个测试用例，全部通过（3/3），主要验证代理对象创建、接口类型以及代理调用结果。

单元测试合计 **7/7 通过**。

### 9.2 真实数据库集成测试

通过 `InventoryQueryProxyIntegrationTest` 启动真实 Spring Boot 容器，注入 `InventoryQueryProxyFactory`，创建 JDK 动态代理，并调用真实 `InventoryService` 查询库存数据。

测试过程中，MySQL 数据库连接成功建立，动态代理能够正常调用真实库存查询方法。测试通过预设数据验证查询结果，包括物料编码 `DEMO-MAT-001`、批次编码 `DEMO-BATCH-001`、库位编码 `DEMO-A-01`，以及可用库存数量 `20`。

真实数据库集成测试共执行两次，两次均通过。测试过程中均完成了 Spring Boot 容器启动、MySQL 连接建立、代理方法调用及查询结果验证。

最近一次测试的关键日志如下：

```text
HikariPool-1 - Added connection
HikariPool-1 - Start completed.

InventoryService.queryInventoryWithDetail
invoked, status SUCCESS, cost 68 ms

Tests run: 1, Failures: 0, Errors: 0, Skipped: 0
BUILD SUCCESS
```

### 9.3 测试结果汇总

| 测试项目 | 执行情况 | 测试结果 |
|---|---:|---|
| InvocationHandler 单元测试 | 4 个用例 | 4/4 通过 |
| ProxyFactory 单元测试 | 3 个用例 | 3/3 通过 |
| 真实数据库集成测试 | 执行 2 次 | 2/2 通过 |
| **累计成功执行次数** | **9 次** | **全部通过** |

其中，单元测试包含 7 个不同测试用例，集成测试为 1 个测试用例并成功执行两次。因此，共有 **8 个不同测试用例，累计成功执行 9 次**。

此外，测试启动过程中出现 RabbitMQ 连接警告（`Broker not available` / `Connection refused`）。该问题未影响本次测试所需的 MySQL 数据库连接、动态代理调用和测试断言，最终 Maven 构建成功。

## 10. 本次功能的实际效果与总结

- 本次实现新增了独立的动态代理调用入口，将方法调用日志、执行耗时统计和异常处理集中封装在代理层，降低这些横切逻辑与业务代码之间的耦合，便于后续统一维护和扩展。
- 未改变原有业务逻辑，库存查询语义、SQL 和 VO 结构保持不变，也未修改原有 Controller、Service、Mapper 等业务代码。
- 动态代理主要改善了方法调用过程的统一管理能力，不代表业务执行性能得到提升。由于代理机制存在一定的反射调用开销，本次不作性能提升结论。
- 本次完成了 Java JDK 动态代理任务（任务 2）的设计、核心代码实现、单元测试、真实数据库集成验证及功能文档整理。单元测试 7/7 通过，真实数据库集成测试两次执行均通过。
- 本次实现为后续 Java RMI、Web Service 等远程调用和服务扩展任务提供了基础，但相关功能不属于本次任务范围。