# 更改说明（CHANGES）

本次改动把「入库确认」从纯同步事务扩展为「事务提交后异步发 RabbitMQ 通知 + 幂等消费 + Docker 容器化」。

## 1. pom.xml

- 新增依赖 `spring-boot-starter-amqp`（Spring AMQP / RabbitMQ）。
- 新增 `<finalName>app</finalName>`：让产物 jar 名固定为 `app.jar`，便于 Dockerfile 确定性复制（避免 `*.jar` 通配符同时命中 `app.jar` 与 `app.jar.original` 导致 COPY 失败）。

## 2. InboundServiceImpl.confirmInbound（`src/main/java/com/upc/wms/service/impl/InboundServiceImpl.java`）

- 注入 `ApplicationEventPublisher`。
- 在状态置 `COMPLETED`、收货单置 `STORED` 之后新增一行：

  ```java
  applicationEventPublisher.publishEvent(new InboundCompletedEvent(this, order));
  ```

  事件在**事务内**发布，真正的 MQ 投递由监听器在**事务提交后**异步执行。

## 3. application.yaml

- 新增 `spring.rabbitmq.*`：连接信息用环境变量占位（`RABBITMQ_HOST/PORT/USER/PASSWORD/VHOST`），默认值与 `infra/docker-compose.yml` 对齐；`listener.simple` 设为自动确认 + 并发 2~4。
- 新增 `wms.async.*`：入库通知线程池可配置参数。

## 4. 新增 Java 类

| 文件 | 职责 |
| --- | --- |
| `config/RabbitMqConfig.java` | 声明 `wms.inbound.exchange`（topic）、`wms.inbound.completed.queue`（持久化）与绑定；提供 `Jackson2JsonMessageConverter`（生产/消费两端 JSON） |
| `config/AsyncConfig.java` | `@EnableAsync` + `ThreadPoolTaskExecutor`（`inboundNotifyExecutor`），优雅停机等待任务完成 |
| `mq/InboundCompletedMessage.java` | 消息体 DTO，仅含简单类型（String/Long），`messageId` 为幂等键 |
| `mq/InboundCompletedEvent.java` | Spring 领域事件，携带已完成的入库单 |
| `mq/InboundNotificationPublisher.java` | 用 `RabbitTemplate.convertAndSend` 投递 JSON，并写入 AMQP `messageId` 头 |
| `mq/InboundCompletedEventListener.java` | `@TransactionalEventListener(AFTER_COMMIT)` + `@Async` 触发投递 |
| `mq/InboundNotificationConsumer.java` | `@RabbitListener` 消费，用 Redis `setIfAbsent` 做幂等去重 |

## 5. Dockerfile / .dockerignore

- `Dockerfile`：单阶段构建（基于 `eclipse-temurin:17-jre`，本机 `mvn package` 后 COPY fat-jar），`EXPOSE 8088`，用环境变量注入连接信息，不把密钥打进镜像。
- `.dockerignore`：排除 `.git/`、`infra/`、前端/Python 服务等无关文件；保留 `target/` 以 COPY 已打包的 fat-jar。

## 6. 为什么这样设计（要点）

- **幂等**：入库单级别幂等（`COMPLETED` 禁止重复）已存在于业务层；消费端再加一层 `messageId` 的 Redis 幂等，应对 MQ 重复投递/消费者重试。
- **一致性**：`AFTER_COMMIT` 保证「先落库、后通知」；不会出现回滚后仍发通知。
- **性能**：`@Async` 线程池让 HTTP 请求不被 MQ 投递拖慢。

## 7. 补充修复（评审反馈）

### 7.1 消费端幂等去重的失败重试修复

原实现「先 `SETNX` 抢去重标记，再执行业务处理」，若业务处理抛异常，消息重投时会被误判为「重复」直接跳过，导致消息丢失。

修复：`InboundNotificationConsumer` 将业务处理抽为 `process(message)` 方法，`handle` 内捕获业务异常后**删除去重键并重抛**，让 `acknowledge-mode: auto` 触发消息重投后能重新处理。

```java
try {
    process(message);
} catch (RuntimeException ex) {
    stringRedisTemplate.delete(dedupKey);
    throw ex;
}
```

### 7.2 补充自动化测试

新增 5 个单元测试，覆盖本功能的全部技术点（原先仅靠手工运行日志验证）：

| 测试类 | 覆盖点 |
| --- | --- |
| `config/AsyncConfigTest.java` | 线程池核心/最大/队列/线程名前缀配置 |
| `config/RabbitMqConfigTest.java` | 交换机/队列/绑定的声明与持久化 |
| `mq/InboundNotificationPublisherTest.java` | 生产端投递消息体与 messageId 生成 |
| `mq/InboundCompletedEventListenerTest.java` | 事件监听器委托 Publisher 投递 |
| `mq/InboundNotificationConsumerTest.java` | 空消息丢弃、首次处理、重复跳过、业务失败删除去重键并重抛 |
