# 成员 B 技术详解：入库完成异步通知 + 容器化重构

> 本文档是成员 B 任务「异步通信与容器化重构」的完整技术说明，逐文件讲解代码与设计思路。
> 配套文档：[README.md](README.md)（总览）、[BEFORE-AFTER.md](BEFORE-AFTER.md)（前后对比）、[REPORT.md](REPORT.md)（任务报告）。

---

## 导读：核心概念大白话讲解（零基础友好）

> 如果你对「异步、消息队列、事务、幂等」这些词还不熟，先读这一节，再看后面的代码。

### 0.1 这个任务到底在解决什么问题

仓库有个业务动作叫「**确认入库**」——质检合格的货，最后一步把它记到库存里（库存 +5 之类）。

**改动前**：点「确认上架」→ 改库存 → 结束，没有任何通知。
**改动后**：入库完成后，自动发一个「通知」给下游系统（如 ERP、MES），告诉它们"这批货入库了"。

任务就是把这个「通知」做得**不卡顿、可靠、不重复**。

### 0.2 同步 vs 异步（对应技术点「多线程」）

- **同步** = 打电话：拨号 → 对方必须接 → 说完 → 挂断，整个过程你只能等。
- **异步** = 发微信：发完就放下手机干别的，对方看到再回。

如果「发通知」是同步的：用户点确认后要等通知发完才返回"成功"，可能多等几秒，甚至通知系统挂了整个入库都失败。

改成异步后：点确认 → 改库存 → **立刻返回成功**，通知交给后台线程慢慢发。

代码里的体现就是 `@Async` + 线程池 `ThreadPoolTaskExecutor`——线程池可以理解成"专门雇了几个工人负责发通知"。

### 0.3 消息队列 MQ（对应技术点「RabbitMQ」）

**消息队列 = 快递驿站**：

```
生产者（发消息） ──> 队列 ──> 消费者（收消息）
```

- **生产者**（`InboundNotificationPublisher`）：把"入库完成通知"这条消息丢进队列，丢完就不管。
- **消费者**（`InboundNotificationConsumer`）：从队列取出消息处理。

好处：两边解耦。生产者不需要知道消费者是谁、在不在线、处理多快。消息先放驿站，消费者有空再取，**不会丢**。

代码里的三个词：
- **交换机 exchange**：邮局分拣处，决定消息往哪送
- **队列 queue**：实际存消息的柜子
- **路由键 routing key**：门牌号，让交换机和队列对上号

你定义的是：`wms.inbound.exchange`（交换机）→ 路由键 `inbound.completed` → 投到 `wms.inbound.completed.queue`（队列）。

### 0.4 事务 + 为什么"提交后才发"（对应技术点「异步消息处理」）

**事务** = 数据库里的一组操作，**要么全成功、要么全失败（回滚）**。就像银行转账：扣 A 的钱 + 加 B 的钱必须同时成功，不能只成功一半。

「确认入库」是一个事务（写明细、加库存、改状态）。

通知该什么时候发？
- 如果事务**还没结束**就发通知：万一后面回滚了（入库失败），通知却已发出 → 下游以为入库成功，**账实不符**。
- 所以必须**等事务成功提交后**才发通知。

代码里的写法 `@TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)` 翻译成人话就是：**"等事务提交成功之后，再触发这个方法"**。

### 0.5 幂等 + Redis SETNX（对应技术点「幂等消费」）

**幂等** = 同一个操作重复做 N 次，结果和做 1 次一样。

为什么会重复？消息队列里，消费者处理到一半网络断了 → 队列以为没成功 → **又送一次** → 同一条消息被处理两次。

解决办法：给每条消息一个唯一编号 `messageId`（UUID），处理前先记下来：

```
来了条消息（messageId=ABC）
  → 查一下"ABC 处理过吗？"
  → 没处理过 → 处理，并记下"ABC 已处理"
  → 处理过了 → 直接跳过
```

"记下 ABC 已处理"必须**原子**（一瞬间、不可分割），否则两个消费者同时处理会都以为自己是第一次。

Redis 的 `SETNX`（SET if Not eXists，"如果不存在才写入"）正好干这个：

```java
Boolean first = stringRedisTemplate.opsForValue().setIfAbsent("mq:inbound:consumed:ABC", "1", 7天);
// 第一次：键不存在 → 写入成功 → true → 可以处理
// 第二次：键已存在 → 写入失败 → false → 跳过（重复）
```

就像抢椅子：只有第一个抢到的人坐下，其他人看到没椅子就走。

### 0.6 Docker 容器化（对应技术点「容器化」）

**Docker 容器** = 把应用打包成"标准集装箱"，里面装好运行环境，到任何装了 Docker 的机器都能原样跑，不会"我电脑能跑、你电脑跑不了"。

- `Dockerfile`：描述"怎么打包集装箱"的说明书
- `docker-compose.yml`：一次启动多个集装箱（MySQL、Redis、RabbitMQ）的编排文件

### 0.7 整条链路串起来（一句话一环节）

1. 用户点「确认上架」→ 调 `confirmInbound()`
2. 在一个**事务**里改库存、改状态
3. 事务里顺手 `publishEvent` 发一个"事件"（还没发消息）
4. 事务**提交成功** → `@TransactionalEventListener` 触发
5. 监听器在**后台线程池**（`@Async`）执行，不阻塞用户
6. 生产者把消息**丢进 RabbitMQ 队列**
7. 消费者**从队列取出**消息
8. 用 Redis `SETNX` 判断**是不是重复消息**
9. 不是重复 → 处理（用日志模拟"推送给 ERP/MES"）

**最终效果**：用户点确认秒回"成功"；后台可靠地把通知发出去，重复的不会发两次。

### 0.8 幂等修复改了什么（再讲一遍）

原顺序有 bug：先记"ABC 已处理"，再处理业务。若处理业务时出错，消息重投，但"ABC 已处理"已记下 → 被误判重复 → **消息丢失**。

改为：处理业务若出错，**删掉"ABC 已处理"记录再报错**，这样重投时可以重新处理，**不丢消息**。

---

## 一、任务概述

| 项 | 内容 |
| --- | --- |
| 主题 | 入库确认（DEMO-IN-001）完成后，通过 RabbitMQ 异步发送通知，并完成 Docker 容器化部署 |
| 技术点 | Java 多线程、RabbitMQ 消息队列、异步消息处理、幂等消费、微服务容器化 |
| 触发入口 | `POST /inbound/confirm` |
| 交付产物 | 7 个 Java 源文件 + 5 个测试类 + Dockerfile + compose 配置 |

### 技术点核对表

| # | 技术点 | 落点 |
| --- | --- | --- |
| 1 | Java 多线程机制 | `config/AsyncConfig.java`（`@EnableAsync` + `ThreadPoolTaskExecutor`）、`mq/InboundCompletedEventListener`（`@Async`） |
| 2 | RabbitMQ 消息队列 | `spring-boot-starter-amqp`、`config/RabbitMqConfig.java`（交换机/队列/绑定 + JSON 序列化） |
| 3 | 异步消息处理 | `@TransactionalEventListener(AFTER_COMMIT)` + `@RabbitListener` |
| 4 | 幂等消费 | `mq/InboundNotificationConsumer` 用 Redis `SETNX`（`setIfAbsent` + TTL）去重 |
| 5 | 微服务容器化 | 根目录单阶段 `Dockerfile` + `infra/docker-compose.yml` |

---

## 二、消息链路全景

```
前端「确认上架」→ POST /inbound/confirm
        │
        ▼
InboundServiceImpl.confirmInbound()           @Transactional（事务内）
        │  1. 写入库明细行
        │  2. increaseInventory 增加库存
        │  3. 状态置 COMPLETED
        │  4. publishEvent(InboundCompletedEvent)  ← 只发布事件，不发消息
        │  （事务提交）
        ▼
InboundCompletedEventListener                 @Async + @TransactionalEventListener(AFTER_COMMIT)
        │  事务提交成功后才触发；在独立线程池执行
        ▼
InboundNotificationPublisher.publish()        RabbitTemplate.convertAndSend(JSON)
        ▼
RabbitMQ: wms.inbound.exchange ──(inbound.completed)──> wms.inbound.completed.queue
        ▼
InboundNotificationConsumer.handle()          @RabbitListener
        │  Redis SETNX(messageId) 首次=true → 处理；重复=false → 跳过
        │  业务失败 → 删除幂等键 + 重抛（重投后可重试）
        ▼
   通知下游（演示以日志模拟 ERP/MES 推送）
```

**核心设计理念**：把「入库」和「通知」解耦。入库事务只负责数据落库，通知交给事件 + MQ 异步完成，二者通过「事务提交」这个时间点保证一致性。

---

## 三、逐文件代码详解

### 3.1 `pom.xml` — 引入依赖 + 固定 jar 名

```xml
<!-- RabbitMQ 消息队列（Spring AMQP） -->
<dependency>
    <groupId>org.springframework.boot</groupId>
    <artifactId>spring-boot-starter-amqp</artifactId>
</dependency>

<build>
    <finalName>app</finalName>   <!-- 产物固定为 app.jar，Dockerfile 才能确定性复制 -->
</build>
```

**为什么加 `<finalName>app</finalName>`**：Spring Boot 默认产物是 `wms-0.0.1-SNAPSHOT.jar`，且还会生成 `xxx.jar.original`。固定成 `app.jar` 后，Dockerfile 里的 `COPY target/*.jar` 才不会因通配符同时命中两个 jar 而失败。

### 3.2 `application.yaml` — 配置

```yaml
wms:
  async:
    core-pool-size: 4      # 通知线程池核心线程
    max-pool-size: 8
    queue-capacity: 200

spring:
  rabbitmq:
    host: ${RABBITMQ_HOST:localhost}
    port: ${RABBITMQ_PORT:5672}
    username: ${RABBITMQ_USER:welllog}
    password: ${RABBITMQ_PASSWORD:}          # 密码只走环境变量，不进仓库
    listener:
      simple:
        acknowledge-mode: auto               # 自动确认；异常触发重投
        concurrency: 2                       # 消费并发（对应运行时 Consumers=2）
        max-concurrency: 4
```

**要点**：`acknowledge-mode: auto` 是幂等修复的关键前提——监听方法抛异常时消息会被 `requeue` 重投，所以消费端必须用幂等去重来防止重复处理。

### 3.3 `config/AsyncConfig.java` — Java 多线程（技术点 1）

```java
@Configuration
@EnableAsync
public class AsyncConfig {

    @Bean(name = "inboundNotifyExecutor")
    public ThreadPoolTaskExecutor inboundNotifyExecutor(
            @Value("${wms.async.core-pool-size:4}") int corePoolSize,
            @Value("${wms.async.max-pool-size:8}") int maxPoolSize,
            @Value("${wms.async.queue-capacity:200}") int queueCapacity) {
        ThreadPoolTaskExecutor executor = new ThreadPoolTaskExecutor();
        executor.setCorePoolSize(corePoolSize);
        executor.setMaxPoolSize(maxPoolSize);
        executor.setQueueCapacity(queueCapacity);
        executor.setThreadNamePrefix("inbound-notify-");
        // 应用优雅停机时等待任务完成，避免消息丢失
        executor.setWaitForTasksToCompleteOnShutdown(true);
        executor.setAwaitTerminationSeconds(30);
        executor.initialize();
        return executor;
    }
}
```

**作用**：
- `@EnableAsync` 开启 Spring 异步执行能力；
- `@Bean(name = "inboundNotifyExecutor")` 定义专用线程池，供 `@Async` 指定使用；
- 线程名前缀 `inbound-notify-` 就是运行时日志里 `[nbound-notify-1]` 的来源（日志里 `inbound` 被截断显示成 `nbound`）。

### 3.4 `config/RabbitMqConfig.java` — 队列声明（技术点 2）

```java
@Configuration
public class RabbitMqConfig {
    public static final String EXCHANGE    = "wms.inbound.exchange";
    public static final String QUEUE       = "wms.inbound.completed.queue";
    public static final String ROUTING_KEY = "inbound.completed";

    @Bean
    public TopicExchange inboundExchange() {
        return new TopicExchange(EXCHANGE, true, false);   // durable=true
    }

    @Bean
    public Queue inboundCompletedQueue() {
        return QueueBuilder.durable(QUEUE).build();        // 持久化队列
    }

    @Bean
    public Binding inboundCompletedBinding() {
        return BindingBuilder.bind(inboundCompletedQueue())
                             .to(inboundExchange())
                             .with(ROUTING_KEY);
    }

    @Bean
    public Jackson2JsonMessageConverter jackson2JsonMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }
}
```

**作用**：Spring 的 `RabbitAdmin` 在启动时会自动在 broker 上声明「一个持久化 topic 交换机 + 一个持久化队列 + 绑定关系」，消息体统一用 JSON 序列化。RabbitMQ 管理台看到的 `wms.inbound.exchange` / `wms.inbound.completed.queue` 即由此声明。

### 3.5 `mq/InboundCompletedMessage.java` — 消息体 DTO

```java
@Data
@Builder
@NoArgsConstructor
@AllArgsConstructor
public class InboundCompletedMessage implements Serializable {

    private String messageId;    // UUID，幂等键
    private Long inboundId;      // 入库单 ID
    private String inboundNo;    // 入库单号，如 DEMO-IN-001
    private Long warehouseId;    // 仓库 ID
    private Long receiptId;      // 关联收货单 ID
    private Long operatedBy;     // 入库执行人
    private String inboundAt;    // 入库完成时间（ISO-8601 字符串）
    private long occurredAt;     // 消息产生时间（epoch 毫秒）
}
```

**要点**：消息体只用 `String/Long` 简单类型，不用 `LocalDateTime`，避免 Java 时间类型带来的 JSON 序列化兼容性问题，方便跨服务（ERP/MES）集成。

### 3.6 `mq/InboundCompletedEvent.java` — 领域事件

```java
@Getter
public class InboundCompletedEvent extends ApplicationEvent {
    private final InInboundOrder order;

    public InboundCompletedEvent(Object source, InInboundOrder order) {
        super(source);
        this.order = order;
    }
}
```

只是携带「已完成入库单」的 Spring 事件载体，在事务内发布、事务提交后由监听器消费。

### 3.7 `service/impl/InboundServiceImpl.java` — 发布事件

`confirmInbound()` 事务方法末尾新增一行：

```java
@Transactional
public InInboundOrder confirmInbound(InboundConfirmRequest request) {
    // ... 校验、写明细行、increaseInventory、状态置 COMPLETED、收货单置 STORED ...

    // 发布入库完成事件：由 @TransactionalEventListener(AFTER_COMMIT) 在事务提交后异步投递 RabbitMQ
    applicationEventPublisher.publishEvent(new InboundCompletedEvent(this, order));
    return order;
}
```

**关键**：`publishEvent` 在**事务内**执行，但真正投递 MQ 的动作被推迟到**事务提交后**。如果放在事务外，事务回滚时可能已发出通知，造成「账没改、通知已发」的脏数据。

### 3.8 `mq/InboundCompletedEventListener.java` — 异步 + 事务提交后（技术点 3）

```java
@Component
@RequiredArgsConstructor
public class InboundCompletedEventListener {

    private final InboundNotificationPublisher publisher;

    @Async("inboundNotifyExecutor")                        // 指定线程池
    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void onInboundConfirmed(InboundCompletedEvent event) {
        publisher.publish(event.getOrder());
    }
}
```

这是整个任务**最核心的一行注解组合**：

- `@TransactionalEventListener(AFTER_COMMIT)`：只有事务**成功提交**后才触发；回滚则不触发。
- `@Async("inboundNotifyExecutor")`：在独立线程池执行，HTTP 请求线程不被 MQ 投递阻塞。

### 3.9 `mq/InboundNotificationPublisher.java` — 生产者

```java
@Component
@RequiredArgsConstructor
public class InboundNotificationPublisher {

    private final RabbitTemplate rabbitTemplate;

    public void publish(InInboundOrder order) {
        InboundCompletedMessage message = buildMessage(order);  // 生成 UUID messageId
        rabbitTemplate.convertAndSend(
                RabbitMqConfig.EXCHANGE,
                RabbitMqConfig.ROUTING_KEY,
                message,
                m -> {
                    // 同时把 messageId 写入 AMQP 消息头，便于运维侧追踪
                    m.getMessageProperties().setMessageId(message.getMessageId());
                    return m;
                });
    }

    private InboundCompletedMessage buildMessage(InInboundOrder order) {
        return InboundCompletedMessage.builder()
                .messageId(UUID.randomUUID().toString().replace("-", ""))
                .inboundId(order.getInboundId())
                .inboundNo(order.getInboundNo())
                .warehouseId(order.getWarehouseId())
                .receiptId(order.getReceiptId())
                .operatedBy(order.getInboundBy())
                .inboundAt(order.getInboundAt() == null ? null : order.getInboundAt().toString())
                .occurredAt(System.currentTimeMillis())
                .build();
    }
}
```

`messageId` 用 `UUID.randomUUID()` 生成（去掉 `-`），既作为消息内容、也写入 AMQP `messageId` 头，方便追踪与幂等。

### 3.10 `mq/InboundNotificationConsumer.java` — 幂等消费者（技术点 4）

```java
@Slf4j
@Component
@RequiredArgsConstructor
public class InboundNotificationConsumer {

    private static final String DEDUP_KEY_PREFIX = "mq:inbound:consumed:";
    private static final Duration DEDUP_TTL = Duration.ofDays(7);   // 覆盖重投窗口

    private final StringRedisTemplate stringRedisTemplate;

    @RabbitListener(queues = RabbitMqConfig.QUEUE)
    public void handle(InboundCompletedMessage message) {
        if (message == null || message.getMessageId() == null) {   // 防御：空消息丢弃
            log.warn("收到空消息或缺少 messageId，直接丢弃");
            return;
        }
        String dedupKey = DEDUP_KEY_PREFIX + message.getMessageId();
        // 原子去重：SET key value NX EX ttl，返回 true = 首次处理
        Boolean first = stringRedisTemplate.opsForValue()
                .setIfAbsent(dedupKey, "1", DEDUP_TTL);
        if (!Boolean.TRUE.equals(first)) {                          // 重复投递
            log.warn("重复消息，跳过处理：messageId={}, inboundNo={}",
                    message.getMessageId(), message.getInboundNo());
            return;
        }
        try {
            process(message);                                       // 业务处理
        } catch (RuntimeException ex) {
            // 业务处理失败时删除去重标记，允许消息重投后重试，避免误判为重复导致消息丢失
            stringRedisTemplate.delete(dedupKey);
            throw ex;                                               // 重抛，触发重投重试
        }
    }

    protected void process(InboundCompletedMessage message) {
        log.info("处理入库完成通知：messageId={}, inboundNo={}, inboundId={}, warehouseId={}",
                message.getMessageId(), message.getInboundNo(),
                message.getInboundId(), message.getWarehouseId());
    }
}
```

**`setIfAbsent` 对应 Redis 的 `SETNX`**：原子操作，只有一个消费者能抢到去重标记，天然防并发重复。

---

## 四、关键设计决策

| 决策 | 说明 |
| --- | --- |
| 事务提交后投递（`AFTER_COMMIT`） | 通知一定在「库存/状态已持久化」之后才发出，避免回滚后误发通知 |
| `@Async` + 独立线程池 | MQ 投递与业务请求解耦，HTTP 不等待 broker 确认 |
| JSON 消息 + messageId | 简单类型避免序列化兼容问题；UUID 作为幂等键 |
| Redis SETNX + 7 天 TTL | 幂等去重，覆盖 RabbitMQ 重投窗口 |
| 失败删除幂等键 + 重抛 | 配合 auto-ack 重投，保证业务失败可重试、不丢消息 |

---

## 五、幂等修复（评审反馈后新增）

### 问题

原实现「先 `SETNX` 抢去重标记 → 再 `process`」，若 `process` 抛异常，消息重投时去重键已存在，会被误判为「重复」而丢弃 → **消息丢失**。

### 修复

把业务抽成 `process()`，异常时**删除去重键 + 重抛**，配合 `acknowledge-mode: auto` 的重投机制，让消息能重试而不是丢失。

### 对应测试

```java
@Test
void businessFailure_deletesDedupKey_andRethrows_soRedeliveryCanRetry() {
    when(redis.opsForValue()).thenReturn(values);
    when(values.setIfAbsent(anyString(), eq("1"), any(Duration.class))).thenReturn(true);

    InboundNotificationConsumer consumer = spy(new InboundNotificationConsumer(redis));
    doThrow(new RuntimeException("boom")).when(consumer).process(any());   // mock 业务抛异常

    assertThrows(RuntimeException.class, () -> consumer.handle(message("msg-1"))); // 校验异常上抛
    verify(redis).delete("mq:inbound:consumed:msg-1");                    // 校验幂等键被删
}
```

---

## 六、Docker 容器化（技术点 5）

### `Dockerfile`（单阶段）

```dockerfile
FROM eclipse-temurin:17-jre
WORKDIR /app
COPY target/*.jar app.jar
EXPOSE 8088
ENV TZ=Asia/Shanghai
ENTRYPOINT ["java","-jar","app.jar"]
```

### `infra/docker-compose.yml`（中间件）

定义 MySQL 8.0 / Redis 7 / RabbitMQ 4-management 三个中间件，带 healthcheck、数据卷、端口映射，应用容器通过 `host.docker.internal` 连宿主机中间件。

### 设计取舍

选单阶段而非多阶段：团队约定「本机 `mvn package` 打包 → Dockerfile 只 COPY fat-jar」，中间件用 compose 统一管理，密钥通过环境变量注入、不打进镜像。

---

## 七、测试覆盖（5 个类，9 个用例）

| 测试类 | 验证点 |
| --- | --- |
| `AsyncConfigTest` | 线程池 core/max/queue/前缀配置正确 |
| `RabbitMqConfigTest` | 队列持久化、交换机/绑定声明正确 |
| `InboundNotificationPublisherTest` | 投递消息体 + messageId 自动生成 |
| `InboundCompletedEventListenerTest` | 监听器委托 Publisher 投递 |
| `InboundNotificationConsumerTest` | 空消息丢弃、首次处理、重复跳过、失败删键重抛（5 例） |

运行命令：

```powershell
.\mvnw.cmd test -Dtest="InboundNotificationConsumerTest,InboundNotificationPublisherTest,InboundCompletedEventListenerTest,AsyncConfigTest,RabbitMqConfigTest"
```

---

## 八、一句话总结

> 把「确认入库」从「同步只改库存」升级为「事务提交后异步发 MQ 通知 + Redis 幂等消费」，并用线程池、RabbitMQ、Redis、Docker 四个基础设施把这条链路做到**不阻塞、不丢、不重、可容器化部署**。
