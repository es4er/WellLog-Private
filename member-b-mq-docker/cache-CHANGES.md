# 更改说明（CHANGES）

本次改动把主数据查询从「纯数据库直查」扩展为「Redis 旁路缓存（Cache-Aside）+ 写后失效」。

## 1. 新增 `service/cache/CacheService.java`

基于 `StringRedisTemplate` + `ObjectMapper` 的通用缓存封装，职责：

| 方法 | 职责 |
| --- | --- |
| `<T> T get(key, Class<T>)` | 读单个对象；未命中返回 null，反序列化失败删除脏缓存并返回 null |
| `<T> List<T> getList(key, Class<T>)` | 读 List 集合（用 `TypeFactory` 构造集合类型，解决泛型擦除） |
| `set(key, value, Duration ttl)` | 写缓存（JSON 序列化 + TTL）；序列化失败仅告警、不阻断业务 |
| `delete(key)` | 删除缓存（写库成功后失效对应键） |

设计要点：

- 直接用 `StringRedisTemplate` 存 JSON 字符串，避开 `RedisConfig` 里 `Jackson2JsonRedisSerializer` 默认类型信息带来的反序列化不确定性，序列化行为完全由 `CacheService` 自持。
- 读写失败都不向上抛异常：缓存是「加速器」，故障时降级为直查数据库，不影响业务正确性。

## 2. 改造 `service/impl/MasterDataServiceImpl.java`

注入 `CacheService`，为以下读方法套用 Cache-Aside：

| 方法 | 缓存键 | 说明 |
| --- | --- | --- |
| `listItems()` | `cache:md:item:all` | 物料列表 |
| `getItemById(Long)` | `cache:md:item:id:{id}` | 物料单对象 |
| `listCustomers()` | `cache:md:customer:all` | 客户列表 |
| `listSuppliers()` | `cache:md:supplier:all` | 供应商列表 |
| `listUoms()` | `cache:md:uom:all` | 计量单位列表 |
| `listCategories()` | `cache:md:category:all` | 物料分类列表 |

写方法在数据库写入成功后删除对应缓存键：

| 方法 | 失效的缓存键 |
| --- | --- |
| `addItem(item)` | `cache:md:item:all` |
| `updateItem(item)` | `cache:md:item:all`、`cache:md:item:id:{itemId}` |
| `disableItem(itemId)` | `cache:md:item:all`、`cache:md:item:id:{itemId}` |
| `addCustomer(customer)` | `cache:md:customer:all` |
| `addSupplier(supplier)` | `cache:md:supplier:all` |

统一缓存过期时间 `CACHE_TTL = 30 分钟`，作为 TTL 兜底（即便漏删，30 分钟后也会自动回源）。

## 3. 新增测试

| 测试类 | 覆盖点 |
| --- | --- |
| `service/cache/CacheServiceTest` | 未命中返回 null、对象/List 反序列化、脏缓存删除、序列化写缓存、序列化失败降级、删除委托 |
| `service/impl/MasterDataServiceImplCacheTest` | 列表缓存未命中回源+回填、命中跳过数据库、单对象命中跳过数据库、add/update/disable 失效对应缓存键 |

## 4. 为什么不缓存库存（InvInventory）

库存读写都很频繁，缓存一致性维护成本远高于收益（每次出入库/冻结/调整都要失效，几乎退化成直查）；而主数据「读多写少」是旁路缓存的典型适用场景，因此本次只对主数据落地缓存。

## 5. 为什么用 Redis 而非课件的 Memcached

课件将 Memcached 列为「推荐工具」而非强制要求。本项目第二阶段起已内置 Redis 7（登录会话、MQ 幂等去重均使用 Redis），为「缓存高频数据、业务读缓存、改库后更新缓存」三条需求落地时复用现有 Redis 即可，无需新增中间件与客户端依赖；Memcached 的 `set/get/delete` 在 Redis 中一一对应，实现等价。
