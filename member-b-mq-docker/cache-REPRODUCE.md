# 复现步骤（REPRODUCE）

## 前置条件

- JDK 17、Maven 3.9+（或使用仓库自带 `mvnw.cmd`）
- Docker Desktop（用于 MySQL / Redis）
- 端口：8088（应用）、3306（MySQL）、6379（Redis）

## 步骤 1：准备中间件

```powershell
docker compose -f infra/docker-compose.yml up -d
docker compose -f infra/docker-compose.yml ps   # 确认 mysql、redis 容器 healthy
```

## 步骤 2：启动应用

```powershell
$env:DB_PASSWORD="<你设置的密码>"
./mvnw.cmd spring-boot:run
# 看到 Started WmsApplication 即启动成功
```

## 步骤 3：验证缓存命中（Cache-Aside 读路径）

以物料列表为例，第一次请求回源数据库并写缓存，第二次命中缓存：

```powershell
# 登录拿 token（演示账号 welllog-demo / welllog-demo-only）
$login = Invoke-RestMethod -Method Post -Uri "http://localhost:8088/user/login" `
  -ContentType "application/json" `
  -Body '{"userCode":"welllog-demo","password":"welllog-demo-only"}'
$token = $login.data.token

# 第一次：回源数据库，写入缓存
Invoke-RestMethod -Method Get -Uri "http://localhost:8088/master/item/list" `
  -Headers @{ Authorization = "Bearer $token" }

# 查看 Redis 缓存键已生成
docker exec -it welllog-redis redis-cli KEYS "cache:md:*"
# 预期：返回 cache:md:item:all 等键，TTL 约 30 分钟
docker exec -it welllog-redis redis-cli TTL "cache:md:item:all"

# 第二次：命中缓存，不再查询数据库（可在应用侧打开 SQL 日志对比，第二次无 select 语句）
Invoke-RestMethod -Method Get -Uri "http://localhost:8088/master/item/list" `
  -Headers @{ Authorization = "Bearer $token" }
```

> 对比 SQL：临时在 `application.yaml` 的 `mybatis-plus.configuration` 打开
> `log-impl: org.apache.ibatis.logging.stdout.StdOutImpl`，观察第一次有 `SELECT`、第二次无。

## 步骤 4：验证写库后失效缓存（Cache-Aside 写路径）

```powershell
# 新增物料（写库成功后失效 cache:md:item:all）
$item = '{"itemCode":"CACHE-001","itemName":"缓存演示物料","itemType":"RAW"}'
Invoke-RestMethod -Method Post -Uri "http://localhost:8088/master/item/add" `
  -ContentType "application/json" `
  -Headers @{ Authorization = "Bearer $token" } `
  -Body $item

# 立即查看：列表缓存已被删除
docker exec -it welllog-redis redis-cli KEYS "cache:md:item:all"
# 预期：返回空（该键已被 delete）

# 再次查询列表：重新回源数据库（包含新物料），并重新回填缓存
Invoke-RestMethod -Method Get -Uri "http://localhost:8088/master/item/list" `
  -Headers @{ Authorization = "Bearer $token" }
```

## 步骤 5：验证单元测试

```powershell
./mvnw.cmd test "-Dtest=CacheServiceTest,MasterDataServiceImplCacheTest"
# 预期：Tests run: 13, Failures: 0, Errors: 0
```
