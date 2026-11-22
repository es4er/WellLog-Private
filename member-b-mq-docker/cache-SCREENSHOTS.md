# 截图清单与说明（SCREENSHOTS）

> 本文件是成员 B 任务「缓存机制（Redis 旁路缓存 Cache-Aside）」的截图索引，用于说明每张截图的内容与证明点。
> 实际截图文件统一放在本目录下的 `cache-images/`，文件名规范为 `C-序号-描述.png`。

## 前置：打开 SQL 日志（用于证明"回源 vs 命中"）

复现前在 `src/main/resources/application.yaml` 的 `mybatis-plus.configuration` 下打开：

```yaml
mybatis-plus:
  configuration:
    log-impl: org.apache.ibatis.logging.stdout.StdOutImpl
```

> 打开后第一次查询会打印 `==> Preparing: SELECT ... FROM md_item`，第二次命中缓存时则**没有**该语句，两张截图对比即可证明「业务模块访问缓存」。

## 截图命名与说明（共 12 张）

| 文件名 | 截图内容 | 证明了什么 |
| --- | --- | --- |
| `C-01-docker-containers.png` | `docker compose ps` 输出，`welllog-mysql`、`welllog-redis` 状态为 `Up (healthy)` | 缓存依赖的 MySQL/Redis 环境就绪 |
| `C-02-app-startup.png` | 应用启动日志，出现 `Started WmsApplication`（可含 Redis 连接无报错） | 应用启动成功、成功连上 Redis |
| `C-03-item-list-first-query.png` | 第一次 `GET /master/item/list` 后，应用日志出现 `==> Preparing: SELECT ... FROM md_item` | 首次请求回源数据库（缓存的"前"） |
| `C-04-redis-key-and-ttl.png` | `redis-cli KEYS "cache:md:*"` 返回 `cache:md:item:all` 等键 + `redis-cli TTL "cache:md:item:all"` 返回约 `1800` | 查询结果已写入缓存服务器，且带 30 分钟过期时间 |
| `C-05-item-list-cache-hit.png` | 第二次 `GET /master/item/list` 后，应用日志**无** `SELECT ... FROM md_item` | 业务模块访问缓存、不再打数据库 |
| `C-06-item-add-success.png` | `POST /master/item/add` 返回 `code=200`、`message=success` | 写库成功 |
| `C-07-redis-key-evicted.png` | 新增物料后 `redis-cli KEYS "cache:md:item:all"` 返回空 | 修改数据库后缓存被主动失效 |
| `C-08-item-list-refill.png` | 再次 `GET /master/item/list` 返回含新增物料 + `cache:md:item:all` 键重新出现 | 下次读取自动回填最新数据 |
| `C-09-unit-test-pass.png` | `./mvnw.cmd test` 输出 `Tests run: 13, Failures: 0, Errors: 0` | 缓存命中/失效逻辑有单测覆盖 |
| `C-10-code-cache-service.png` | `CacheService.java` 的 `getList`/`set`/`delete` 代码 | 缓存封装实现（含泛型反序列化与脏缓存自愈） |
| `C-11-code-masterdata-cacheaside-1.png` | `MasterDataServiceImpl.java` 的 `listItems()` 读缓存代码（getList → 回源 → set 回填） | 业务模块读缓存的落点 |
| `C-12-code-masterdata-cacheaside-2.png` | `MasterDataServiceImpl.java` 的 `addItem()` 写后失效代码（insert → delete） | 业务模块写库后失效缓存的落点 |

## 每张截图的内容细节与观察重点

1. **C-01**：关注两行 `STATUS` 均为 `Up (healthy)`，说明 `welllog-mysql`（3306）与 `welllog-redis`（6379）均已就绪，是后续缓存读写的基础环境。
2. **C-02**：关注日志最后一行 `Started WmsApplication in X seconds`，表示 Spring Boot 启动完成；无 Redis 连接异常即表示 `StringRedisTemplate` 可用。
3. **C-03**：核心是日志里的 `==> Preparing: SELECT ... FROM md_item` 与 `==> Parameters:` 行，证明第一次查询未命中缓存、回源了数据库。
4. **C-04**：`KEYS "cache:md:*"` 返回键列表，说明第 3 步的查询结果已被写入 Redis；`TTL cache:md:item:all` 返回 `(integer) 1800`，即 1800 秒 = 30 分钟过期。
5. **C-05**：与 C-03 对比，本次查询日志中**没有**任何 `SELECT ... FROM md_item`，说明命中了缓存、未访问数据库。
6. **C-06**：返回 JSON 中 `code=200`、`message=success`，`data` 含刚插入的物料信息，说明新增写入数据库成功。
7. **C-07**：`KEYS "cache:md:item:all"` 返回 `(empty array)`（或空列表），说明新增物料后列表缓存被 `delete` 主动失效。
8. **C-08**：查询结果列表中出现新增物料（如 `CACHE-002`），同时 `KEYS "cache:md:item:all"` 键重新出现，说明下次读取自动回源并回填了最新数据。
9. **C-09**：关注输出末尾 `Tests run: 13, Failures: 0, Errors: 0, Skipped: 0`，说明 `CacheServiceTest`（7 例）与 `MasterDataServiceImplCacheTest`（6 例）全部通过。
10. **C-10**：关注 `getList`（泛型集合反序列化）、`set`（JSON 序列化 + TTL）、`delete`（失效）三个方法，以及反序列化失败时 `delete` 脏缓存的自愈逻辑。
11. **C-11**：关注 `listItems()` 中「先 `getList` 查缓存 → 命中直接返回 → 未命中 `selectList` 回源 → `set` 回填」的完整 Cache-Aside 读路径。
12. **C-12**：关注 `addItem()` 中「`insert` 写库成功后 `delete(CACHE_ITEM_ALL)` 失效列表缓存」的写路径，与 C-11 形成「读缓存 / 写后失效」的完整闭环。

## 证据链总结

12 张图按顺序构成一条完整证据链，对应课件「存缓存 / 读缓存 / 改库更新缓存」三条要求：

```
环境就绪 → 启动 → 首次回源 → 缓存写入(TTL) → 二次命中 → 写库 → 缓存失效 → 读回填 → 单测 → 代码
  └──────────── 要求① 存缓存 ────────────┘  └── 要求② 读缓存 ──┘  └── 要求③ 改库更新缓存 ──┘
```

- **C-03 与 C-05 对比**（有 `SELECT` / 无 `SELECT`）是证明「缓存生效」的最直接证据。
- **C-07**（键被删除）是证明「改库后更新缓存」的核心证据。
- **C-04**（键存在 + TTL=1800）证明「写入缓存服务器并带过期时间」。
