# WellLog 共享开发环境

这套配置为团队提供 MySQL、Redis、RabbitMQ 和一组虚构的 WMS 数据。后端在宿主机用 Maven Wrapper 启动。以下命令从仓库根目录的 PowerShell 终端执行，需要启动 Docker Desktop 并安装 JDK 17。

## 启动基础服务

```powershell
docker compose version
if (-not (Test-Path infra/.env)) {
    Copy-Item infra/.env.example infra/.env
}
```

在 `infra/.env` 中填写本机的 `DB_PASSWORD` 和 `RABBITMQ_PASSWORD`，`RABBITMQ_USER` 默认使用 `welllog`。如果宿主机已经在使用 `3306`，把 `MYSQL_HOST_PORT` 改为 `13306`，并在启动后端时使用同一个端口。实际 `.env` 由 Git 忽略。

```powershell
$infraArgs = @('--env-file', 'infra/.env', '-f', 'infra/docker-compose.yml')
docker compose @infraArgs config --quiet
docker compose @infraArgs up --wait
docker compose @infraArgs ps
```

| 服务 | 宿主机连接 | 同一 Compose 网络内的连接 |
| --- | --- | --- |
| MySQL | `127.0.0.1:3306`，库 `wms_db` | `mysql:3306` |
| Redis | `127.0.0.1:6379` | `redis:6379` |
| RabbitMQ | `127.0.0.1:5672` | `rabbitmq:5672` |
| RabbitMQ 管理页 | `http://127.0.0.1:15672` | `rabbitmq:15672` |

MySQL 在空数据卷上按文件名顺序执行 `mysql/init/10-schema.sql` 和 `mysql/init/90-demo-seed.sql`。前者来自 WMS 基础表结构，后者准备演示账号、物料、库位、库存和一笔待确认的入库单。已有卷会保留原数据与账号，初始化脚本只在首次建库时执行。需要更新旧库时，先备份并单独审核、执行迁移。 [MySQL 镜像初始化说明](https://hub.docker.com/_/mysql/)

## 启动 WMS 并验证库存

在另一个 PowerShell 终端设置后端环境。`DB_PASSWORD` 使用 `infra/.env` 中的同一个值。此处关闭 AI 功能，方便团队在没有模型密钥时复现库存和入库流程。

```powershell
$password = Read-Host '输入 infra/.env 中的 DB_PASSWORD' -AsSecureString
$env:DB_PASSWORD = [System.Net.NetworkCredential]::new('', $password).Password
$env:JWT_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
$env:DEEPSEEK_ENABLED = 'false'
$env:AGENT_ENABLED = 'false'
$env:SERVER_ADDRESS = '127.0.0.1'
```

如果 `MYSQL_HOST_PORT` 改成了 `13306`，在启动 Maven Wrapper 前执行下面的命令。选用其他端口时同步修改 URL。

```powershell
$env:SPRING_DATASOURCE_URL = 'jdbc:mysql://127.0.0.1:13306/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true'
```

```powershell
.\mvnw.cmd spring-boot:run
```

后端启动在 `8088` 后，用一个新的终端运行以下检查。账号和密码仅对应本地演示数据。

```powershell
$baseUrl = 'http://127.0.0.1:8088'
$login = Invoke-RestMethod -Method Post -Uri "$baseUrl/user/login" `
    -ContentType 'application/json' -Body '{"userCode":"welllog-demo","password":"welllog-demo-only"}'
if ($login.code -ne 200 -or -not $login.data.token) { throw '演示账号登录失败' }
$headers = @{ Authorization = "Bearer $($login.data.token)" }

$inventory = Invoke-RestMethod -Uri "$baseUrl/inventory/list-with-detail" -Headers $headers
$sample = $inventory.data | Where-Object itemCode -eq 'DEMO-MAT-001'
if ($inventory.code -ne 200 -or -not $sample) { throw '未查到演示库存' }
$sample | Select-Object itemCode, batchNo, locationCode, availableQty
```

空卷首次启动时应查到 `DEMO-MAT-001`，批次 `DEMO-BATCH-001`，库位 `DEMO-A-01`，可用库存 `20`。A 可以用这条记录核对远程查询结果，C 可以用同一个接口建立性能基线。

### 可选的入库验证

在同一个终端，用以下请求确认演示入库单 `DEMO-IN-001`。它会增加库存，适合 B 验证入库完成后的异步通知。

```powershell
$body = @{
    inboundId = 9001
    warehouseId = 9001
    operatedBy = 9001
    lines = @(@{
        inspectionLineId = 9001
        itemId = 9001
        batchId = 9001
        locationId = 9001
        inboundQty = 5
    })
} | ConvertTo-Json -Depth 4
$inbound = Invoke-RestMethod -Method Post -Uri "$baseUrl/inbound/confirm" `
    -Headers $headers -ContentType 'application/json' -Body $body
if ($inbound.code -ne 200 -or $inbound.data.inboundStatus -ne 'COMPLETED') {
    throw '演示入库单确认失败'
}
$inbound.data | Select-Object inboundNo, inboundStatus
```

入库单应为 `COMPLETED`，重新查询样例库存应得到 `25`。同一张单只需确认一次。共享截图或日志前，请遮盖令牌和本机凭据。

## 停机与团队维护

```powershell
docker compose @infraArgs down
```

- 日常停机保留数据卷。首次启动失败时，先用 `docker compose @infraArgs logs mysql` 查明原因。已有数据卷不会因修改 `.env` 而自动更换账号密码。
- A/B/C 在各自的 `modules/` 目录提交实现、启动参数、测试步骤和改造前后结果。涉及共享端口、镜像、环境变量或数据库变更时，在 PR 里写清接口约定和验证方法。
- 基础 Compose 供三人日常开发。等 B 的通知服务和 C 的副库、WMS 镜像与 Nginx 配置可独立启动后，由组长在单独的联调 Compose 文件中接入。
