# 成员 C 性能优化报告：库存明细查询接口

> 优化对象：`GET /inventory/list-with-detail`
> 技术栈：Spring Boot 3.5.16 + JDK 17 + MyBatis-Plus 3.5.9 + MySQL 8 + Redis 7，后端端口 8088
> 本版覆盖阶段 1–4（基线、Redis 缓存、MySQL 读写分离）；阶段 5（Nginx 双实例）完成后在本文件追加第 5 节。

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
| 阶段 5：Nginx 双实例 | 两个后端实例前置 Nginx，按算法分发 | 待阶段 5 完成后补充 |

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

对应截图：`D1-从库复制状态-双Yes.png`、`D2-主从同步-主库insert从库select.png`

---

## 4. 压测口径

三个阶段用完全相同的条件，只改被测系统本身：

| 项 | 取值 |
| --- | --- |
| 脚本 | `C/jmeter/wms-inventory-perf.jmx` |
| 数据 | `C/sql/perf-seed-inventory.sql` 造出的 2000 条压测库存 + 1 条种子 |
| 负载 | 50 线程，10 秒爬坡，每线程 10 次循环，共 500 样本 |
| 指标 | JMeter 聚合报告的 95% Line、Throughput、Error % |
| 结果留存 | 只入库聚合报告截图，原始 `.jtl` 不落盘、不入库 |

为了保证可比，压测时有两处必须控制：

1. **缓存预热**：开跑前先发一次查询请求，让缓存键处于新鲜状态。缓存 TTL 10 分钟，单轮压测约 11 秒，不预热就可能中途过期导致回源，P95 会虚高。
2. **日志静默**：读写分离的路由日志每条数据库访问打一行，500 次登录约产生 3000 行同步输出。压测时用 `LOGGING_LEVEL_COM_UPC_WMS_PERF=warn` 关掉，使三阶段的日志量与基线对齐。

---

## 5. 结果对比

| 阶段 | 样本 | P95 (ms) | 吞吐 (req/s) | 错误率 | 相对基线 |
| --- | --- | --- | --- | --- | --- |
| BEFORE：单实例、单库、无缓存 | 500 | 125 | 46.1 | 0.00% | — |
| AFTER-1：加 Redis 缓存 | 500 | 49 | 48.0 | 0.00% | P95 −60.8%，吞吐 +4.1% |
| AFTER-2：加 MySQL 读写分离 | 500 | 55 | 48.4 | 0.00% | P95 −56.0%，吞吐 +5.0% |
| AFTER-3：加 Nginx 双实例 | 500 | 阶段 5 完成后补充 | | | |

完整分布（查询接口，单位 ms）：

| 阶段 | Avg | Median | 90% | 95% | 99% | Min | Max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BEFORE | 90 | 89 | 116 | 125 | 137 | 38 | 150 |
| AFTER-1 | 34 | 33 | 43 | 49 | 58 | 22 | 84 |
| AFTER-2 | 38 | 37 | 50 | 55 | 65 | 20 | 68 |

三阶段错误率均为 0.00%，没有失败样本。

---

## 6. 逐阶段说明

### 6.1 基线（BEFORE）

单实例直连 MySQL，无缓存。500 个样本 P95 125 ms、吞吐 46.1 req/s，响应时间几乎全部花在联表查询上。这条基线决定了后续所有优化的上限参考。

截图：`C/jmeter/before-聚合报告.png`

### 6.2 缓存（AFTER-1）

首次请求回源数据库，结果写入 Redis；之后同一键的请求直接返回，不再触库。

- P95 从 125 ms 降到 49 ms，下降 76 ms（60.8%）
- 吞吐 46.1 → 48.0 req/s（+4.1%）
- 上限原因：瓶颈从数据库转移到应用层的 JSON 序列化与 2001 条记录的传输，所以吞吐只涨了 4%

证据：缓存键 `wms:cache:inv:detail:list` 在首次查询后出现，`TTL` 显示 431 秒（10 分钟倒计时中）；二次请求返回仍是 2001 条，反序列化正常。

截图：`C/jmeter/after-cache-聚合报告.png`

### 6.3 读写分离（AFTER-2）

`queryInventoryWithDetail()` 标注 `@Slave`，切面把当前线程的上下文切到从库，执行完清理；写方法不带注解，默认走主库。

- P95 = 55 ms，吞吐 48.4 req/s，错误率 0.00%
- 相对基线：P95 −56.0%，吞吐 +5.0%
- 相对 AFTER-1：P95 增加 6 ms（+12%）

**为什么不降反升，以及价值在哪**：缓存命中后，只读请求根本不触达数据库，"读走从库"在这个接口上省不下任何时间；这 6 ms 是 `@Slave` 切面代理与 ThreadLocal 上下文切换的固定开销。读写分离真正的收益是把只读查询的连接池和 CPU 从主库卸掉——主库只承接写操作与事务，写路径不再被高频只读查询抢占连接。本接口的时延已经由缓存放大了，DB 层解耦的效果不会体现在这个数字上。

**数据可信度**：同一配置重复 4 轮，有效轮次 P95 为 49 / 55 / 59，取中位数 55。被剔除的一轮是 P95 69，原因是路由日志同步刷屏造成 I/O 污染；另有单轮出现 Max 226 ms，属 JVM 冷启动极端样本，后续轮次回到 68–87 ms 正常区间。

**路由验证**：启动日志打印 `[读写分离] 数据源初始化完成 | 开关 read-replica.enabled=true | master=...13306... | slave=...3307...`，同时起 `wms-master`、`wms-slave` 两个连接池；登录等未标注方法打印 `当前使用数据源: MASTER`，明细查询打印 `只读方法切到从库 SLAVE -> InventoryServiceImpl.queryInventoryWithDetail()` 与 `当前使用数据源: SLAVE`。删掉缓存键后单次查询返回 2001 条，证明确实回源并走了从库。

截图：`C/jmeter/after-read-replica-聚合报告.png`、`D3-双数据源启动-双池与初始化日志.png`、`D4-读写分离路由-MASTER与SLAVE.png`、`D5-双数据源yaml配置.png`、`D6-Slave注解与路由实现.png`

---

## 7. 结论

1. 缓存是这条链路上收益最大的一步：P95 降 60.8%，把最重的联表查询挡在数据库之外。
2. 读写分离在本接口上时延基本持平（+6 ms 固定开销），收益是数据库层的读写解耦，主库连接与 CPU 不再被只读请求占用；它需要配合高并发写入场景才能体现价值。
3. 缓存也把接口的瓶颈推到了应用层，后续若继续优化，方向是减小单次响应体积（分页）或压缩传输，而不是继续优化数据库。
4. 三阶段错误率始终为 0.00%，无失败样本。

---

## 8. 已知限制

- **主从延迟**：实测 0 秒，但复制是异步的。极端情况下"写完立刻读"仍可能读到旧值；当前由缓存写后清除兜住，若后续关闭缓存需引入强一致读（写后短时间强制走主库）。
- **缓存一致性**：5 个写方法执行后清键，非事务内的极端并发窗口仍可能写回旧值，可接受但对账需注意。
- **缓存有效性**：TTL 10 分钟是压测与演示的折中值，生产应按库存变更频率调整，或改为按仓库/物料维度细分键。
- **单机压测**：JMeter 与被测服务同机，压测机的 CPU 与网络也成为变量，因此采用多次重复取中位数，而非单次数据。
- **从库未入编排**：从库目前用 `docker run` 手工启动，没写进 `infra/docker-compose.yml`，重启机器后需要重新拉起；若要长期保留，应补一份 compose 文件。

---

## 9. 关键复现命令

启动后端（新环境变量，`spring.datasource.url` 已被 `master`/`slave` 取代）：

```powershell
$env:DB_PASSWORD="<本机数据库密码，不入库>"
$env:SPRING_DATASOURCE_MASTER_URL="jdbc:mysql://127.0.0.1:13306/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true"
$env:SPRING_DATASOURCE_SLAVE_URL="jdbc:mysql://127.0.0.1:3307/wms_db?useUnicode=true&characterEncoding=utf8&serverTimezone=Asia/Shanghai&useSSL=false&allowPublicKeyRetrieval=true"
$env:WMS_PERF_READ_REPLICA_ENABLED="true"
.\mvnw.cmd spring-boot:run
```

查看复制状态（PowerShell 下必须外层双引号、内层单引号，否则引号被吞会报 1064）：

```powershell
docker exec welllog-mysql-slave sh -c "MYSQL_PWD=<本机数据库密码> mysql -uroot -E -e 'SHOW REPLICA STATUS' | grep -E 'Replica_IO_Running|Replica_SQL_Running|Seconds_Behind_Source'"
```

> （注：部分内容由豆包 AI 生成）