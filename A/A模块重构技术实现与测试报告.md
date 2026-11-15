# WellLog 测井装备智能仓储协同调度平台 A 模块重构技术实现与测试报告

| 项目 | 内容 |
|---|---|
| 报告名称 | WellLog 测井装备智能仓储协同调度平台 A 模块重构技术实现与测试报告 |
| 项目名称 | WellLog 测井装备智能仓储协同调度平台 |
| 模块 | A 模块 |
| 技术范围 | Java 反射机制、JDK 动态代理、Java RMI、Spring Web Services（SOAP） |
| 报告性质 | 技术实现与测试报告（仅技术实现与验证，不涉及对既有生产功能的改动） |
| 撰写日期 | 2026 年 11 月 |

---

## 摘要

本报告围绕 WellLog 测井装备智能仓储协同调度平台的 A 模块，对库存查询服务 `InventoryService.queryInventoryWithDetail()` 的四种重构与验证方式进行了技术实现层面的梳理与测试情况说明。A 模块在不改动既有生产库存业务逻辑的前提下，以"同一库存明细查询业务"为切入点，分别实现了四条独立的调用链路：基于 Java 反射机制的 `InventoryReflectionInvoker`、基于 JDK 动态代理的 `InventoryQueryProxyFactory` 与 `InventoryServiceInvocationHandler`、基于 Java RMI 的 `InventoryRmiQuery`/`InventoryRmiQueryImpl`/`InventoryRmiServer`/`InventoryRmiClient`，以及基于 Spring Web Services（SOAP）的 `InventoryWsEndpoint`/`InventoryWsClientImpl`。

四项技术均以 Spring 容器管理的 `InventoryService` 作为最终业务入口，最终委托给 `InventoryServiceImpl` 与 `InvInventoryMapper.selectListWithDetail()`，从而复用了原有的库存明细查询逻辑，避免了业务逻辑在多条调用链路上的重复实现。在测试方面，本模块针对四项技术分别编写了单元测试与集成测试，覆盖了正常查询、空结果、异常传播、目标方法调用次数、DTO 序列化、Registry 查找与远程调用、SOAP 报文编解码、JWT 认证与匿名访问拒绝等场景。

需要说明的是，本报告是基于当前源码、配置与既有文档记录整理的技术实现与测试报告，其核心结论以代码实现为准；当前工作区未保留 Maven 生成的 `target/surefire-reports` 报告，因此历史测试通过结果仅作为"已有文档记录"呈现，并明确标注为"测试结果待实际运行确认"，不作为本次重新运行的结果。四项技术均未接管生产 REST 主流程，属于技术实现与验证范畴。

---

## 1 项目背景与重构目标

### 1.1 项目业务背景

WellLog 测井装备智能仓储协同调度平台面向测井装备的仓储管理场景，围绕物料、批次、库位、库存余额、出入库流水、冻结/解冻、安全库存预警等业务展开。平台对库存数据的查询与维护有较强的实时性与一致性要求，库存查询能力是入库、出库、盘点、移库等业务环节共用的基础能力。

在本项目中，库存模块的核心查询服务由 `InventoryService` 接口及其实现类 `InventoryServiceImpl` 提供，其中 `queryInventoryWithDetail()` 用于返回包含物料编码、物料名称、批次号、库位编码、各库存数量及库存状态等字段的库存明细列表。该方法是系统对外查询库存明细的统一入口，也是本次 A 模块重构所复用的目标业务方法。

### 1.2 本次 A 模块重构的任务与目标

A 模块的重构任务并非改变库存查询业务本身，而是在不修改既有业务逻辑的前提下，验证并落地四种不同的调用与集成技术，考察同一库存查询业务在不同技术形态下的实现方式与可测试性。具体目标包括：

1. 使用 Java 反射机制，以运行时解析方法的方式调用 `queryInventoryWithDetail()`，验证反射调用对既有业务方法的复用能力；
2. 使用 JDK 动态代理，在目标对象外层生成代理，统一记录方法调用耗时与状态，验证代理对横切逻辑的承载能力；
3. 使用 Java RMI，将库存查询能力以远程接口形式导出并供客户端通过 Registry 与 Stub 调用，验证基于 Java 序列化的远程方法调用链路；
4. 使用 Spring Web Services（SOAP），以 XSD 定义契约、以 WSDL 暴露服务、以 `WebServiceTemplate` 发起 SOAP 调用，验证基于 XML 消息的服务集成能力。

### 1.3 四项技术解决的问题与相互关系

四项技术解决的是不同层面的问题，但都以 `queryInventoryWithDetail()` 为共同业务载体：

- **Java 反射**解决"运行时按名称定位并调用方法"的问题，重点在于方法的动态发现与统一调用入口；
- **JDK 动态代理**解决"在不侵入目标类的前提下为接口方法添加统一处理逻辑"的问题，重点在于横切逻辑（耗时记录、异常处理）的集中管理；
- **Java RMI**解决"将本地服务以远程接口形式暴露并跨进程/跨主机调用"的问题，重点在于远程接口、Registry、Stub 与对象序列化；
- **Spring Web Services（SOAP）**解决"以标准化的 XML 契约与消息协议对外提供服务集成"的问题，重点在于 XSD/WSDL 契约、SOAP 消息编解码与 HTTP 传输。

四项技术之间并非相互替代，而是从"方法级灵活调用 → 接口级代理增强 → Java 原生远程调用 → 标准化服务集成"逐步扩展调用链路的层次。它们的共同点在于：最终都回到 Spring 管理的 `InventoryService`，复用同一库存明细查询业务。

### 1.4 工作边界

本次工作属于**技术实现与验证**。四项技术新增的调用路径主要用于独立验证与技术集成，并未全部接管生产业务主流程。现有 REST 接口 `InventoryController` 仍然直接调用 Spring 容器管理的 `InventoryService`。因此，本报告不将 A 模块描述为"已完成整个系统的分布式改造"。

---

## 2 系统原有结构与总体设计

### 2.1 原有库存查询业务链路

系统原有的库存明细查询链路如下：

- 表现层：`InventoryController`（`@RestController`，映射 `/inventory`）暴露 `GET /inventory/list-with-detail`，在其 `listWithDetail()` 方法中直接调用 `inventoryService.queryInventoryWithDetail()`；
- 服务层：`InventoryService` 接口声明 `queryInventoryWithDetail()`，`InventoryServiceImpl` 实现该方法，内部调用 `invInventoryMapper.selectListWithDetail()`；
- 持久层：`InvInventoryMapper` 是 MyBatis-Plus 的 Mapper 接口，其对应的 `mappers/InvInventoryMapper.xml` 中定义了 `selectListWithDetail` 查询，通过 `LEFT JOIN md_item`、`md_batch`、`wh_location` 关联物料、批次、库位信息，返回 `InvInventoryDetailVO` 列表。

`InvInventoryDetailVO` 与 `selectListWithDetail` 的字段包括：`inventoryId`、`warehouseId`、`locationId`、`itemId`、`batchId`、`itemCode`、`itemName`、`batchNo`、`locationCode`、`onhandQty`、`availableQty`、`reservedQty`、`frozenQty`、`inventoryStatus`、`lastTxnAt`。

### 2.2 核心组件关系

| 组件 | 类型 | 职责 |
|---|---|---|
| `InventoryController` | `@RestController` | 对外暴露 REST 接口，直接调用 `InventoryService` |
| `InventoryService` | 接口 | 库存查询与库存操作的方法契约 |
| `InventoryServiceImpl` | `@Service` | `InventoryService` 实现，委托 Mapper 完成数据访问 |
| `InvInventoryMapper` | MyBatis-Plus Mapper | 提供 `selectListWithDetail()` 等查询方法 |
| `InvInventoryDetailVO` | POJO | 库存明细查询的返回视图对象 |

### 2.3 四项技术如何围绕 `queryInventoryWithDetail()` 展开

四项技术均以 `InventoryService.queryInventoryWithDetail()` 作为最终业务入口，构成四条独立的调用链路：

| 调用链路 | 入口组件 | 业务入口 | 数据出口 |
|---|---|---|---|
| 反射 | `InventoryReflectionInvoker` | 反射调用 `InventoryService.queryInventoryWithDetail()` | `List<InvInventoryDetailVO>` |
| 动态代理 | `InventoryQueryProxyFactory` → `InventoryServiceInvocationHandler` | 代理转发到目标 `InventoryService` | `List<InvInventoryDetailVO>` |
| RMI | `InventoryRmiClient` → `InventoryRmiQueryImpl` | `InventoryRmiQueryImpl` 委托 `InventoryService` | `List<RmiInventoryDetailDTO>` |
| SOAP | `InventoryWsClientImpl` → `InventoryWsEndpoint` | `InventoryWsEndpoint` 委托 `InventoryService` | `List<WsInventoryDetailDTO>` |

其中反射与动态代理直接复用 `InvInventoryDetailVO` 作为返回类型；RMI 与 SOAP 因需要跨序列化/编解码，分别引入了 `RmiInventoryDetailDTO` 与 `WsInventoryDetailDTO`，字段与 `InvInventoryDetailVO` 一一对应，并在服务端将 VO 转换为 DTO 后返回。

### 2.4 总体架构图

```mermaid
flowchart LR
    subgraph 生产主流程
        U[客户端] --> C[InventoryController REST]
        C --> S[InventoryService 接口]
    end

    S --> I[InventoryServiceImpl]
    I --> M[InvInventoryMapper.selectListWithDetail]
    M --> DB[(MySQL)]

    subgraph 独立验证与技术集成链路
        R[InventoryReflectionInvoker] -- 反射 invoke --> S
        P[InventoryQueryProxyFactory] -- JDK 代理 --> S
        RC[InventoryRmiClient] -- Registry/Stub --> RS[InventoryRmiQueryImpl]
        RS --> S
        WC[InventoryWsClientImpl] -- SOAP over HTTP --> EP[InventoryWsEndpoint]
        EP --> S
    end
```

> 说明：上图中四条新增链路与生产 REST 链路最终都汇聚到 `InventoryService`，再由 `InventoryServiceImpl` 统一委托 Mapper 访问数据库。四条新增链路为独立验证与技术集成所用，生产 REST 主流程仍由 `InventoryController` 直接调用 `InventoryService`。

【截图 1：项目整体结构与 A 模块代码目录，待补充】

- 建议截取窗口：IDE 项目树中 `src/main/java/com/upc/wms/remote` 下的 `reflection`、`proxy`、`rmi`、`ws` 四个包，以及 `A/` 目录下的文档结构。
- 建议内容：展示四个技术包及其主要类文件的目录层级。
- 证明事实：四项技术均以独立包组织，且共同位于 `remote` 命名空间下，说明其为相对独立的集成/验证模块。

【截图 2：原有库存查询业务链路关键代码，待补充】

- 建议截取窗口：`InventoryController.java` 的 `listWithDetail()` 方法、`InventoryServiceImpl.java` 的 `queryInventoryWithDetail()` 方法、`InvInventoryMapper.xml` 的 `selectListWithDetail` 查询。
- 证明事实：原有 REST 链路直接调用 `InventoryService.queryInventoryWithDetail()`，最终由 Mapper 关联查询返回库存明细。

---

## 3 Java 反射机制的实现与测试

### 3.1 Java 反射基本原理

Java 反射允许程序在运行时获取类的结构信息并调用其成员。对于方法调用而言，核心步骤如下：

1. 通过 `Class.getMethod(String name, Class<?>... parameterTypes)` 按方法名与参数类型在运行时定位 `Method` 对象；
2. 通过 `Method.invoke(Object obj, Object... args)` 在指定目标对象上调用该方法；
3. 若目标方法抛出受检异常，`invoke` 会将其包装为 `InvocationTargetException`，调用方需要从 `getCause()` 中还原真实异常。

反射的灵活性体现在"方法名可以延迟到运行时确定"，但代价是缺少编译期的类型与方法存在性检查，且需要显式处理 `ReflectiveOperationException` 与 `InvocationTargetException` 等异常。

### 3.2 `InventoryReflectionInvoker` 的职责与实现

`InventoryReflectionInvoker` 位于 `com.upc.wms.remote.reflection`，被标注为 `@Component`。它通过构造器注入 `InventoryService`，对外提供 `invokeQueryInventoryWithDetail()` 方法，使用反射调用 `InventoryService#queryInventoryWithDetail()` 并返回 `List<InvInventoryDetailVO>`。

关键实现（`InventoryReflectionInvoker.java`，第 30～70 行，节选）：

```java
public List<InvInventoryDetailVO> invokeQueryInventoryWithDetail() {
    Method method;
    try {
        method = InventoryService.class.getMethod("queryInventoryWithDetail");
    } catch (ReflectiveOperationException e) {
        throw new IllegalStateException("未找到 InventoryService 的 queryInventoryWithDetail 方法", e);
    }

    try {
        Object result = method.invoke(inventoryService);
        if (result == null) {
            return Collections.emptyList();
        }
        if (!(result instanceof List<?> resultList)) {
            throw new IllegalStateException(
                    "queryInventoryWithDetail 的返回值应为 List<InvInventoryDetailVO>，实际为: " + result.getClass().getName());
        }
        List<InvInventoryDetailVO> details = new ArrayList<>(resultList.size());
        for (Object item : resultList) {
            if (!(item instanceof InvInventoryDetailVO)) {
                throw new IllegalStateException(
                        "queryInventoryWithDetail 返回的列表元素应为 InvInventoryDetailVO，实际为: "
                                + (item == null ? "null" : item.getClass().getName()));
            }
            details.add((InvInventoryDetailVO) item);
        }
        return details;
    } catch (IllegalAccessException e) {
        throw new IllegalStateException("反射调用 InventoryService.queryInventoryWithDetail 失败", e);
    } catch (InvocationTargetException e) {
        Throwable cause = e.getCause();
        if (cause instanceof RuntimeException runtimeException) {
            throw runtimeException;
        }
        if (cause instanceof Error error) {
            throw error;
        }
        throw new IllegalStateException("反射调用 InventoryService.queryInventoryWithDetail 失败，未找到业务异常根因", cause);
    }
}
```

### 3.3 `getMethod()` 与 `Method.invoke()` 的具体用途

- `InventoryService.class.getMethod("queryInventoryWithDetail")`：在运行时从接口中定位无参方法 `queryInventoryWithDetail()`，返回 `Method` 对象。若方法不存在，抛出 `NoSuchMethodException`，实现中将其统一包装为 `IllegalStateException`，明确提示"未找到方法"。
- `method.invoke(inventoryService)`：在注入的 `InventoryService` 实例上执行该方法。由于反射调用返回类型是 `Object`，实现中进行了显式的类型校验：返回值为 `null` 时转换为空列表；返回值不是 `List` 或列表元素不是 `InvInventoryDetailVO` 时抛出 `IllegalStateException`，避免将错误的运行时类型静默传递到上层。

### 3.4 反射调用对原有库存查询业务的复用

`InventoryReflectionInvoker` 不持有任何查询业务逻辑，而是把目标方法定位与调用统一封装起来，最终仍调用 Spring 容器中的 `InventoryService`。因此，反射调用与实际 REST 调用走的是同一条 `InventoryServiceImpl` → `InvInventoryMapper` 数据链路，返回的数据结构与业务语义完全一致，避免在反射路径上复制业务规则。

### 3.5 测试设计与断言

反射部分的测试包括单元测试与集成测试两类。

**单元测试**（`InventoryReflectionInvokerTest`，5 个用例）：使用 Mockito 构造 `InventoryService` 的 mock，覆盖以下场景：

| 测试方法 | 场景 | 关键断言 |
|---|---|---|
| `invokeQueryInventoryWithDetail_returnsInventoryList` | 正常返回列表 | 结果非空、长度为 1、`inventoryId` 为 `1L` |
| `invokeQueryInventoryWithDetail_returnsEmptyListWhenServiceReturnsEmpty` | 目标返回空列表 | 结果非空且为空列表 |
| `invokeQueryInventoryWithDetail_invokesTargetMethodOnce` | 验证调用次数 | `verify(inventoryService, times(1)).queryInventoryWithDetail()` |
| `invokeQueryInventoryWithDetail_propagatesOriginalBusinessException` | 目标抛出业务异常 | 抛出 `IllegalStateException` 且消息为"库存查询失败" |
| `invokeQueryInventoryWithDetail_throwsWhenListElementTypeIsUnexpected` | 列表元素类型异常 | 抛出 `IllegalStateException` 且消息包含 `InvInventoryDetailVO` |

上述用例验证了反射调用的正常返回、空值处理、目标方法调用次数、原始业务异常传播，以及返回类型不匹配时的防御性检查。

**集成测试**（`InventoryReflectionInvokerIntegrationTest`，1 个用例）：使用 `@SpringBootTest(classes = WmsApplication.class)` 启动完整上下文，注入真实 `InventoryReflectionInvoker`，调用真实 `InventoryService` 查询数据库，并断言结果中存在物料编码为 `DEMO-MAT-001`、批次为 `DEMO-BATCH-001`、库位为 `DEMO-A-01`、可用库存为 `20` 的演示数据。

【截图 3：Java 反射实现关键代码，待补充】

- 建议截取窗口：`InventoryReflectionInvoker.java` 的 `invokeQueryInventoryWithDetail()` 方法。
- 证明事实：实现中通过 `getMethod()` 定位方法、`Method.invoke()` 执行调用，并对返回值类型与业务异常做了显式处理。

【截图 4：Java 反射测试结果，待补充】

- 建议截取窗口：运行 `InventoryReflectionInvokerTest` 与 `InventoryReflectionInvokerIntegrationTest` 后的终端输出或 IDE 测试面板。
- 证明事实：反射单元测试与集成测试的实际通过/失败情况。当前工作区未保留 Surefire 报告，该截图需在重新运行后补充，实际结果以运行输出为准。

---

## 4 JDK 动态代理的实现与测试

### 4.1 JDK 动态代理基本原理

JDK 动态代理基于 `java.lang.reflect.Proxy` 与 `InvocationHandler` 接口实现。其原理是：在运行时为指定接口动态生成一个代理类，代理类实现该接口的全部方法；对代理对象任意方法的调用，都会被转发到关联的 `InvocationHandler.invoke(Object proxy, Method method, Object[] args)` 中。`InvocationHandler` 负责在方法调用前后插入附加逻辑，并通过 `method.invoke(target, args)` 将调用委托给真实目标对象。

JDK 动态代理的一个重要约束是：代理对象只能基于接口创建，代理类只能覆盖接口中声明的方法，不能代理未在接口中声明的目标类自有方法。

### 4.2 `InventoryQueryProxyFactory` 与 `InventoryServiceInvocationHandler`

**`InventoryQueryProxyFactory`**（`com.upc.wms.remote.proxy`）是一个 `@Component`，通过构造器注入 `InventoryService`，在 `create()` 方法中使用 `Proxy.newProxyInstance()` 创建动态代理：

```java
public InventoryService create() {
    return (InventoryService) Proxy.newProxyInstance(
            InventoryService.class.getClassLoader(),
            new Class<?>[]{InventoryService.class},
            new InventoryServiceInvocationHandler(inventoryService));
}
```

- 类加载器：使用 `InventoryService` 接口的类加载器；
- 接口数组：仅包含 `InventoryService`，因此代理对象只覆盖该接口的方法；
- 调用处理器：`InventoryServiceInvocationHandler`，其内部持有真实目标对象 `inventoryService`。

**`InventoryServiceInvocationHandler`** 实现了 `InvocationHandler`，其 `invoke()` 方法记录耗时并委托目标对象执行：

```java
@Override
public Object invoke(Object proxy, Method method, Object[] args) throws Throwable {
    long startTime = System.nanoTime();
    boolean success = false;
    try {
        Object result = method.invoke(target, args);
        success = true;
        return result;
    } catch (InvocationTargetException e) {
        Throwable cause = e.getCause();
        if (cause instanceof RuntimeException runtimeException) {
            throw runtimeException;
        }
        if (cause instanceof Error error) {
            throw error;
        }
        throw new RuntimeException(cause);
    } finally {
        long costMs = (System.nanoTime() - startTime) / 1_000_000L;
        if (success) {
            log.info("InventoryService.{} invoked, status {}, cost {} ms", method.getName(), "SUCCESS", costMs);
        } else {
            log.error("InventoryService.{} invoked, status {}, cost {} ms", method.getName(), "THROW", costMs);
        }
    }
}
```

### 4.3 三类反射调用方法的关系

- `Proxy.newProxyInstance()`：负责在运行时生成并返回实现 `InventoryService` 接口的代理对象；
- `InvocationHandler.invoke()`：代理对象方法被调用时进入的统一入口，负责计时、异常处理与委托；
- `Method.invoke()`：在 `invoke()` 内部，将真实调用委托给目标对象 `target` 的对应方法。

三者共同构成"调用方 → 动态代理 → InvocationHandler → 目标对象"的调用关系。

### 4.4 耗时记录、异常处理与业务委托

- **耗时记录**：以 `System.nanoTime()` 计算调用耗时，并在 `finally` 中输出日志；成功时输出 `SUCCESS`，异常时输出 `THROW`，保证无论结果如何都能记录状态。
- **异常处理**：对 `InvocationTargetException` 解包，还原 `RuntimeException` 与 `Error`，其余情况包装为 `RuntimeException`，避免把反射包装异常泄露给调用方。
- **业务委托**：代理本身不实现任何业务逻辑，最终通过 `method.invoke(target, args)` 调用真实 `InventoryService`。

### 4.5 测试设计与断言

**单元测试**：

- `InventoryQueryProxyFactoryTest`（3 个用例）：验证 `create()` 返回的对象非空且是 `InventoryService` 实例、代理调用返回目标结果、构造器拒绝空目标。
- `InventoryServiceInvocationHandlerTest`（4 个用例）：验证代理正常返回列表、目标方法只被调用一次、原始业务异常原样传播、`InvocationHandler` 构造器拒绝空目标。

**集成测试**（`InventoryQueryProxyIntegrationTest`，1 个用例）：使用 `@SpringBootTest(classes = WmsApplication.class)` 启动完整上下文，注入 `InventoryQueryProxyFactory`，创建动态代理并调用真实 `InventoryService`，断言结果中存在物料编码 `DEMO-MAT-001`、批次 `DEMO-BATCH-001`、库位 `DEMO-A-01`、可用库存 `20` 的演示数据。

### 4.6 实现边界说明

当前动态代理基于 `InventoryService` 接口创建，只覆盖接口中声明的方法；`InventoryQueryProxyFactory` 生成的是**独立调用路径上的代理对象**，并未通过 `BeanPostProcessor`、AspectJ 或 Spring AOP 配置为全局代理，也没有被 `InventoryController` 注入使用。因此，不能将其描述为"已经配置为 Spring 全局代理"或"已经接管生产 Controller"。生产 REST 链路仍然直接调用 Spring 管理的 `InventoryService`。

【截图 5：JDK 动态代理工厂关键代码，待补充】

- 建议截取窗口：`InventoryQueryProxyFactory.java` 的 `create()` 方法。
- 证明事实：通过 `Proxy.newProxyInstance()` 基于 `InventoryService` 接口创建代理，并绑定 `InventoryServiceInvocationHandler`。

【截图 6：InvocationHandler 调用处理关键代码，待补充】

- 建议截取窗口：`InventoryServiceInvocationHandler.java` 的 `invoke()` 方法。
- 证明事实：代理统一记录方法耗时与执行状态，通过 `Method.invoke()` 委托目标对象，并对业务异常解包还原。

【截图 7：动态代理测试结果，待补充】

- 建议截取窗口：运行 `InventoryQueryProxyFactoryTest`、`InventoryServiceInvocationHandlerTest` 与 `InventoryQueryProxyIntegrationTest` 后的终端输出或 IDE 测试面板。
- 证明事实：代理单元测试与集成测试的实际通过/失败情况。当前工作区未保留 Surefire 报告，该截图需在重新运行后补充。

---

## 5 Java RMI 远程方法调用的实现与测试

### 5.1 RMI 基本原理

Java RMI（Remote Method Invocation）允许一个 JVM 中的对象调用另一个 JVM（或同一 JVM）中的远程对象方法。其核心概念包括：

- **远程接口**：继承 `java.rmi.Remote`，声明可供远程调用的方法，方法需声明 `throws RemoteException`；
- **远程对象**：远程接口的实现类，通过 `UnicastRemoteObject.exportObject()` 导出，使其可接收远程调用；
- **Registry**：名称注册表，负责把服务名与远程对象绑定，客户端通过 `LocateRegistry.getRegistry()` 获取 Registry 并 `lookup()` 查找服务；
- **Stub**：客户端获取的远程接口代理对象，负责把本地方法调用转换为网络传输，并把结果反序列化后返回；
- **序列化**：跨 JVM 传输的参数与返回值必须可序列化（实现 `java.io.Serializable`）。

### 5.2 相关类介绍

| 类 | 职责 |
|---|---|
| `InventoryRmiQuery` | 远程接口，继承 `Remote`，声明 `List<RmiInventoryDetailDTO> queryInventoryWithDetail() throws RemoteException` |
| `InventoryRmiQueryImpl` | 远程实现类（`@Service`），调用 `InventoryService` 并将 VO 转换为 DTO |
| `InventoryRmiServer` | 服务端注册组件（`@Component`），在启动时创建 Registry、导出远程对象并绑定服务名 |
| `InventoryRmiClient` | 客户端（`@Component`），通过 Registry 查找远程服务并通过 Stub 调用 |
| `RmiInventoryDetailDTO` | 传输 DTO，实现 `Serializable`，与 `InvInventoryDetailVO` 字段一一对应 |

### 5.3 服务端注册与客户端调用的完整流程

**服务端**（`InventoryRmiServer`，节选）：

```java
@PostConstruct
public void start() {
    try {
        registry = LocateRegistry.createRegistry(registryPort);
        UnicastRemoteObject.exportObject(inventoryRmiQuery, servicePort);
        registry.rebind(serviceName, inventoryRmiQuery);
        String host = java.net.InetAddress.getLocalHost().getHostName();
        log.info("RMI 服务注册成功: rmi://{}:{}/{}", host, registryPort, serviceName);
    } catch (RemoteException e) {
        throw new IllegalStateException("RMI 服务注册失败", e);
    } catch (UnknownHostException e) {
        throw new IllegalStateException("RMI 服务注册失败", e);
    }
}
```

`InventoryRmiServer` 通过 `@PostConstruct` 在应用启动时自动执行：创建 Registry（默认端口 `1099`）、在服务端口（默认 `1100`）导出 `InventoryRmiQueryImpl`，并以服务名 `InventoryRmiQuery` 绑定。`@PreDestroy` 时解绑并释放远程对象，避免资源泄漏。

**客户端**（`InventoryRmiClient`，节选）：

```java
public List<RmiInventoryDetailDTO> queryInventoryWithDetail() {
    try {
        Registry registry = LocateRegistry.getRegistry(host, registryPort);
        InventoryRmiQuery inventoryRmiQuery = (InventoryRmiQuery) registry.lookup(serviceName);
        return inventoryRmiQuery.queryInventoryWithDetail();
    } catch (NotBoundException e) {
        throw new IllegalStateException("RMI 服务未绑定: " + serviceName, e);
    } catch (RemoteException e) {
        throw new IllegalStateException("RMI 远程调用失败: " + serviceName, e);
    }
}
```

客户端不持有服务端实现、不直接访问 `InventoryService`，而是严格通过 Registry 查找 `InventoryRmiQuery` 远程接口（Stub）执行调用。

**业务实现**（`InventoryRmiQueryImpl`，节选）：

```java
public List<RmiInventoryDetailDTO> queryInventoryWithDetail() throws RemoteException {
    List<InvInventoryDetailVO> inventoryDetailList = inventoryService.queryInventoryWithDetail();
    List<RmiInventoryDetailDTO> result = new ArrayList<>();
    if (inventoryDetailList == null) {
        return result;
    }
    for (InvInventoryDetailVO vo : inventoryDetailList) {
        RmiInventoryDetailDTO dto = new RmiInventoryDetailDTO();
        dto.setInventoryId(vo.getInventoryId());
        dto.setWarehouseId(vo.getWarehouseId());
        dto.setLocationId(vo.getLocationId());
        dto.setItemId(vo.getItemId());
        dto.setBatchId(vo.getBatchId());
        dto.setItemCode(vo.getItemCode());
        // ... 其余字段映射一致
        result.add(dto);
    }
    return result;
}
```

### 5.4 DTO 序列化设计及其必要性

RMI 的远程方法参数与返回值需要跨 JVM 传输，因此必须可序列化。`RmiInventoryDetailDTO` 实现 `java.io.Serializable` 并声明 `serialVersionUID = 1L`，字段与 `InvInventoryDetailVO` 一一对应，包括 `Long`、`String`、`BigDecimal` 与 `LocalDateTime` 类型。引入独立 DTO 的原因在于：将视图对象 `InvInventoryDetailVO` 直接作为远程传输对象会把"查询视图"与"传输契约"耦合在一起，而独立 DTO 可以使远程传输结构保持稳定，避免后续视图对象变更直接破坏 RMI 契约。

### 5.5 测试设计与断言

**单元测试**（`InventoryRmiClientTest`，4 个用例）：使用 `MockedStatic` 静态 mock `LocateRegistry`，覆盖以下场景：

| 测试方法 | 场景 | 关键断言 |
|---|---|---|
| `queryInventoryWithDetail_returnsDtoListFromRemoteStub` | Stub 返回 DTO 列表 | 结果长度为 1，`batchNo`/`locationCode`/`availableQty` 匹配，且 `lookup` 与远程调用各执行一次 |
| `queryInventoryWithDetail_obtainsInventoryRmiQueryRemoteInterface` | 空列表 | 结果非空且为空，远程调用执行一次 |
| `queryInventoryWithDetail_remoteCallThrows_wrapsIntoIllegalStateException` | 远程调用抛 `RemoteException` | 包装为 `IllegalStateException` 且消息包含服务名 |
| `queryInventoryWithDetail_registryLookupFails_throwsIllegalStateException` | `lookup` 抛 `NotBoundException` | 包装为 `IllegalStateException` 且消息包含服务名 |

**集成测试**（`InventoryRmiIntegrationTest`，1 个用例）：使用 `@SpringBootTest` 并设置测试专用端口 `rmi.server.registry-port=1098`、`rmi.server.service-port=1107`，通过 `LocateRegistry.getRegistry("127.0.0.1", 1098)` 查找 `InventoryRmiQuery`，断言获取到的是远程接口（`isInstanceOf(InventoryRmiQuery.class)`）、不是 `InventoryRmiQueryImpl` 实例、也不是同一对象，随后通过 `InventoryRmiClient` 执行真实远程调用，断言返回 DTO 列表中的演示数据（物料 `DEMO-MAT-001`、批次 `DEMO-BATCH-001`、库位 `DEMO-A-01`、可用库存 `20`）及各字段非空。

### 5.6 测试范围的如实说明

当前 `InventoryRmiIntegrationTest` 是在**同一测试 JVM** 内完成的：Spring 测试容器既启动了 RMI 服务端（Registry + 导出对象），又在同一进程内通过客户端查找 Stub 并调用。客户端通过 Registry 获取的确实是 RMI 动态代理（Stub），而非直接使用服务端实现对象，因此验证了"Registry 查找 → Stub 远程调用 → 服务端实现 → InventoryService → 数据库"的调用链路；但**这并不等同于跨 JVM 或跨主机的部署验证**。本报告不将同 JVM 集成测试描述为已经完成跨主机部署验证。

【截图 8：RMI 远程接口及 DTO，待补充】

- 建议截取窗口：`InventoryRmiQuery.java` 接口与 `RmiInventoryDetailDTO.java` 的字段声明。
- 证明事实：远程接口继承 `Remote` 并声明 `throws RemoteException` 的方法，DTO 实现 `Serializable` 且字段与 VO 一一对应。

【截图 9：RMI 服务端注册成功日志，待补充】

- 建议截取窗口：启动应用或运行 `InventoryRmiIntegrationTest` 时控制台输出的 `RMI 服务注册成功: rmi://...` 日志。
- 证明事实：`InventoryRmiServer` 在 `@PostConstruct` 阶段完成 Registry 创建、对象导出与服务绑定。该日志需在重新运行后获取。

【截图 10：RMI 客户端调用结果，待补充】

- 建议截取窗口：`InventoryRmiClient.queryInventoryWithDetail()` 的返回结果，或集成测试中查询到的 `RmiInventoryDetailDTO` 列表。
- 证明事实：客户端通过 Registry 查找 Stub 并远程调用，返回与演示数据一致的库存明细。需在重新运行后获取。

【截图 11：RMI 测试结果，待补充】

- 建议截取窗口：运行 `InventoryRmiClientTest` 与 `InventoryRmiIntegrationTest` 后的终端输出或 IDE 测试面板。
- 证明事实：RMI 单元测试与同 JVM 集成测试的实际通过/失败情况。当前工作区未保留 Surefire 报告，需在重新运行后补充。

---

## 6 Spring Web Services（SOAP）的实现与测试

### 6.1 SOAP、WSDL、XSD 与 Spring Web Services 基本原理

- **SOAP**：基于 XML 的消息协议，由 `Envelope`（含可选的 `Header` 与必选的 `Body`）构成，用于在服务端与客户端之间交换结构化消息；
- **WSDL**：Web 服务描述语言，用于描述服务地址、操作、消息与绑定，供客户端了解如何调用服务；
- **XSD**：XML Schema，用于约束请求与响应消息的数据结构；
- **Spring Web Services**：Spring 提供的基于契约（Contract-First）的 Web 服务框架。服务端通过 `@Endpoint` 与 `@PayloadRoot` 将 SOAP 消息路由到处理逻辑；客户端通过 `WebServiceTemplate` 完成 `marshalSendAndReceive`（编组 → 发送 → 接收 → 解组）。

### 6.2 XSD 契约与 WSDL 定义

XSD 契约位于 `src/main/resources/wsdl/InventoryWsService.xsd`，目标命名空间为 `http://ws.remote.wms.upc.com/`。契约定义了一个无参请求元素 `queryInventoryWithDetailRequest` 和一个响应元素 `queryInventoryWithDetailResponse`，响应中含可重复（`maxOccurs="unbounded"`）的 `inventoryDetail` 元素，其复杂类型 `WsInventoryDetailDTO` 包含 `inventoryId`、`warehouseId`、`locationId`、`itemId`、`batchId`、`itemCode`、`itemName`、`batchNo`、`locationCode`、`onhandQty`、`availableQty`、`reservedQty`、`frozenQty`、`inventoryStatus`、`lastTxnAt` 等字段。

XSD 契约（节选）：

```xml
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           xmlns:tns="http://ws.remote.wms.upc.com/"
           elementFormDefault="qualified"
           targetNamespace="http://ws.remote.wms.upc.com/">

    <xs:element name="queryInventoryWithDetailRequest" type="tns:QueryInventoryWithDetailRequest" />

    <xs:element name="queryInventoryWithDetailResponse">
        <xs:complexType>
            <xs:sequence>
                <xs:element name="inventoryDetail" type="tns:WsInventoryDetailDTO"
                            minOccurs="0" maxOccurs="unbounded" />
            </xs:sequence>
        </xs:complexType>
    </xs:element>

    <xs:complexType name="QueryInventoryWithDetailRequest" />
    <!-- WsInventoryDetailDTO 字段略 -->
</xs:schema>
```

WSDL 通过 `WebServiceConfig` 中的 `DefaultWsdl11Definition` 基于该 XSD 自动生成：

```java
@Bean
public DefaultWsdl11Definition inventoryWs(XsdSchema inventoryWsSchema) {
    DefaultWsdl11Definition wsdl11Definition = new DefaultWsdl11Definition();
    wsdl11Definition.setPortTypeName("InventoryWsServicePortType");
    wsdl11Definition.setServiceName("InventoryWsService");
    wsdl11Definition.setTargetNamespace("http://ws.remote.wms.upc.com/");
    wsdl11Definition.setCreateSoap11Binding(true);
    wsdl11Definition.setCreateSoap12Binding(false);
    wsdl11Definition.setSchema(inventoryWsSchema);
    return wsdl11Definition;
}
```

结合 `application.yaml` 中 `spring.webservices.path: /inventory/ws` 的配置，SOAP 服务在 HTTP 路径 `/inventory/ws` 上暴露，其自动生成的 WSDL 位于 `/inventory/ws/inventoryWs.wsdl`。该项目采用 SOAP 1.1 绑定。

### 6.3 服务端 Endpoint 的实现

`InventoryWsEndpoint`（`com.upc.wms.remote.ws.endpoint`）使用 `@Endpoint` 标注，通过 `@PayloadRoot` 将 `queryInventoryWithDetailRequest` 请求路由到 `queryInventoryWithDetail()` 方法：

```java
@Endpoint
public class InventoryWsEndpoint {

    private final InventoryService inventoryService;

    public InventoryWsEndpoint(InventoryService inventoryService) {
        this.inventoryService = inventoryService;
    }

    @PayloadRoot(localPart = "queryInventoryWithDetailRequest", namespace = "http://ws.remote.wms.upc.com/")
    @ResponsePayload
    public QueryInventoryWithDetailResponse queryInventoryWithDetail(
            @RequestPayload QueryInventoryWithDetailRequest request) {
        List<InvInventoryDetailVO> inventoryDetailList = inventoryService.queryInventoryWithDetail();
        List<WsInventoryDetailDTO> result = new ArrayList<>();
        if (inventoryDetailList != null) {
            for (InvInventoryDetailVO vo : inventoryDetailList) {
                WsInventoryDetailDTO dto = new WsInventoryDetailDTO();
                dto.setInventoryId(vo.getInventoryId());
                dto.setWarehouseId(vo.getWarehouseId());
                // ... 字段映射一致
                result.add(dto);
            }
        }
        return new QueryInventoryWithDetailResponse(result);
    }
}
```

Endpoint 只调用 `InventoryService.queryInventoryWithDetail()` 进行只读查询，将 `InvInventoryDetailVO` 列表转换为 `WsInventoryDetailDTO` 列表后返回，不触碰任何库存写入方法。

### 6.4 客户端实现与 JAXB 编解码

客户端接口 `InventoryWsClient` 声明 `queryInventoryWithDetail()`，其实现 `InventoryWsClientImpl` 依赖 `WebServiceTemplate` 发起 SOAP 调用：

```java
@Service
public class InventoryWsClientImpl implements InventoryWsClient {

    private final WebServiceTemplate webServiceTemplate;

    public InventoryWsClientImpl(WebServiceTemplate webServiceTemplate) {
        this.webServiceTemplate = webServiceTemplate;
    }

    @Override
    public List<WsInventoryDetailDTO> queryInventoryWithDetail() {
        QueryInventoryWithDetailRequest request = new QueryInventoryWithDetailRequest();
        Object responseObject = webServiceTemplate.marshalSendAndReceive(
                webServiceTemplate.getDefaultUri(), request);
        QueryInventoryWithDetailResponse response = (QueryInventoryWithDetailResponse) responseObject;

        List<WsInventoryDetailDTO> result = new ArrayList<>();
        if (response != null && response.getInventoryDetail() != null) {
            result.addAll(response.getInventoryDetail());
        }
        return result;
    }
}
```

`WebServiceClientConfig` 中配置了 `Jaxb2Marshaller`（绑定 `QueryInventoryWithDetailRequest`、`QueryInventoryWithDetailResponse`、`WsInventoryDetailDTO` 三个 JAXB 类）、`SaajSoapMessageFactory`（SOAP 1.1）以及 `WebServiceTemplate` 的默认 URI（`http://localhost:8088/inventory/ws`）。JAXB DTO 使用 `@XmlRootElement` 与 `@XmlElement` 声明命名空间与元素映射，其中 `LocalDateTime` 通过 `LocalDateTimeAdapter` 转换为 `xs:dateTime`。

### 6.5 请求与响应 XML 结构

请求操作名称为 `queryInventoryWithDetailRequest`，命名空间为 `http://ws.remote.wms.upc.com/`。请求报文结构（示意，非运行结果）：

```xml
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
                  xmlns:ws="http://ws.remote.wms.upc.com/">
    <soapenv:Body>
        <ws:queryInventoryWithDetailRequest/>
    </soapenv:Body>
</soapenv:Envelope>
```

响应报文结构（示意，非运行结果）：

```xml
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
    <soapenv:Body>
        <queryInventoryWithDetailResponse xmlns="http://ws.remote.wms.upc.com/">
            <inventoryDetail>
                <inventoryId>...</inventoryId>
                <itemCode>...</itemCode>
                <batchNo>...</batchNo>
                <locationCode>...</locationCode>
                <availableQty>...</availableQty>
                <!-- 其余字段略 -->
            </inventoryDetail>
        </queryInventoryWithDetailResponse>
    </soapenv:Body>
</soapenv:Envelope>
```

### 6.6 服务端与客户端的调用链路

- **服务端链路**：HTTP SOAP 请求 → Spring WS `MessageDispatcherServlet` → `InventoryWsEndpoint.queryInventoryWithDetail()` → `InventoryService.queryInventoryWithDetail()` → `InventoryServiceImpl` → `InvInventoryMapper` → MySQL；
- **客户端链路**：`InventoryWsClientImpl.queryInventoryWithDetail()` → `WebServiceTemplate.marshalSendAndReceive()`（JAXB 编组 → HTTP 发送 → 接收 → 解组）→ 返回 `List<WsInventoryDetailDTO>`。

### 6.7 通过 HTTP 暴露 SOAP 服务与 JWT 认证的实际情况

SOAP 服务通过 Spring Boot Web 容器以 HTTP 暴露，服务路径为 `/inventory/ws`，WSDL 路径为 `/inventory/ws/inventoryWs.wsdl`。项目中的 `JwtAuthenticationFilter` 通过 `FilterRegistrationBean` 注册为 `/*`，仅放行 `/user/login` 等白名单路径，因此 WSDL 与 SOAP 请求默认需要 JWT 认证；匿名访问会返回 HTTP 200 且响应体为 JSON 错误包（`code=702`），而不是 WSDL 或 SOAP 响应。

SOAP 客户端的认证默认关闭（`wms.webservice.client.auth.enabled: false`）。当启用认证时：

- `LoginApiWsAuthTokenProvider` 通过 `WS_AUTH_USERNAME` / `WS_AUTH_PASSWORD` 环境变量调用 `/user/login` 获取 JWT，并按登录 origin 缓存 Token，在临近过期时主动刷新；
- `JwtAuthorizationClientInterceptor` 在请求发送前通过传输层连接写入 `Authorization: Bearer ...` 头，不修改 SOAP Envelope 与 MIME Header；
- `NoRedirectHttpUrlConnectionMessageSender` 禁止 SOAP 客户端跟随 HTTP 重定向，避免 Authorization 头被 3xx 响应转发到其他主机。

### 6.8 测试设计与断言

**单元测试**（共 35 个）：

| 测试类 | 用例数 | 覆盖内容 |
|---|---:|---|
| `InventoryWsEndpointTest` | 2 | Endpoint 将 VO 转换为响应 DTO；空列表返回空响应 |
| `InventoryWsClientImplTest` | 4 | 返回明细列表、空列表、SOAP Fault 传播、传输异常传播 |
| `WsInventoryDetailJAXBTest` | 3 | DTO 编组、DTO 解组、响应重复 `inventoryDetail` 编组 |
| `XsdInventoryWsConsistencyTest` | 1 | XSD 含目标命名空间、请求/响应根元素、`inventoryDetail`、`maxOccurs="unbounded"`、关键字段 |
| `LoginApiWsAuthTokenProviderTest` | 16 | 登录返回 Bearer、缓存复用、临近过期重登、exp 缺失兜底、按 origin 分桶、URI 安全校验、IPv6 规范化、失败上报、重定向不跟随、凭据缺失报错、异常不泄露凭据等 |
| `JwtAuthorizationClientInterceptorTest` | 9 | 发送 Authorization 头、不写入 Envelope/MIME、Provider 失败中断、仅写传输层头、非 Header 连接保持原样、SOAP Fault/网络异常不清缓存、SOAP 不跟随重定向、REST 工厂不跟随重定向 |

**集成测试**（`InventoryWsIntegrationTest`，9 个用例）：使用 `@SpringBootTest(webEnvironment = RANDOM_PORT)` 启动真实服务端，并启用 SOAP 认证配置。9 个用例可划分为：

- **真实认证链路**（3 个）：`wsdlAccessibleOverHttpVerifiedSoap11BindingAndOperation`、`realSoapQueryViaInventoryWsClientReturnsDemoData`、`soapQueryResultConsistentWithRestListWithDetail`；
- **装配与边界用例**（6 个）：`springContextLoadsAndSoapServerBeansRegistered`、`anonymousWsdlRequestIsRejectedAs702AndNotTreatedAsSuccess`、`anonymousSoapRequestIsRejectedAs702AndNotTreatedAsSuccess`、`emptySoapResponseReturnsEmptyList`、`soapFaultOverHttpThrowsSoapFaultClientException`、`serviceUnavailableThrowsTransportException`。

真实认证链路用例通过 `assumeRealChainAvailable()` 判断环境变量 `WS_AUTH_USERNAME`、`WS_AUTH_PASSWORD`、`DB_PASSWORD` 是否可用；缺失时相关用例会被 JUnit Assumption 标记为跳过（BLOCKED），不会伪造通过结果。成功登录会触发既有登录流程的审计记录与 `last_login_at` 更新，这属于登录接口的固有副作用，而非 A 模块新增的写入逻辑。

### 6.9 实现边界说明

SOAP 服务端 `InventoryWsEndpoint` 已随 Spring 上下文部署并通过 HTTP 暴露，具备对外提供 SOAP 查询的能力；但 SOAP 客户端 `InventoryWsClientImpl` 目前仅作为独立调用路径存在，未被注入或调用于 `InventoryController` 等生产 REST 主流程。因此，本报告不将 SOAP 客户端描述为"已接入生产 Controller"。

【截图 12：SOAP XSD 契约，待补充】

- 建议截取窗口：`src/main/resources/wsdl/InventoryWsService.xsd` 全文或关键片段。
- 证明事实：XSD 定义了目标命名空间、请求/响应根元素以及可重复的 `inventoryDetail` 字段契约。

【截图 13：SOAP WSDL 浏览器响应，待补充】

- 建议截取窗口：浏览器或工具访问 `http://<host>:<port>/inventory/ws/inventoryWs.wsdl`（携带认证头）的返回结果。
- 证明事实：WSDL 已通过 HTTP 暴露，包含 SOAP 1.1 绑定与 `queryInventoryWithDetail` 操作。需在服务端运行且完成认证后获取。

【截图 14：SOAP Endpoint 关键代码，待补充】

- 建议截取窗口：`InventoryWsEndpoint.java` 的 `@PayloadRoot` 方法与字段映射逻辑。
- 证明事实：Endpoint 以 `@PayloadRoot` 匹配请求命名空间与局部名称，调用 `InventoryService` 并返回 `QueryInventoryWithDetailResponse`。

【截图 15：SOAP 客户端实现，待补充】

- 建议截取窗口：`InventoryWsClientImpl.java` 的 `queryInventoryWithDetail()` 方法。
- 证明事实：客户端通过 `WebServiceTemplate.marshalSendAndReceive()` 发送 SOAP 请求并解组响应。

【截图 16：Postman SOAP 请求报文，待补充】

- 建议截取窗口：Postman 中向 `/inventory/ws` 发送 POST 请求的请求体与请求头（`Content-Type: text/xml`、`SOAPAction: ""`、`Authorization: Bearer ...`）。
- 证明事实：通过 HTTP 以 SOAP 1.1 报文调用 `queryInventoryWithDetailRequest` 操作。需在服务端运行并完成认证后获取。

【截图 17：Postman SOAP 响应结果，待补充】

- 建议截取窗口：Postman 返回的 `queryInventoryWithDetailResponse` 响应报文。
- 证明事实：服务端通过 SOAP 返回库存明细列表。需在服务端运行并完成认证后获取。

---

## 7 测试方案与测试结果分析

### 7.1 测试环境与工具

| 项目 | 说明 |
|---|---|
| 开发/验证语言与运行时 | Java 17 |
| 框架版本 | Spring Boot 3.5.16（`pom.xml` 中 `spring-boot-starter-parent`） |
| 构建工具 | Maven Wrapper（`.\mvnw.cmd`） |
| 测试框架 | JUnit 5（Jupiter）、Mockito（含 `mockStatic`）、AssertJ |
| 集成测试 | `@SpringBootTest`、`RANDOM_PORT`、Spring Test |
| HTTP 接口测试工具 | Postman（或等效 HTTP 客户端） |
| 测试内建 HTTP 服务器 | `com.sun.net.httpserver.HttpServer`（用于 WS 边界用例） |
| 数据库 | 项目数据源配置的 MySQL（集成测试需要；本报告不包含连接串） |
| 中间件依赖 | RabbitMQ/Redis 为应用其他模块依赖，A 模块集成测试不依赖其可用性；历史记录中出现 RabbitMQ 连接警告不影响 A 模块断言 |

### 7.2 测试数据

演示数据来自项目库存演示种子数据，四个技术模块的集成测试均断言以下关键值（来源于测试源码中的断言常量）：

| 字段 | 值 |
|---|---|
| 物料编码 | `DEMO-MAT-001` |
| 批次编号 | `DEMO-BATCH-001` |
| 库位编码 | `DEMO-A-01` |
| 可用库存 | `20` |

### 7.3 测试用例分布

以下为根据测试源码统计的 `@Test` 用例数量（不包含 `@BeforeEach`、`@AfterEach` 等生命周期方法）：

#### 7.3.1 Java 反射

| 测试类 | 层级 | 用例数 |
|---|---:|---:|
| `InventoryReflectionInvokerTest` | 单元 | 5 |
| `InventoryReflectionInvokerIntegrationTest` | 集成 | 1 |
| **小计** | | **6** |

#### 7.3.2 JDK 动态代理

| 测试类 | 层级 | 用例数 |
|---|---:|---:|
| `InventoryQueryProxyFactoryTest` | 单元 | 3 |
| `InventoryServiceInvocationHandlerTest` | 单元 | 4 |
| `InventoryQueryProxyIntegrationTest` | 集成 | 1 |
| **小计（唯一用例）** | | **8** |

#### 7.3.3 Java RMI

| 测试类 | 层级 | 用例数 |
|---|---:|---:|
| `InventoryRmiClientTest` | 单元 | 4 |
| `InventoryRmiIntegrationTest` | 集成 | 1 |
| **小计** | | **5** |

#### 7.3.4 Spring Web Services（SOAP）

| 测试类 | 层级 | 用例数 |
|---|---:|---:|
| `InventoryWsEndpointTest` | 单元 | 2 |
| `InventoryWsClientImplTest` | 单元 | 4 |
| `WsInventoryDetailJAXBTest` | 单元 | 3 |
| `XsdInventoryWsConsistencyTest` | 单元 | 1 |
| `LoginApiWsAuthTokenProviderTest` | 单元 | 16 |
| `JwtAuthorizationClientInterceptorTest` | 单元 | 9 |
| `InventoryWsIntegrationTest` | 集成 | 9 |
| **小计** | | **44** |

综上，测试源码中可核实的唯一 `@Test` 用例共 **63 个**，其中单元测试 **51 个**、集成测试 **12 个**。

### 7.4 已有测试记录与本报告口径

A 模块既有文档（`A/reflection.md`、`A/proxy.md`、`A/rmi.md`、`A/ws.md`）中记录的历史测试通过情况如下：

| 技术模块 | 历史文档记录 | 当前证据状态 |
|---|---|---|
| Java 反射 | 单元 5/5、集成 1/1 | 无当前 Surefire 报告 |
| JDK 动态代理 | 单元 7/7、集成 2/2（执行两次，累计 9 次） | 无当前 Surefire 报告 |
| Java RMI | 单元 4/4、同 JVM 集成 1/1 | 无当前 Surefire 报告 |
| Spring Web Services | 单元 35/35、集成 9/9（含 0 skipped） | 无当前 Surefire 报告 |

需要特别说明：以上通过结果均为**已有文档留存的历史记录**，并非本次撰写报告时重新运行得到的结果。当前工作区未保留 `target/surefire-reports`，因此：

1. 上述历史通过数量**不能作为本次运行结果**引用；
2. 四项技术的测试结果均标注为"**测试结果待实际运行确认**"；
3. 报告中所有运行相关截图（测试结果、日志、Postman 响应等）均以"待补充/待运行验证"标注，未虚构任何通过状态。

### 7.5 测试类型划分

| 类型 | 覆盖范围 | 是否需数据库/环境 |
|---|---|---|
| 单元测试 | 反射、代理、RMI 客户端、SOAP 端点/客户端/JAXB/XSD/认证 | 否（使用 Mockito 与内存对象） |
| 集成测试 | 反射、代理、RMI、SOAP 的真实 Spring 上下文与真实数据链路 | 需要 MySQL 可用；SOAP 真实认证链路额外需要 `WS_AUTH_USERNAME`/`WS_AUTH_PASSWORD` |
| HTTP 接口测试 | WSDL 访问、SOAP 请求/响应、匿名访问拒绝 | 需要服务端运行与认证 |

### 7.6 建议的测试执行命令

以下命令基于 Maven Wrapper（`.\mvnw.cmd`），仅用于说明如何按类执行测试，不代表本报告已执行：

```text
# 反射
.\mvnw.cmd -Dtest=InventoryReflectionInvokerTest test
.\mvnw.cmd -Dtest=InventoryReflectionInvokerIntegrationTest test

# 动态代理
.\mvnw.cmd -Dtest=InventoryQueryProxyFactoryTest test
.\mvnw.cmd -Dtest=InventoryServiceInvocationHandlerTest test
.\mvnw.cmd -Dtest=InventoryQueryProxyIntegrationTest test

# RMI
.\mvnw.cmd -Dtest=InventoryRmiClientTest test
.\mvnw.cmd -Dtest=InventoryRmiIntegrationTest test

# Spring Web Services（单元）
.\mvnw.cmd -Dtest=InventoryWsEndpointTest,InventoryWsClientImplTest,WsInventoryDetailJAXBTest,XsdInventoryWsConsistencyTest,LoginApiWsAuthTokenProviderTest,JwtAuthorizationClientInterceptorTest test

# Spring Web Services（集成，需数据库与环境变量）
.\mvnw.cmd -Dtest=InventoryWsIntegrationTest test
```

> 说明：`InventoryWsIntegrationTest` 的 3 个真实认证链路用例在缺少 `WS_AUTH_USERNAME`、`WS_AUTH_PASSWORD` 或 `DB_PASSWORD` 时会被跳过（标记为 BLOCKED），不能将该跳过状态计为通过。反射与动态代理的集成测试使用完整 Spring 上下文（默认 RMI 端口），若本地已运行后端服务，可能产生 RMI 端口冲突，执行前需确认端口可用。

### 7.7 测试结果分析

- **功能正确性**：四项技术的核心测试均围绕"能否正确复用 `InventoryService.queryInventoryWithDetail()` 并返回一致的库存明细"展开。单元测试用 mock 隔离数据库验证调用委托、次数与异常传播；集成测试用真实数据验证查询结果与演示数据一致。
- **边界与异常处理**：反射与代理测试覆盖了业务异常原样传播；RMI 测试覆盖了远程异常与服务未绑定的包装；SOAP 测试覆盖了空响应、SOAP Fault、服务不可用与匿名访问拒绝等边界。
- **认证与安全**：SOAP 认证测试覆盖了 Token 缓存、刷新、重定向不跟随、凭据不泄露与匿名拒绝等安全相关场景。
- **性能指标**：本报告不提供任何性能提升比例、响应时间或并发量等指标。既有的单次代理调用日志（如历史文档中记录的 `cost 68 ms`）仅为样本量 1 的单次样例，不作为性能结论。

【截图 18：四项技术测试汇总结果，待补充】

- 建议截取窗口：重新运行上述测试后的 Maven 汇总输出或 IDE 测试聚合面板。
- 证明事实：四项技术单元测试与集成测试的真实通过/失败/跳过数量。当前工作区未保留 Surefire 报告，需在重新运行后补充，实际结果以运行输出为准。

---

## 8 重构效果与局限性分析

### 8.1 反射机制

- **效果**：`InventoryReflectionInvoker` 将方法定位与调用统一封装，使"调用哪个方法"可以在运行时决定，增强了调用的灵活性；同时通过类型校验与异常解包，把反射调用的原始异常转换为明确的业务/运行时异常。
- **局限性**：反射调用缺少编译期检查，方法名写错或返回值类型变化只能在运行时暴露；实现中需要额外处理 `ReflectiveOperationException`、`InvocationTargetException`、空值与类型校验，增加了代码复杂度。

### 8.2 JDK 动态代理

- **效果**：`InventoryServiceInvocationHandler` 为 `InventoryService` 接口方法提供了统一的调用入口，集中实现了耗时记录、执行状态日志与异常解包，为横切逻辑提供了集中管理点。
- **局限性**：JDK 动态代理只能覆盖接口方法，且当前代理对象仅在独立调用路径上由 `InventoryQueryProxyFactory.create()` 手动创建，并未通过 Spring AOP 或 `BeanPostProcessor` 配置为全局代理，也没有被 `InventoryController` 注入使用。因此，它并不等同于生产环境的全局 AOP。

### 8.3 Java RMI

- **效果**：`InventoryRmiServer` 在应用启动时自动创建 Registry 并导出远程对象，`InventoryRmiClient` 通过 Registry 查找 Stub 并远程调用，验证了基于 Java 远程接口与序列化的调用能力，并通过独立 DTO 隔离传输契约。
- **局限性**：当前集成测试中 Registry 与 Stub 处于同一测试 JVM，仅验证了"Registry 查找 → Stub 调用 → 服务端实现 → 数据库"的链路，**不等于跨主机生产部署验证**；RMI 依赖 Java 序列化与固定端口，实际部署还需考虑防火墙、超时、异常恢复与安全策略。

### 8.4 Spring Web Services（SOAP）

- **效果**：通过 XSD 契约与 WSDL 提供了标准化、可描述的服务集成方式，服务端 `InventoryWsEndpoint` 已通过 HTTP 暴露并复用原有库存查询业务；客户端通过 `WebServiceTemplate` 完成编组/发送/解组，认证链路由 Token Provider、拦截器与禁止重定向 Sender 组成。
- **局限性**：SOAP 客户端尚未接入生产 Controller，主流程仍走 REST；SOAP/XML 消息相对 REST/JSON 更复杂，JAXB 与契约维护有额外成本；认证默认关闭，启用后还需环境变量与数据库支撑。

### 8.5 业务逻辑复用与总体评价

四项技术均通过 `InventoryService` 复用原有库存查询业务，避免了在四条调用链路上重复实现业务逻辑，降低了维护成本。总体而言，本次 A 模块实现了四项技术在库存查询场景下的技术验证，覆盖了从方法级灵活调用到标准化服务集成的不同层次，但各技术在"接入生产主流程、跨进程/跨主机部署、安全与可观测性"等方面仍有待进一步工作。

---

## 9 总结与后续改进

### 9.1 工作总结

本次 A 模块围绕库存明细查询业务 `queryInventoryWithDetail()`，实现了并测试了四种调用与集成技术：

1. Java 反射机制：通过 `InventoryReflectionInvoker` 以 `getMethod()` + `Method.invoke()` 复用库存查询业务；
2. JDK 动态代理：通过 `InventoryQueryProxyFactory` 与 `InventoryServiceInvocationHandler` 统一记录耗时与异常处理；
3. Java RMI：通过 `InventoryRmiQuery` 远程接口、`InventoryRmiServer`/`InventoryRmiClient` 与 `RmiInventoryDetailDTO` 实现远程调用能力；
4. Spring Web Services（SOAP）：通过 XSD 契约、WSDL、`InventoryWsEndpoint` 与 `InventoryWsClientImpl` 实现 SOAP 服务端与客户端调用链路。

在测试方面，本模块依据测试源码共编写 63 个唯一 `@Test` 用例（单元测试 51 个、集成测试 12 个），覆盖正常查询、空结果、异常传播、调用次数、序列化、Registry 查找、SOAP 编解码、JWT 认证与匿名拒绝等场景。既有文档记录了历史通过情况，但当前工作区未保留 Surefire 报告，相关通过结果需在重新运行后确认。

### 9.2 技术收获

- 掌握了反射调用中 `getMethod()`/`invoke()` 的定位与异常处理方式；
- 理解了 JDK 动态代理中 `Proxy.newProxyInstance()`、`InvocationHandler.invoke()` 与 `Method.invoke()` 的分工；
- 梳理了 RMI 中远程接口、Registry、Stub、导出对象与序列化的完整调用链路；
- 实践了 Spring Web Services 的契约先行开发方式，以及 SOAP 客户端的 JAXB 编解码与 JWT 认证装配。

### 9.3 后续改进方向

1. **代理接入 Spring 容器**：将 `InventoryQueryProxyFactory` 与 Spring AOP/`BeanPostProcessor` 结合，形成可配置的全局代理能力，并明确代理边界；
2. **RMI 独立进程部署验证**：在独立 JVM 或不同主机上启动 RMI 服务端与客户端，补充超时、连接恢复、安全策略与序列化兼容性验证；
3. **SOAP 客户端联调**：将 `InventoryWsClient` 接入生产 Controller 或与外部系统联调，完善契约版本管理、SOAP Fault 映射与异常重试；
4. **异常处理与安全机制完善**：统一四类调用链路的异常码与日志规范，补充凭据轮换、Token 失效处理与接口级安全校验；
5. **可观测性与自动化测试**：为四类调用链路补充耗时、成功率等指标采集，并完善 CI 中的无数据库单元测试与可选集成测试。

---

## 参考资料

以下参考资料均为可核实的官方技术文档，未编造作者、链接或出版信息；无法核实的资料暂不列入。

1. Oracle Java SE 17 API Documentation, `java.lang.reflect.Method`：<https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/lang/reflect/Method.html>
2. Oracle Java SE 17 API Documentation, `java.lang.reflect.Proxy`：<https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/lang/reflect/Proxy.html>
3. Oracle Java SE 17 API Documentation, `java.lang.reflect.InvocationHandler`：<https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/lang/reflect/InvocationHandler.html>
4. Oracle Java SE 17 API Documentation, `java.rmi` 包：<https://docs.oracle.com/en/java/javase/17/docs/api/java.rmi/java/rmi/package-summary.html>
5. Spring Framework Documentation, Proxying Mechanisms：<https://docs.spring.io/spring-framework/reference/core/aop/proxying.html>
6. Spring Web Services Reference Documentation：<https://docs.spring.io/spring-ws/docs/current/reference/html/>
7. W3C Simple Object Access Protocol (SOAP) 1.1：<https://www.w3.org/TR/2000/NOTE-SOAP-20000508/>
8. W3C Web Services Description Language (WSDL) 1.1：<https://www.w3.org/TR/wsdl>
9. W3C XML Schema Part 1: Structures：<https://www.w3.org/TR/xmlschema-1/>
10. Jakarta XML Binding 4.0 规范：<https://jakarta.ee/specifications/xml-binding/4.0/>

---

> 备注：本报告基于当前源码、配置文件、测试代码与既有文档记录撰写，未修改任何 Java 源码、配置文件或测试代码，未执行 Git 操作。报告中的截图均为占位符，待重新运行测试与联调后补充；所有运行相关结论以重新运行的输出为准。
