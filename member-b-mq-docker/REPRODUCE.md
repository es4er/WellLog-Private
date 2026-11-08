# 复现步骤（REPRODUCE）

## 前置条件

- JDK 17、Maven 3.9+（或使用仓库自带 `mvnw.cmd`）
- Docker Desktop（用于 MySQL / Redis / RabbitMQ 及容器化运行）
- 端口：8088（应用）、3306（MySQL）、6379（Redis）、5672/15672（RabbitMQ）

## 步骤 1：准备中间件

复制并填写环境变量（RabbitMQ 需要用户名密码）：

```powershell
Copy-Item infra/.env.example infra/.env
# 编辑 infra/.env，设置 DB_PASSWORD 与 RABBITMQ_PASSWORD
```

启动 MySQL / Redis / RabbitMQ：

```powershell
docker compose -f infra/docker-compose.yml up -d
docker compose -f infra/docker-compose.yml ps   # 确认三个容器 healthy
```

> `infra/mysql/init/90-demo-seed.sql` 已包含 `DEMO-IN-001`（`in_inbound_order.inbound_id=9001`，状态 `DRAFT`）。

## 步骤 2：启动应用

### 方式 A：本地 IDE / Maven

```powershell
$env:RABBITMQ_PASSWORD="<你设置的密码>"
$env:DB_PASSWORD="<你设置的密码>"
./mvnw.cmd spring-boot:run
```

### 方式 B：Docker 容器化运行（验证 Dockerfile 可运行）

```powershell
# 1) 构建镜像
docker build -t welllog-wms:async .

# 2) 运行容器，通过环境变量指向本机（host.docker.internal）的中间件
docker run -d --name welllog-wms -p 8088:8088 `
  -e DB_PASSWORD=<密码> `
  -e RABBITMQ_HOST=host.docker.internal `
  -e RABBITMQ_USER=welllog `
  -e RABBITMQ_PASSWORD=<密码> `
  -e SPRING_DATASOURCE_URL="jdbc:mysql://host.docker.internal:3306/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true" `
  -e SPRING_DATA_REDIS_HOST=host.docker.internal `
  -e FILE_UPLOAD_ROOT_PATH=/app/upload `
  -e FILE_UPLOAD_TEMP_PATH=/app/upload/temp `
  -e INSPECTION_SERVICE_BASE_URL=http://host.docker.internal:8002 `
  welllog-wms:async

docker logs -f welllog-wms   # 看到 Started WmsApplication 即启动成功
```

## 步骤 3：登录并触发入库确认（DEMO-IN-001）

```powershell
# 1) 登录拿 token（演示账号 welllog-demo / welllog-demo-only）
$login = Invoke-RestMethod -Method Post -Uri "http://localhost:8088/user/login" `
  -ContentType "application/json" `
  -Body '{"userCode":"welllog-demo","password":"welllog-demo-only"}'
$token = $login.data.token

# 2) 触发入库确认
$body = '{"inboundId":9001,"warehouseId":9001,"operatedBy":9001,"lines":[{"inspectionLineId":9001,"itemId":9001,"batchId":9001,"locationId":9001,"inboundQty":5}]}'
Invoke-RestMethod -Method Post -Uri "http://localhost:8088/inbound/confirm" `
  -ContentType "application/json" `
  -Headers @{ Authorization = "Bearer $token" } `
  -Body $body
```

预期：返回 `code=200`，`data.inboundStatus=COMPLETED`。

## 步骤 4：观察 MQ 通知

1. 打开 RabbitMQ 管理台：`http://localhost:15672`（账号 `welllog`）。
2. `Queues` 页查看 `wms.inbound.completed.queue`，应有 1 条消息被消费（`Ready=0`，`Delivered` 增长）。
3. 应用日志应出现：
   - `已投递入库完成通知：messageId=..., inboundNo=DEMO-IN-001`
   - `处理入库完成通知：messageId=..., inboundNo=DEMO-IN-001 ...`

## 步骤 5：验证幂等（重复投递只处理一次）

### 5.1 业务层幂等（重复确认）

再次提交同一请求：

```powershell
Invoke-RestMethod -Method Post -Uri "http://localhost:8088/inbound/confirm" `
  -ContentType "application/json" `
  -Headers @{ Authorization = "Bearer $token" } `
  -Body $body
```

预期：返回 `code=500`、`入库单已完成，不能重复入库`，且**不会再投递新消息**（队列无新增）。

### 5.2 消费端幂等（消息重复投递）

手动往队列注入一条与已消费消息相同 `messageId` 的消息（模拟重复投递），在管理台 `Queues -> wms.inbound.completed.queue -> Publish message`：

- 属性 `headers` 或 body 里 `messageId` 使用步骤 4 日志里出现的值。

预期日志出现：

```
重复消息，跳过处理：messageId=<同一值>, inboundNo=DEMO-IN-001
```

说明同一 `messageId` 只被业务处理一次，第二次直接跳过。

### 5.3 查看 Redis 去重键

```powershell
docker exec -it welllog-redis redis-cli KEYS "mq:inbound:consumed:*"
# 返回 mq:inbound:consumed:<messageId>，TTL 7 天
```

## 步骤 6：验证 Dockerfile 产物

```powershell
# 先在本机打包（生成 target/app.jar）
mvn clean package -DskipTests

docker build -t welllog-wms:async .
# 预期：构建成功，最终镜像仅含 JRE，约 300MB 级别
```
