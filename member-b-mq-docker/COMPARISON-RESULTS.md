# 对比结果（COMPARISON-RESULTS）

> 以下为实际运行对比结果，敏感信息（密码、端口）已按需标注。

## 1. 现象对比总览

| 维度 | BEFORE（重构前） | AFTER（重构后） |
| --- | --- | --- |
| 依赖 | 无 `spring-boot-starter-amqp` | 已引入 Spring AMQP |
| 确认入库后 | 仅返回结果，无任何通知 | 事务提交后异步投递 RabbitMQ 通知 |
| RabbitMQ 队列 | 无（broker 上无相关队列） | `wms.inbound.completed.queue`（持久化） |
| 消费处理 | 无 | `@RabbitListener` 异步消费 + Redis 幂等去重 |
| 重复投递 | 不适用 | 第二次自动跳过（Redis SETNX 拦截） |
| 部署产物 | 无 Dockerfile | 单阶段 Dockerfile，本地打包 + 拷贝 fat-jar，可 `docker build` |

## 2. 消息链路证据（真实运行日志）

### 2.1 生产者日志（AFTER）

```
2026-11-08T19:22:42.267+08:00  INFO [nbound-notify-1] c.u.wms.mq.InboundNotificationPublisher
      已投递入库完成通知：messageId=60c257b59d0e440496bab1ac6771a714, inboundNo=DEMO-IN-001
```

### 2.2 消费者日志（AFTER，首次处理）

```
2026-11-08T19:22:42.784+08:00  INFO [ntContainer#0-2] c.u.wms.mq.InboundNotificationConsumer
      处理入库完成通知：messageId=60c257b59d0e440496bab1ac6771a714, inboundNo=DEMO-IN-001, inboundId=9001, warehouseId=9001
```

### 2.3 消费者日志（AFTER，重复投递被跳过）

```
2026-11-08T19:24:06.164+08:00  WARN [ntContainer#0-1] c.u.wms.mq.InboundNotificationConsumer
      重复消息，跳过处理：messageId=60c257b59d0e440496bab1ac6771a714, inboundNo=DEMO-IN-001
```

### 2.4 Redis 去重键（AFTER）

```
redis-cli KEYS mq:inbound:consumed:*
1) "mq:inbound:consumed:60c257b59d0e440496bab1ac6771a714"

redis-cli TTL mq:inbound:consumed:60c257b59d0e440496bab1ac6771a714
604686  # ≈ 604800s（7 天）
```

### 2.5 业务层幂等（AFTER，重复确认入库）

```
POST /inbound/confirm (inboundId=9001)
-> {"code":500,"message":"入库单已完成，不能重复入库","data":null}
```

## 3. RabbitMQ 队列指标

| 指标 | BEFORE | AFTER（确认一次后） | AFTER（重复投递后） |
| --- | --- | --- | --- |
| Queue 存在 | 否 | 是 | 是 |
| Ready | — | 0 | 0 |
| Delivered（累计投递） | — | 1 | 2（第 2 条被幂等跳过） |
| 业务实际处理次数 | — | 1 | 1 |

## 4. Docker 构建与运行

```
docker build -t welllog-wms:async .     # 构建成功，基于 eclipse-temurin:17-jre
docker run -d --name welllog-wms -p 8088:8088 \
  -e DB_PASSWORD=... -e RABBITMQ_HOST=host.docker.internal \
  -e RABBITMQ_USER=welllog -e RABBITMQ_PASSWORD=... \
  -e SPRING_DATASOURCE_URL="jdbc:mysql://host.docker.internal:3306/wms_db?..." \
  -e SPRING_DATA_REDIS_HOST=host.docker.internal welllog-wms:async
```

容器启动日志出现 `Started WmsApplication`，MySQL / Redis / RabbitMQ 连接均建立成功。

## 5. 结论

1. 入库确认完成后能够稳定异步发出通知，且不阻塞确认接口。
2. 通知在事务提交后才发出，回滚场景不会产生脏通知。
3. 同一 `messageId` 无论投递多少次，业务只处理一次（Redis SETNX 幂等）。
4. `Dockerfile` 可成功构建并运行，实现容器化部署。
