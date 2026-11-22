# 前后对比（BEFORE / AFTER）

> 只列关键改动点，完整代码见仓库实际文件。

## 1. listItems —— 物料列表

**BEFORE（直接查库，每次请求都打数据库）**
```java
@Override
public List<MdItem> listItems() {
    return mdItemMapper.selectList(null);
}
```

**AFTER（Cache-Aside：先查缓存，未命中回源并回填）**
```java
@Override
public List<MdItem> listItems() {
    List<MdItem> cached = cacheService.getList(CACHE_ITEM_ALL, MdItem.class);
    if (cached != null) {
        return cached;
    }
    List<MdItem> items = mdItemMapper.selectList(null);
    cacheService.set(CACHE_ITEM_ALL, items, CACHE_TTL);
    return items;
}
```

## 2. getItemById —— 物料单对象

**BEFORE**
```java
public MdItem getItemById(Long itemId) {
    return mdItemMapper.selectById(itemId);
}
```

**AFTER**
```java
public MdItem getItemById(Long itemId) {
    String key = CACHE_ITEM_ID + itemId;
    MdItem cached = cacheService.get(key, MdItem.class);
    if (cached != null) {
        return cached;
    }
    MdItem item = mdItemMapper.selectById(itemId);
    if (item != null) {
        cacheService.set(key, item, CACHE_TTL);
    }
    return item;
}
```

## 3. addItem —— 写库后失效缓存

**BEFORE**
```java
public MdItem addItem(MdItem item) {
    if (item.getStatus() == null) {
        item.setStatus("ENABLED");
    }
    mdItemMapper.insert(item);
    return item;
}
```

**AFTER**
```java
public MdItem addItem(MdItem item) {
    if (item.getStatus() == null) {
        item.setStatus("ENABLED");
    }
    mdItemMapper.insert(item);
    cacheService.delete(CACHE_ITEM_ALL); // 数据变更，失效物料列表缓存
    return item;
}
```

## 4. updateItem —— 同时失效列表 + 单对象缓存

**BEFORE**
```java
public MdItem updateItem(MdItem item) {
    mdItemMapper.updateById(item);
    return item;
}
```

**AFTER**
```java
public MdItem updateItem(MdItem item) {
    mdItemMapper.updateById(item);
    cacheService.delete(CACHE_ITEM_ALL);                 // 失效物料列表缓存
    cacheService.delete(CACHE_ITEM_ID + item.getItemId()); // 失效单对象缓存
    return item;
}
```

## 5. disableItem —— 逻辑删除后失效缓存

**BEFORE**
```java
public void disableItem(Long itemId) {
    MdItem item = mdItemMapper.selectById(itemId);
    if (item != null) {
        item.setStatus("DISABLED");
        mdItemMapper.updateById(item);
    }
}
```

**AFTER**
```java
public void disableItem(Long itemId) {
    MdItem item = mdItemMapper.selectById(itemId);
    if (item != null) {
        item.setStatus("DISABLED");
        mdItemMapper.updateById(item);
        cacheService.delete(CACHE_ITEM_ALL);
        cacheService.delete(CACHE_ITEM_ID + itemId);
    }
}
```

## 6. 新增字段与常量（BEFORE 不存在）

```java
/** 缓存服务：主数据读多写少，用 Redis 旁路缓存降低数据库压力 */
private final CacheService cacheService;

/** 主数据缓存默认过期时间（30 分钟） */
private static final Duration CACHE_TTL = Duration.ofMinutes(30);

private static final String CACHE_ITEM_ALL = "cache:md:item:all";
private static final String CACHE_ITEM_ID = "cache:md:item:id:";
private static final String CACHE_CUSTOMER_ALL = "cache:md:customer:all";
private static final String CACHE_SUPPLIER_ALL = "cache:md:supplier:all";
private static final String CACHE_UOM_ALL = "cache:md:uom:all";
private static final String CACHE_CATEGORY_ALL = "cache:md:category:all";
```

## 7. CacheService（BEFORE 仓库中不存在）

`CacheService` 通过 `StringRedisTemplate` 存取 JSON 字符串，`ObjectMapper` 完成序列化/反序列化：

```java
public <T> List<T> getList(String key, Class<T> clazz) {
    String json = stringRedisTemplate.opsForValue().get(key);
    if (json == null) return null;
    try {
        JavaType type = objectMapper.getTypeFactory().constructCollectionType(List.class, clazz);
        return objectMapper.readValue(json, type);
    } catch (Exception e) {
        log.warn("缓存反序列化失败，删除脏缓存 key={}", key, e);
        stringRedisTemplate.delete(key);
        return null;
    }
}
```
