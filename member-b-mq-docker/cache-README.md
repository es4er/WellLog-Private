# 成员 B：缓存机制（Redis 旁路缓存 Cache-Aside）

> 主题：将读多写少的主数据（物料/客户/供应商/单位/分类）从数据库缓存到 Redis，业务模块读缓存、写后失效缓存，降低数据库压力。

## 1. 覆盖的技术点

| 技术点 | 落点 |
| --- | --- |
| 缓存基本思想 | 旁路缓存（Cache-Aside）：先查缓存，命中直接返回；未命中回源数据库并回填 |
| 缓存服务器 | 复用项目已有 Redis 7（`spring-boot-starter-data-redis` + `StringRedisTemplate`）；课件推荐 Memcached，本项目以 Redis 等价落地 |
| 业务模块访问缓存 | `service/impl/MasterDataServiceImpl` 的 `listItems/getItemById/listCustomers/listSuppliers/listUoms/listCategories` |
| 改库后更新缓存 | 写方法（`addItem/updateItem/disableItem/addCustomer/addSupplier`）成功后主动删除对应缓存键 |
| JSON 序列化 | 统一 `CacheService`（`StringRedisTemplate` + `ObjectMapper`），支持单个对象与 `List` 泛型反序列化 |

## 2. 架构（Cache-Aside 读路径）

```
GET /master/item/list
        │
        ▼
MasterDataServiceImpl.listItems()
        │  1. cacheService.getList("cache:md:item:all")   ──命中──> 直接返回
        │  未命中 ↓
        │  2. mdItemMapper.selectList(null)              查询数据库
        │  3. cacheService.set(key, items, 30min)        回填缓存
        ▼
      返回

写路径（以 addItem 为例）
POST /master/item/add
        │  mdItemMapper.insert(item)                      写数据库成功
        ▼
        cacheService.delete("cache:md:item:all")          失效列表缓存，下次读自动回填
```

### 关键设计决策

1. **读多写少才缓存**：主数据（物料/客户/供应商/单位/分类）是前端下拉框高频访问、几乎不变的数据，适合缓存；库存 `InvInventory` 写频繁，不缓存。
2. **写后删缓存（而非更新缓存）**：删除是最简单且不易出错的一致性策略，下次读取自动回填最新值，避免"更新缓存时并发写乱序"。
3. **缓存空列表也回填**：避免缓存穿透（不命中导致每次击穿到数据库），配合 30 分钟 TTL 兜底。
4. **反序列化失败自愈**：`CacheService` 反序列化失败时主动删除脏缓存并返回 null，触发下次回源，保证可用性。
5. **统一 `cache:md:` 前缀 + 命名规范**：`cache:md:{实体}:all`（列表）、`cache:md:item:id:{id}`（单对象），便于运维定位与批量清理。

## 3. 目录结构（本次交付）

```
src/main/java/com/upc/wms/service/cache/CacheService.java        # 新增：通用缓存封装（get/getList/set/delete）
src/main/java/com/upc/wms/service/impl/MasterDataServiceImpl.java # 改造：主数据读写走 Cache-Aside
src/test/java/com/upc/wms/service/cache/CacheServiceTest.java     # 新增：缓存封装单元测试
src/test/java/com/upc/wms/service/impl/MasterDataServiceImplCacheTest.java # 新增：缓存命中/失效单元测试
member-b-mq-docker/                                               # 本文档目录（说明 + 前后对比 + 复现 + 截图）
member-b-mq-docker/cache-images/                                  # 演示截图（C-01 ~ C-12，见 cache-SCREENSHOTS.md）
```

## 4. 快速开始

见 [cache-REPRODUCE.md](cache-REPRODUCE.md) 的完整复现步骤，摘要如下：

```powershell
# 1) 启动中间件（MySQL / Redis）
docker compose -f infra/docker-compose.yml up -d

# 2) 本地运行
./mvnw.cmd spring-boot:run

# 3) 触发主数据查询（第一次回源，之后命中缓存）
#    GET http://localhost:8088/master/item/list
```

## 5. 相关文档

- [cache-CHANGES.md](cache-CHANGES.md) —— 逐文件更改说明
- [cache-BEFORE-AFTER.md](cache-BEFORE-AFTER.md) —— 关键方法前后对比
- [cache-REPRODUCE.md](cache-REPRODUCE.md) —— 复现步骤（含用 `redis-cli` 验证缓存命中与失效）
- [cache-SCREENSHOTS.md](cache-SCREENSHOTS.md) —— 截图清单与证据链
