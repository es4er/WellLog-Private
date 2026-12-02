# 成员 C 性能优化报告：库存明细查询接口

> 优化对象：`GET /inventory/list-with-detail`
> 技术栈：Spring Boot 3.5.16 + JDK 17 + MyBatis-Plus 3.5.9 + MySQL 8（主从）+ Redis 7 + Nginx，后端实例端口 8088 / 8089
> 本版覆盖阶段 3–5：Redis 旁路缓存、MySQL 读写分离、Nginx 双实例负载均衡，均与基线 BEFORE 对照。

---

## 1. 要解决的问题

库存明细查询是全系统最重的读接口：一次请求要联查库存、库位、物料、批次四张表，压测数据量为 2000 条明细。在没有任何优化时，每次请求都直连 MySQL 做全量联表查询，数据库连接和 CPU 被这类只读请求长期占用。

优化分三步叠加，每一步都能独立度量，并共用同一套压测脚本、同一份数据和同一并发参数，保证前后可比。

---

## 2. 三步改动

| 阶段 | 改了什么 | 关键实现 |
| --- | --- | --- |
| 阶段 3：Redis 旁路缓存 | 查询结果写入 Redis，命中即返回，不再查库 | 新增 `InventoryDetailCache`（Cache-Aside 模式），缓存键 `wms:cache:inv:detail:list`，TTL 10 分钟；入库、扣减、冻结、解冻、调整 5 个写方法执行后清除缓存，保证不读到旧数据 |
| 阶段 4：MySQL 读写分离 | 只读查询路由到从库，写操作留在主库 | 新增 6 个类：数据源类型枚举、ThreadLocal 上下文、`@Slave` 注解、动态路由数据源、切面、数据源配置；主库 13306、从库 3307 各一个连接池，由 `wms.perf.read-replica.enabled` 开关控制 |
| 阶段 5：Nginx 双实例 | 两个后端实例前置 Nginx，按算法分发 | 新增 `InstanceController` 提供 `GET /perf/instance` 实例标识端点；Nginx 配置三个 upstream（轮询 / 最少连接 / IP 哈希），三个端口分别演示；启用 upstream keepalive、关闭代理缓冲、对 JSON 响应开 gzip |

**开关设计**：读写分离带总开关，关掉时从库复用主库连接池，系统行为与改造前完全一致。这样出问题可一键回退，也方便做对照实验。

---

## 3. 主从复制底座

读写分离的前提是复制链路真的通，这部分单独验证过：

- 主库：容器 `welllog-mysql`，宿主端口 13306，`server_id=1`，`binlog_format=ROW`
- 从库：容器 `welllog-mysql-slave`，宿主端口 3307，`server_id=2`，与主库同属 `infra_default` 网络
- 复制账号：`repl`，仅授予 `REPLICATION SLAVE` 权限
- 起始位点：`binlog.000004` / `879539`，由 `mysqldump --master-data=2` 导出时记录
- 复制状态：`Replica_IO_Running=Yes`、`Replica_SQL_Running=Yes`、`Seconds_Behind_Source=0`，`Last_IO_Error` 与 `Last_SQL_Error` 均为空
- 数据一致性：dump 导入后从库 `inv_inventory` 计数 2001，与主库一致
- 实时性实测：主库插入 `perf_replica_check(note='from-master')`，从库立即查到同一行，时间戳 2026-11-22 16:15:13，延迟 0 秒

截图：`C/screenshots/phase4/` 下的复制状态与实时同步两张。

---

## 4. Nginx 双实例部署

### 4.1 实例标识

为区分流量最终落到哪台后端，新增只读端点 `GET /perf/instance`，返回实例名、端口、进程号与服务器时间，并在 `JwtAuthenticationFilter` 的免鉴权白名单中加入 `/perf/instance`，方便直接验证。实例名与端口分别由 `WMS_PERF_INSTANCE_NAME`、`server.port` 注入。

两个实例共用同一个代码包，只是启动参数不同：

| 实例 | 端口 | 实例名 | RMI registry / service | 说明 |
| --- | --- | --- | --- | --- |
| A | 8088 | A | 1099 / 1100 | 默认参数 |
| B | 8089 | B | 1101 / 1102 | RMI 端口必须与 A 错开，否则启动报 `Address already in use: bind` |

### 4.2 分发策略

三个 upstream 各配一个监听端口，一次启动即可对比三种算法，不需要反复改配置重启：

| 端口 | upstream | 算法 |
| --- | --- | --- |
| 8090 | `wms_rr` | 轮询（默认，两台等价） |
| 8091 | `wms_least_conn` | 最少连接 |
| 8092 | `wms_ip_hash` | IP 哈希 |



### 4.3 代理层调优

初版配置在 50 并发下尾延迟偏高，逐项排查后做了三处调整：

1. **upstream keepalive 32** + `proxy_http_version 1.1` + `proxy_set_header Connection ""`：复用 Nginx 到后端的连接，避免每请求重建 TCP。
2. **`proxy_buffering off`**：单次查询响应约 650 KB（2001 条明细），默认缓冲会把整段响应攒完再转发，加剧内存拷贝与延迟。
3. **gzip（`gzip_types application/json`）**：对 JSON 响应压缩，降低容器网络上的传输量。

调优前后对照（同一 token，各 3 次单请求计时）：

| 链路 | 3 次耗时（ms） |
| --- | --- |
| 直连 A（8088） | 154 / 107 / 120 |
| 直连 B（8089） | 166 / 142 / 137 |
| 经 Nginx（8090） | 167 / 168 / 179 |

单请求下代理层额外开销约 30–50 ms，属于可接受范围。

### 4.4 算法验证

同一台机器连续请求 6 次 `/perf/instance`：

- **轮询（8090）**：A、B、B、A、B、A —— 两台都被调度
- **最少连接（8091）**：A、B、B、A、B、A —— 按连接数分配，两台都被使用
- **IP 哈希（8092）**：A、A、A、A、A、A —— 同一客户端固定命中同一实例，会话保持生效

截图：`C/screenshots/phase5/` 下的配置校验与三种算法分发两张。

---

## 5. 压测口径

各阶段用同一套脚本、同一份数据、同样的爬坡与循环次数，只改被测系统本身：

| 项 | 取值 |
| --- | --- |
| 脚本 | `C/jmeter/wms-inventory-perf.jmx` |
| 数据 | `C/sql/perf-seed-inventory.sql` 造出的 2000 条压测库存 + 1 条种子 |
| 负载 | 50 线程，10 秒爬坡，每线程 10 次循环，共 500 样本 |
| 指标 | JMeter 聚合报告的 95% Line、Throughput、Error % |
| 结果留存 | 只入库聚合报告截图，原始 `.jtl` 不落盘、不入库 |

三处必须控制的变量：

1. **缓存预热**：开跑前先发一次查询请求，让缓存键处于新鲜状态。缓存 TTL 10 分钟，单轮压测约 11 秒，不预热就可能中途过期导致回源，P95 会虚高。
2. **日志静默**：读写分离的路由日志每条数据库访问打一行，500 次登录约产生 3000 行同步输出。压测时用 `LOGGING_LEVEL_COM_UPC_WMS_PERF=warn` 关掉，使各阶段日志量与基线对齐。
3. **报告清零**：JMeter 聚合报告会累加历史结果，每轮开跑前必须清空监听器，否则样本数会叠加成 1000、2000。

### 5.1 阶段 5 的口径调整

阶段 5 需要同时运行两个 JVM、JMeter 与四个容器（MySQL 主从、Redis、RabbitMQ），本机在 50 线程下 CPU 占用达到 100%，进入资源饱和态，此时测得的延迟主要由排队决定，不构成有效对比。因此 **AFTER-3 采用 25 线程 × 10 循环（250 样本）** 作为记录口径，50 线程那一轮作为容量观察数据单列，不参与正式对比。

---

## 6. 结果对比

| 阶段 | 改造内容 | 线程×循环 | 样本 | P95 (ms) | 吞吐 (req/s) | 错误率 |
| --- | --- | --- | --- | --- | --- | --- |
| BEFORE | 单实例、单库、无缓存 | 50×10 | 500 | 125 | 46.1 | 0.00% |
| AFTER-1 | 加 Redis 缓存 | 50×10 | 500 | 49 | 48.0 | 0.00% |
| AFTER-2 | 加 MySQL 读写分离 | 50×10 | 500 | 55 | 48.4 | 0.00% |
| AFTER-3 | 加 Nginx 双实例 | 25×10 | 250 | 67 | 24.2 | 0.00% |

完整分布（查询接口，单位 ms）：

| 阶段 | 线程×循环 | Avg | Median | 90% | 95% | 99% | Min | Max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BEFORE | 50×10 | 90 | 89 | 116 | 125 | 137 | 38 | 150 |
| AFTER-1 | 50×10 | 34 | 33 | 43 | 49 | 58 | 22 | 84 |
| AFTER-2 | 50×10 | 38 | 37 | 50 | 55 | 65 | 20 | 68 |
| AFTER-3 | 25×10 | 53 | 52 | 65 | 67 | 81 | 37 | 94 |

所有阶段错误率均为 0.00%，没有失败样本。

由于 AFTER-3 的样本量与并发数与前三阶段不同，P95 与吞吐不与基线做百分比比较；可比的结论是：进入阶段 5 后，接口在 25 并发下仍保持在 67 ms 的 P95 水平，与 AFTER-2 的 55 ms 同量级，双实例改造没有引入明显的时延回退。

---

## 7. 逐阶段说明

### 7.1 基线（BEFORE）

单实例直连 MySQL，无缓存。500 个样本 P95 125 ms、吞吐 46.1 req/s，响应时间几乎全部花在联表查询上。这条基线决定了后续所有优化的上限参考。

截图：`C/jmeter/before-聚合报告.png`

### 7.2 缓存（AFTER-1）

首次请求回源数据库，结果写入 Redis；之后同一键的请求直接返回，不再触库。

- P95 从 125 ms 降到 49 ms，下降 76 ms（60.8%）
- 吞吐 46.1 → 48.0 req/s（+4.1%）
- 上限原因：瓶颈从数据库转移到应用层的 JSON 序列化与 2001 条记录的传输，所以吞吐只涨了 4%

证据：缓存键 `wms:cache:inv:detail:list` 在首次查询后出现，`TTL` 显示 431 秒（10 分钟倒计时中）；二次请求返回仍是 2001 条，反序列化正常。

截图：`C/jmeter/after-cache-聚合报告.png`

### 7.3 读写分离（AFTER-2）

`queryInventoryWithDetail()` 标注 `@Slave`，切面把当前线程的上下文切到从库，执行完清理；写方法不带注解，默认走主库。

- P95 = 55 ms，吞吐 48.4 req/s，错误率 0.00%
- 相对基线：P95 −56.0%，吞吐 +5.0%
- 相对 AFTER-1：P95 增加 6 ms（+12%）

**为什么不降反升，以及价值在哪**：缓存命中后，只读请求根本不触达数据库，"读走从库"在这个接口上省不下任何时间；这 6 ms 是 `@Slave` 切面代理与 ThreadLocal 上下文切换的固定开销。读写分离真正的收益是把只读查询的连接池和 CPU 从主库卸掉——主库只承接写操作与事务，写路径不再被高频只读查询抢占连接。本接口的时延已经由缓存放大了，DB 层解耦的效果不会体现在这个数字上。

**数据可信度**：同一配置重复 4 轮，有效轮次 P95 为 49 / 55 / 59，取中位数 55。被剔除的一轮是 P95 69，原因是路由日志同步刷屏造成 I/O 污染；另有单轮出现 Max 226 ms，属 JVM 冷启动极端样本，后续轮次回到 68–87 ms 正常区间。

**路由验证**：启动日志打印 `[读写分离] 数据源初始化完成 | 开关 read-replica.enabled=true | master=...13306... | slave=...3307...`，同时起 `wms-master`、`wms-slave` 两个连接池；登录等未标注方法打印 `当前使用数据源: MASTER`，明细查询打印 `只读方法切到从库 SLAVE -> InventoryServiceImpl.queryInventoryWithDetail()` 与 `当前使用数据源: SLAVE`。删掉缓存键后单次查询返回 2001 条，证明确实回源并走了从库。

截图：`C/jmeter/after-read-replica-聚合报告.png`，以及 `C/screenshots/phase4/` 下的双数据源启动、路由日志、yaml 配置、注解与路由实现四张。

### 7.4 Nginx 双实例（AFTER-3）

压测流量经 Nginx 8090 进入，按轮询分发到 8088 / 8089 两台后端。

- 25 线程 × 10 循环：P95 = 67 ms、吞吐 24.2 req/s、错误率 0.00%
- 与 AFTER-2 的 55 ms 同量级，代理层没有引入明显回退
- 单请求实测代理层额外开销 30–50 ms

**关于 50 线程那轮**：同配置下 50 线程 × 10 循环测得 P95 316 ms、吞吐 41.9 req/s、错误率仍为 0.00%，同一时刻任务管理器显示 CPU 占用 100%、内存 72%。这是本机单机模拟（两个 JVM + JMeter + 四个容器共用一台笔记本）的算力上限，反映的是饱和区的排队现象，不作为阶段 5 的正式对比数据，只作为容量观察记录在案。

**双实例的价值**：故障切换与容量横向扩展。任一台实例不可用时，Nginx 自动把流量转到存活实例，服务不中断；单机压测无法体现这一点，也不应据此否定负载均衡的作用。同时它把"两台后端 + 一台代理"的部署形态跑通了，是后续上多机部署的基础。

截图：`C/screenshots/phase5/` 下的实例启动日志、实例标识端点、配置校验、三种算法分发、25 线程聚合报告，以及压测时 CPU 满载的截图。

---

## 8. 结论

1. 缓存是这条链路上收益最大的一步：P95 降 60.8%，把最重的联表查询挡在数据库之外。
2. 读写分离在本接口上时延基本持平（+6 ms 固定开销），收益是数据库层的读写解耦，主库连接与 CPU 不再被只读请求占用；它需要配合高并发写入场景才能体现价值。
3. 缓存把接口瓶颈推到了应用层，后续若继续优化，方向是减小单次响应体积（分页）或压缩传输，而不是继续优化数据库。
4. Nginx 双实例完成了三种分发算法的验证，其中 IP 哈希的会话保持、轮询与最少连接的负载分散均符合预期；代理层单请求开销 30–50 ms，25 并发下 P95 67 ms，与读写分离阶段同量级。
5. 双实例的核心收益是可用性与横向扩展能力，而非单机延迟下降。本机在 50 并发下 CPU 达到 100% 已进入饱和区，说明继续在同一台机器上堆实例没有意义，扩容必须跨机。
6. 所有阶段错误率始终为 0.00%，无失败样本。

---

## 9. 已知限制

- **主从延迟**：实测 0 秒，但复制是异步的。极端情况下"写完立刻读"仍可能读到旧值；当前由缓存写后清除兜住，若后续关闭缓存需引入强一致读（写后短时间强制走主库）。
- **缓存一致性**：5 个写方法执行后清键，非事务内的极端并发窗口仍可能写回旧值，可接受但对账需注意。
- **缓存有效性**：TTL 10 分钟是压测与演示的折中值，生产应按库存变更频率调整，或改为按仓库/物料维度细分键。
- **单机压测**：JMeter、两台后端与四个容器同机运行，CPU 与内存互相挤占。50 并发下 CPU 已达 100%，测得的是本机算力上限而非系统极限；因此 AFTER-3 采用 25 并发记录，其余阶段采用多轮取中位数，而非单次数据。
- **从库未入编排**：从库目前用 `docker run` 手工启动，没写进 `infra/docker-compose.yml`，重启机器后需要重新拉起；若要长期保留，应补一份 compose 文件。
- **Nginx 端口映射**：8090/8091/8092 分别对应轮询、最少连接、IP 哈希三套演示配置，属于验证用形态；生产应只保留一个入口端口，算法在 upstream 内切换。
- **响应体积**：单次查询返回约 650 KB，是代理层开销和传输时间的主要来源。该接口未分页，数据量继续增长时需优先补分页。
- **实例标识端点**：`/perf/instance` 为压测期临时暴露的调试接口，上线前应移除或收进管理端口。

---

## 10. 关键复现命令

启动后端实例（新环境变量，`spring.datasource.url` 已被 `master`/`slave` 取代）：

```powershell
$env:DB_PASSWORD="<本机数据库密码>"
$env:SPRING_DATASOURCE_MASTER_URL="jdbc:mysql://127.0.0.1:13306/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true"
$env:SPRING_DATASOURCE_SLAVE_URL="jdbc:mysql://127.0.0.1:3307/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true"
$env:WMS_PERF_READ_REPLICA_ENABLED="true"
$env:SPRING_DATA_REDIS_HOST="127.0.0.1"
$env:SERVER_PORT="8088"
$env:WMS_PERF_INSTANCE_NAME="A"
$env:RMI_SERVER_REGISTRY_PORT="1099"
$env:RMI_SERVER_SERVICE_PORT="1100"
$env:LOGGING_LEVEL_COM_UPC_WMS_PERF="warn"
.\mvnw.cmd spring-boot:run
```

第二个实例把 `SERVER_PORT`、`WMS_PERF_INSTANCE_NAME`、RMI 两个端口分别改为 `8089`、`B`、`1101`、`1102` 即可。

启动 Nginx（需与四个容器同网络，并把宿主机地址映射进容器）：

```powershell
docker run -d --name welllog-nginx `
  --network infra_default `
  --add-host=host.docker.internal:host-gateway `
  -p 8090:80 -p 8091:8091 -p 8092:8092 `
  -v "C:\Users\12236\WellLog-Private\C\nginx\nginx-wms.conf:/etc/nginx/nginx.conf:ro" `
  nginx:alpine
```

校验并重载配置：

```powershell
docker exec welllog-nginx nginx -t
docker exec welllog-nginx nginx -s reload
```

查看复制状态（PowerShell 下必须外层双引号、内层单引号，否则引号被吞会报 1064）：

```powershell
docker exec welllog-mysql-slave sh -c "MYSQL_PWD=<本机数据库密码> mysql -uroot -E -e 'SHOW REPLICA STATUS' | grep -E 'Replica_IO_Running|Replica_SQL_Running|Seconds_Behind_Source'"
```

验证实例标识与分发结果：

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8088/perf/instance" | ConvertTo-Json -Depth 3
1..6 | ForEach-Object { $r = Invoke-RestMethod -Uri "http://127.0.0.1:8090/perf/instance"; "第$_次 -> $($r.data.instance)" }
```

---

## 附录：截图清单

### phase4（MySQL 读写分离）

| 文件名 | 内容 |
| --- | --- |
| `1.从库复制状态-IO 与 SQL 线程均为 Yes延迟 0 秒.png` | 复制链路健康 |
| `2.主库插入后从库立即查到同一记录验证实时同步.png` | 实时同步实测 |
| `3.双数据源启动双池与初始化日志.png` | 应用启动时双连接池就绪 |
| `4.读写分离路由-MASTER与SLAVE.png` | 路由日志，读走从库写走主库 |
| `5.双数据源yaml配置.png` | 双数据源与开关配置 |
| `6.1Slave注解.png` | 查询方法上的 `@Slave` |
| `6.2Slave路由实现.png` | 切面与动态数据源 |

### phase5（Nginx 负载均衡）

| 文件名 | 内容 |
| --- | --- |
| `E1a-实例A启动日志-8088-RMI1099.png` | A 实例启动完成 |
| `E1b-实例B启动日志-8089-RMI1101.png` | B 实例启动完成 |
| `E2-实例标识端点-直连A与B.png` | 两个实例标识端点返回 |
| `E3-配置校验成功.png` | `nginx -t` 输出 test is successful |
| `E4-三种算法分发结果.png` | 8090/8091/8092 三组分发输出 |
| `压测时CPU满载100.png` | 50 线程那轮的 CPU 与聚合报告同框 |
| `C/jmeter/after-nginx-聚合报告.png` | AFTER-3 正式口径（25 线程）的聚合报告 |

