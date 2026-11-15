# 截图清单与说明

> 本文件是成员 B 任务「异步通信与容器化重构」的截图索引，用于说明每张截图的内容与证明点。
> 实际截图文件建议放在 `images/` 目录下，文件名见下表第一列。

## 截图命名与说明

| 文件名 | 截图内容 | 证明了什么 |
| --- | --- | --- |
| `B-01-docker-containers.png` | `docker compose ps`，MySQL/Redis/RabbitMQ 三容器 `Up (healthy)` | 容器化部署的中间件环境就绪 |
| `B-02-inbound-before.png` | 入库单 `DRAFT` + 库存 `20` | 入库前的初始状态（前后对比的"前"） |
| `B-03-app-startup.png` | 启动日志：`HikariPool-1 Start completed`、`amqp://welllog@...`、`Started WmsApplication` | 应用成功启动，MySQL 和 RabbitMQ 都连上 |
| `B-04-confirm-success.png` | 确认接口返回 `code=200 success` | 入库确认成功 |
| `B-05-mq-publish-consume.png` | 两条日志：`[nbound-notify-1]` 投递 + `[ntContainer#0-2]` 消费 | 异步通知链路打通（线程名证明异步） |
| `B-06-rabbitmq-queue.png` | RabbitMQ 队列 `wms.inbound.completed.queue`，`Consumers: 2`、`Ready: 0` | 消息已消费、消费端在线（并发=2 与配置一致） |
| `B-07-rabbitmq-exchange.png` | 交换机 `wms.inbound.exchange`（topic、durable） | 交换机/队列声明正确 |
| `B-08-redis-dedup-key.png` | Redis 键 `mq:inbound:consumed:<messageId>`，TTL≈7天 | 幂等去重键已写入 |
| `B-09-inbound-after.png` | 入库单 `COMPLETED` + 库存 `25` | 入库后状态（对比 B-02，库存 20→25） |
| `B-10-confirm-duplicate.png` | 重复确认返回 `code=500`「入库单已完成，不能重复入库」 | 业务层幂等：不能重复入库 |
| `B-11-mq-duplicate-skip.png` | 日志「重复消息，跳过处理」 | 消费层幂等：重复消息被 Redis SETNX 拦截 |
| `B-12-mq-manual-consume.png` | 日志「处理入库完成通知：messageId=manual-test-001」 | 新消息正常消费（与 B-11 形成幂等对比） |
| `B-13-unit-test-pass.png` | VSCode Testing 面板：`businessFailure_deletesDedupKey_andRethrows...` ✅ passed | 失败重试用例通过，测试覆盖完整 |


## 证据链总结

13 张图按顺序构成一条完整证据链：

```
环境就绪 → 入库前 → 启动 → 确认成功 → 异步投递/消费 → MQ/Redis 落库 → 幂等双向验证 → 单测通过
```
