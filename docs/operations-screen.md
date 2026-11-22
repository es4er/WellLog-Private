# 仓储运营大屏

## 入口与用途

在库存管理员的「数据分析」下提供「仓储运营大屏」，路由为 `/operations-screen`。
默认在正常工作区打开，保留左侧导航和顶部页签；仅点击「进入全屏」时隐藏工作区布局，退出后恢复。
业务角色仅库存管理员（INVENTORY）可查看。系统管理员可在「全角色演示中心 → 库存管理员 → 仓储运营大屏」中预览。
管理员预览地址为 `/operations-screen?demoRole=inventory`；其他演示角色或不带库存预览上下文时不开放。
侧栏、前端路由、HTTP 接口和 WebSocket 均执行相同限制；PMC、仓管员、质检员及生产工人不能通过伪造演示参数访问。
适合仓库现场电视、管理人员巡视与课堂展示，业务操作仍在原有页面完成。

大屏使用 Vue 3、ECharts、原生 SVG 库区地图和 Spring WebSocket。
地图由真实库区和库位生成，是布局示意，不是地理坐标或现场测绘图。
顶部提供日间 / 夜间配色切换；日间沿用系统的白底与绿色，夜间适合大屏展示。
图表与地图同步换色，选择保存在本机 `wms.operations-screen.theme`，刷新后保留。
页面标题字体、内容字体、工作区留白、细边框和圆角与「库位地图」对齐；四个指标卡采用约 78px 高的紧凑布局。
侧栏仅保留库存管理员分组中的入口，管理员可从对应的库存管理员演示分组进入，不提供重复的全局快捷入口。
库区地图支持拖动平移、以鼠标位置为中心的滚轮缩放（50%～300%），也可使用地图右上方的加减按钮。
「复位」或双击地图恢复初始视角；拖动不会触发库区选择，实时数据更新保留视角，切换仓库时恢复总览。
键盘聚焦地图后可使用方向键平移、加减键缩放、Home / 0 复位，库区仍可用 Enter / 空格选择。

## 数据口径

- 在库物料：`inv_inventory.onhand_qty > 0` 的去重物料数。
- 在库记录：上述库存记录数，不将不同计量单位的数量相加。
- 库位占用率：启用库区中有库存的可用库位数 / 未停用库位数；冻结库位单独提示。
- 未入库收货：收货状态不是 STORED / CANCELLED / CANCELED。
- 未完成出库：出库状态不是 COMPLETED / SHIPPED / CANCELLED / CANCELED。
- 待检任务：检验状态不是 CLOSED；通过收货单归属仓库。
- 库存预警：`alert_status = OPEN`，展示真实待处理记录。
- 出入库趋势：按操作日期统计 INBOUND / OUTBOUND 流水笔数，不混合不同物料的计量单位。
- 物料活跃度：选定周期内各物料的流水笔数。
- 最新动态：真实最新库存流水。空数据明确展示为空，不生成随机演示数值。

默认时间范围「最近业务 7 日」以数据库最后一笔流水为周期末日；历史周期在界面明确标注。
也可切换「近 7 天」「近 30 天」，按北京时间计算。实时库存、预警与队列不受趋势周期影响。

## HTTP 契约

`GET /api/operations-screen/snapshot?warehouseId=1&range=latest`

使用库存管理员已有的 `Authorization: Bearer <token>`。`warehouseId` 可省略；`range` 为 latest / 7d / 30d。
管理员预览时额外传入 `demoRole=inventory`，后端同时校验实际 ADMIN 角色；该参数本身不授予权限。
返回现有 Result 包装：`{code:200,message:"success",data:{...}}`。
data 包含 generatedAt、warehouseId、warehouseName、range、period、warehouses、summary、trend、zones、workQueue、alerts、movements、topItems。
未知仓库返回业务码 404，非法筛选为 400，无权限为 403，无登录沿用 702。

## WebSocket 契约

连接 `/ws/operations-screen`；握手不携带 URL token。
首条消息须在 5 秒内发送：

```json
{"type":"authenticate","token":"<已有登录令牌>","warehouseId":null,"range":"latest"}
```

管理员库存预览须在认证消息中额外携带 `"demoRole":"inventory"`；后续推送持续校验真实角色及该预览上下文。

鉴权通过后先返回 `{type:"authenticated",refreshInterval:5000}`，再推送：

```json
{"type":"snapshot","sequence":1,"data":{"generatedAt":"..."}}
```

服务端每 5 秒重新读取真实数据并推送。相同筛选的订阅在同轮复用快照。
筛选修改发送 `{type:"subscribe",warehouseId:1,range:"7d"}`，不用重建连接。
`{type:"ping"}` 返回 `{type:"pong"}`。错误消息为 `{type:"error",code:403,message:"..."}`。
鉴权前不返回业务数据；令牌过期、撤销或账号权限变化会关闭订阅。
前端自动重连并显示连接状态；断线期间保留上一份数据并明确标示。

## 验证

后端权限测试覆盖库存管理员放行、其他五种角色拒绝、停用账号拒绝；筛选校验、零分母、WebSocket 未认证与失效会话使用单元测试验证。
本地 Postman 集合验证真实接口；Node WebSocket 客户端验证持续推送和未认证连接关闭。
前端构建并在浏览器检查图表、地图选择、筛选和全屏入口。
