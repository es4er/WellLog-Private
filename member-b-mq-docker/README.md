# 成员 B：异步通信与容器化重构（入库完成异步通知）

> 主题：入库确认（DEMO-IN-001）完成后，通过 RabbitMQ 异步发送通知，并完成 Docker 容器化部署。

## 1. 覆盖的技术点

| 技术点 | 落点 |
| --- | --- |
| Java 多线程机制 | `config/AsyncConfig.java`（`@EnableAsync` + `ThreadPoolTaskExecutor` 线程池）、`mq/InboundCompletedEventListener`（`@Async`） |
| RabbitMQ 消息队列 | `spring-boot-starter-amqp` 依赖、`config/RabbitMqConfig.java`（交换机/队列/绑定 + JSON 序列化） |
| 异步消息处理 | `@TransactionalEventListener(AFTER_COMMIT)` 事务提交后异步投递，`@RabbitListener` 异步消费 |
| 幂等消费 | `mq/InboundNotificationConsumer` 用 Redis `SETNX`（`setIfAbsent` + TTL）对 messageId 去重 |
| 微服务设计与 Docker 容器化 | 根目录单阶段 `Dockerfile`（本机打包 + COPY fat-jar），复用 `infra/docker-compose.yml` 的 MySQL/Redis/RabbitMQ |

## 2. 架构

```
POST /inbound/confirm (DEMO-IN-001, DRAFT -> COMPLETED)
        │
        ▼
InboundServiceImpl.confirmInbound()         @Transactional
        │  事务内：写明细行 + 增加库存 + 状态置 COMPLETED
        │  事务内：publishEvent(InboundCompletedEvent)
        ▼
InboundCompletedEventListener.onInboundConfirmed()
        │  @Async("inboundNotifyExecutor")  ← 独立线程池，不阻塞 HTTP
        │  @TransactionalEventListener(AFTER_COMMIT)  ← 事务提交成功才触发
        ▼
InboundNotificationPublisher.publish()      RabbitTemplate.convertAndSend(JSON)
        │
        ▼
  RabbitMQ: wms.inbound.exchange ──(inbound.completed)──> wms.inbound.completed.queue
        │
        ▼
InboundNotificationConsumer.handle()        @RabbitListener
        │  Redis SETNX(messageId) 去重：首次处理 true，重复投递 false → 跳过
        ▼
  业务通知（本演示以日志模拟，可替换为 ERP/MES 推送）
```

### 关键设计决策

1. **事务提交后投递（`AFTER_COMMIT`）**：通知一定在「库存/状态已持久化」之后才发出，避免事务回滚却已发通知的脏数据。
2. **`@Async` + 独立线程池**：MQ 投递与业务请求解耦，请求线程不等待 broker 确认。
3. **JSON 消息 + messageId**：`Jackson2JsonMessageConverter` 序列化，`messageId`（UUID）作为幂等键。
4. **Redis SETNX 幂等消费**：`setIfAbsent(key, "1", 7d)` 原子抢占，覆盖 RabbitMQ 重投窗口。

## 3. 目录结构（本次交付）

```
Dockerfile                                     # 可运行的单阶段构建（本机打包 + COPY fat-jar）
.dockerignore                                  # 构建上下文排除项
pom.xml                                        # + spring-boot-starter-amqp + finalName
src/main/resources/application.yaml            # + spring.rabbitmq / wms.async 配置
src/main/java/com/upc/wms/config/RabbitMqConfig.java       # 交换机/队列/绑定/JSON 转换器
src/main/java/com/upc/wms/config/AsyncConfig.java          # 异步线程池
src/main/java/com/upc/wms/mq/InboundCompletedMessage.java  # 消息体 DTO
src/main/java/com/upc/wms/mq/InboundCompletedEvent.java    # 领域事件
src/main/java/com/upc/wms/mq/InboundNotificationPublisher.java  # 生产者
src/main/java/com/upc/wms/mq/InboundCompletedEventListener.java # 事务提交后异步投递
src/main/java/com/upc/wms/mq/InboundNotificationConsumer.java   # 幂等消费者
src/main/java/com/upc/wms/service/impl/InboundServiceImpl.java  # 发布事件（2 处小改动）
member-b-mq-docker/                            # 本文档目录（前后对比 + 说明）
```

## 4. 快速开始

见 [REPRODUCE.md](REPRODUCE.md) 的完整复现步骤，摘要如下：

```powershell
# 1) 启动中间件（MySQL / Redis / RabbitMQ）
docker compose -f infra/docker-compose.yml up -d

# 2) 本地运行（或见 Dockerfile 容器化运行）
./mvnw.cmd spring-boot:run

# 3) 触发入库确认（DEMO-IN-001, inboundId=9001）
#    POST http://localhost:8088/inbound/confirm
#    {"inboundId":9001,"operatedBy":9001,"lines":[{"inspectionLineId":9001,"itemId":9001,"batchId":9001,"locationId":9001,"inboundQty":5}]}
```

## 5. 相关文档

- [CHANGES.md](CHANGES.md) —— 逐文件更改说明
- [BEFORE-AFTER.md](BEFORE-AFTER.md) —— 关键文件前后对比
- [REPRODUCE.md](REPRODUCE.md) —— 复现步骤（含验证幂等）
- [COMPARISON-RESULTS.md](COMPARISON-RESULTS.md) —— 脱敏后的前后运行结果对比
- [config/](config/) —— 配置模板
