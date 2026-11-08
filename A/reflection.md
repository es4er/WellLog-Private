# Java 反射机制改造 — WMS 库存查询（A 模块）

> 本文档记录 WellLog WMS 项目中，基于 Java 反射机制实现库存查询（`InventoryService.queryInventoryWithDetail`）的本次改造。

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

## 4. 核心原理

- `Class.getMethod(String name, Class<?>... params)`：通过接口类型获取目标公开方法。
- `Method.invoke(Object target, Object... args)`：反射调用目标方法。
- `InvocationTargetException`：被调用方法抛出的异常被包装；通过 `getCause()` 取出原始业务异常并重新抛出。

## 5. 调用流程

（本次改造后，调用流程调整为经 `InventoryReflectionInvoker` 反射调用；原有 Controller 直接调用路径见第 2 节）

1. Spring 容器通过构造器注入获取 `InventoryService` Bean。
2. Invoker 通过反射获取 `queryInventoryWithDetail` Method。
3. 通过 `Method.invoke` 调用。
4. 转换并返回 `List<InvInventoryDetailVO>`。

## 6. 测试验证

### 6.1 单元测试

- 测试类：`src/test/java/com/upc/wms/remote/reflection/InventoryReflectionInvokerTest.java`
- 执行命令：`.\mvnw.cmd -Dtest=InventoryReflectionInvokerTest test`
- 结果：`Tests run: 5, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`。

### 6.2 集成测试

- 测试类：`src/test/java/com/upc/wms/remote/reflection/InventoryReflectionInvokerIntegrationTest.java`
- 执行命令：`.\mvnw.cmd -Dtest=InventoryReflectionInvokerIntegrationTest test`
- 结果：`Tests run: 1, Failures: 0, Errors: 0, Skipped: 0`；`BUILD SUCCESS`。

### 6.3 真实数据

- 已成功查询并验证真实 MySQL 数据：
  - `itemCode = DEMO-MAT-001`
  - `batchNo = DEMO-BATCH-001`
  - `locationCode = DEMO-A-01`
  - `availableQty = 20`

## 7. 改造前后对比

| 维度 | 改造前 | 改造后 |
| --- | --- | --- |
| 调用方式 | Controller 直接调用 `inventoryService.queryInventoryWithDetail()` | Invoker 通过反射调用 |
| 灵活性 | 固定方法名/签名 | 可按反射获取方法 |
| 性能开销 | 无额外开销 | 反射有额外开销 |
| 异常处理 | 直接抛出 | 需解耦包装 |
| 适用场景 | 常规调用 | 课程实验 / 解耦演示 |

## 8. 总结

- 本次改造利用 Java 反射复用现有 WMS 库存查询能力，未改动原有业务 SQL 与逻辑。
- 反射机制在本项目中的实际作用：按方法名动态获取并调用已有业务方法，便于教学演示与解耦。
- 局限性：反射有性能开销、可读性降低、需自行处理异常；不建议用于高频或复杂场景。
