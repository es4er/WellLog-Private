# Java 反射机制改造 — WMS 库存查询（A 模块）

> 本文档记录 WellLog WMS 项目中，基于 Java 反射机制实现库存查询（`InventoryService.queryInventoryWithDetail`）的本次改造。
>
> **证据口径**：本文中的测试通过数量为文档历史记录；当前工作区未保留 `target/surefire-reports`，本次文档整理未重新执行测试。源码用例数量可通过测试源码核实。

## 1. 改造目的

在复用现有 WMS 库存查询业务（`InventoryService.queryInventoryWithDetail`）的前提下，引入 Java 反射机制，体现反射机制在业务系统中的实际应用；仅针对目标业务方法进行反射调用演示，不改变原有库存查询业务逻辑。

## 2. 改造前

- 原有调用方式：Controller 直接注入 `InventoryService`，通过接口方法调用 `queryInventoryWithDetail()` 完成库存查询。
- 涉及文件：`src/main/java/com/upc/wms/controller/InventoryController.java`（`GET /inventory/list-with-detail`）。
- 调用链：Controller → `InventoryService` → `InventoryServiceImpl` → `InvInventoryMapper.selectListWithDetail()` → `InvInventoryMapper.xml` JOIN 查询。

## 3. 改造后

- 新增：`src/main/java/com/upc/wms/remote/reflection/InventoryReflectionInvoker.java`
- 实现方式：
  - `@Component` 注册 Bean；
  - 构造器注入 `InventoryService`；
  - `InventoryService.class.getMethod("queryInventoryWithDetail")`、`Method.invoke(...)`；
  - 返回 `List<InvInventoryDetailVO>`，含空值/类型检查与反射异常处理。
- **生产接入现状**：本次改造新增的是独立反射调用入口，未替换原有 Controller。`InventoryController` 的 `GET /inventory/list-with-detail` 仍直接调用 `InventoryService.queryInventoryWithDetail()`；`InventoryReflectionInvoker` 当前仅由单元测试和集成测试调用。

## 4. 核心原理

- `Class.getMethod(String name, Class<?>... params)`：通过接口类型获取目标公开方法。
- `Method.invoke(Object target, Object... args)`：反射调用目标方法。
- `InvocationTargetException`：被调用方法抛出的异常被包装；通过 `getCause()` 取出根因后，`RuntimeException` 和 `Error` 原样抛出，其他异常包装为 `IllegalStateException`。

## 5. 调用流程

（本次改造新增了独立的反射调用入口；原有 Controller 直接调用路径仍保留，见第 2 节）

1. Spring 容器通过构造器注入获取 `InventoryService` Bean。
2. Invoker 通过反射获取 `queryInventoryWithDetail` Method。
3. 通过 `Method.invoke` 调用。
4. 转换并返回 `List<InvInventoryDetailVO>`。

### 5.1 Mermaid 调用流程图

```mermaid
flowchart LR
  subgraph prod [现有生产链路 - 未改造]
    C["InventoryController.listWithDetail"] --> S["InventoryService.queryInventoryWithDetail"]
  end
  subgraph demo [新增独立反射入口 - 当前仅测试调用]
    T["测试"] --> R["InventoryReflectionInvoker"]
    R -->|"Class.getMethod + Method.invoke"| S
  end
  S --> I["InventoryServiceImpl"]
  I --> M["InvInventoryMapper.selectListWithDetail"]
  M --> DB[(MySQL)]
```

## 6. 测试验证

> 以下测试数量和通过结果为文档历史记录。当前工作区未保留 `target/surefire-reports`，本次未重新执行测试；源码中的 `@Test` 数量可以核实，但历史通过结果不能视为本次复核结果。

### 6.1 单元测试

- 测试类：`src/test/java/com/upc/wms/remote/reflection/InventoryReflectionInvokerTest.java`
- 执行命令：`.\mvnw.cmd -Dtest=InventoryReflectionInvokerTest test`
- 历史记录：`Tests run: 5, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`。

### 6.2 集成测试

- 测试类：`src/test/java/com/upc/wms/remote/reflection/InventoryReflectionInvokerIntegrationTest.java`
- 执行命令：`.\mvnw.cmd -Dtest=InventoryReflectionInvokerIntegrationTest test`
- 历史记录：`Tests run: 1, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`。

### 6.3 测试覆盖统计

| 测试类 | 层级 | 源码 `@Test` 数 | 历史执行结果（文档记录） | 当前证据状态 |
|---|---|---:|---|---|
| `InventoryReflectionInvokerTest` | 单元 | 5 | 5/5 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| `InventoryReflectionInvokerIntegrationTest` | 集成 | 1 | 1/1 通过，0 失败/错误/跳过 | 无当前 Surefire 报告 |
| **合计** |  | **6** | **6/6 通过** | **历史记录，当前不可复核** |

### 6.4 实际运行结果

以下数据来自集成测试中的真实数据库断言和文档历史记录，本次未重新执行：

| 字段 | 验证值 | 来源 |
|---|---|---|
| 物料编码 | `DEMO-MAT-001` | `InventoryReflectionInvokerIntegrationTest` 断言 |
| 批次编号 | `DEMO-BATCH-001` | 同上 |
| 库位编码 | `DEMO-A-01` | 同上 |
| 可用库存 | `20` | 同上 |
| 目标方法调用次数 | 1 次 | `invokeQueryInventoryWithDetail_invokesTargetMethodOnce` 单元测试断言 |

### 6.5 性能指标

| 指标 | 当前值 | 样本量 | 说明 |
|---|---|---:|---|
| 单次反射调用耗时 | 待测 | 0 | 无真实测量 |
| 平均耗时 | 待测 | 0 | 无真实测量 |
| P95 耗时 | 待测 | 0 | 无真实测量 |
| 生产调用次数 | 待测 | 0 | 未接入生产入口 |
| 成功率 | 待测 | 0 | 无生产统计数据 |
| 相对直接调用的性能提升 | 待测 | 0 | 不得声称性能提升 |

## 7. 改造前后对比

| 维度 | 改造前 | 改造后 | 证据/说明 |
|---|---|---|---|
| 调用入口 | Controller 直接注入并调用 `InventoryService` | 新增 `InventoryReflectionInvoker` 独立入口 | `InventoryController` 第 35 行仍直接调用 |
| 调用方式 | 接口方法直接调用 | `Class.getMethod()` + `Method.invoke()` | `InventoryReflectionInvoker` 源码 |
| 灵活性 | 固定方法名/签名 | 可按方法名反射获取 | 反射机制特性 |
| 核心类 | `InventoryController`、`InventoryService` | `InventoryReflectionInvoker` | 源码 |
| 异常处理 | 业务异常直接抛出 | `RuntimeException`/`Error` 原样抛出，其他异常包装为 `IllegalStateException` | 单元测试覆盖 |
| 适用场景 | 常规业务调用 | 课程实验 / 解耦演示 | 本次改造定位 |
| 业务复用 | `queryInventoryWithDetail()` | 同一方法、同一 SQL | 未改变业务逻辑 |
| 生产接入 | 原有 Controller 链路 | 未替换原链路，Invoker 仅测试调用 | 全仓检索未发现生产调用 |
| 性能数据 | 无 | 待测 | 无真实测量 |

### 7.1 截图占位

当前工作区 `A/` 下没有图片文件，以下截图均待补。截图不得包含密码、Token 或其他凭据。

| 截图位置 | 建议图注 | 状态 |
|---|---|---|
| `GET /inventory/list-with-detail` 响应 | 原有 Controller 库存明细查询 JSON 响应 | 待补 |
| 反射单元测试结果 | `InventoryReflectionInvokerTest` 5 个用例执行结果 | 待补 |
| 反射集成测试结果 | 真实数据库 DEMO 数据断言结果 | 待补 |

### 7.2 效果分析

- 反射机制实现了按方法名动态获取和调用已有业务方法，适合课程演示和解耦展示。
- 反射入口没有替换原有 Controller，当前业务请求仍走直接调用链路；不能表述为“已完成生产链路替换”。
- 反射存在可读性下降、异常包装和理论性能开销，但当前没有测量数据，不能量化性能影响。

## 8. 总结

- 本次改造利用 Java 反射复用现有 WMS 库存查询能力，未改动原有业务 SQL 与逻辑。
- 反射机制在本项目中的实际作用：按方法名动态获取并调用已有业务方法，便于教学演示与解耦。
- 局限性：反射存在可读性下降、异常包装和理论性能开销；当前没有真实耗时数据，不建议据此作高频场景的性能结论。
