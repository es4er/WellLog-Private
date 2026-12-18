# 组员三：工作台 Dify 编排交付

更新：2026-12-06。此目录的 7 份 DSL 对应总协调与六个业务专家。

## 当前交付边界

| 内容 | 当前状态 | 验收入口 |
| --- | --- | --- |
| 总协调 + 六专家 DSL | 已编写，可导入 | 本目录 `00` 至 `06` 文件 |
| Dify 云端保存 | 2026-11-29 的记录为 5 个未发布应用 | `import-status.json` 中的编辑链接；本轮未重新核查云端 |
| 出库、任务独立应用 | 本地草稿；上次因云端 5/5 应用额度未导入 | 两个分支均已包含在总协调，不需要为了展示而升级套餐 |
| WellLog 工作流查看页 | 已实现 | 登录 → 工作台 → 查看 Dify 工作流编排；管理员侧栏也有入口 |
| 节点与上下游、模型提示词、代码配置 | 已实现 | 选择流程、点击节点、查看节点配置 |
| 单份 / 全部 DSL 下载 | 已实现 | 查看页下载按钮 |
| 证据预览 | 已实现，需 Java 与 MySQL 正常启动 | 页面下方“预览授权证据”；不调用 Dify 或旧 PMC 建议模型 |
| Dify API 适配、结果与引用展示 | 代码已实现，默认关闭 | `/agent/dify/run`；总协调统一调用入口 |
| 真实 Dify 执行与发布 | 未进行 | 保持此前“先写流程、不运行”的要求 |
| 节点实时执行动画、运行历史查询 | 未实现 | 查看器只展示定义；实际调用后只显示本次最终回执，不伪造节点日志 |
| Function Calling 自主 Agent 调度 | 未实现 | 当前是规则路由 + 内联 LLM 专家分支，不应在报告中称为自主 Agent 调度 |

本次工作只覆盖工作台 Dify 编排、展示和接入准备。原私有资料库的 RAG/图谱模块保持独立；这里的业务流程不代表 GraphRAG 问答已经完成。

## 前端怎么验收

1. 启动 `frontend-ai-workbench`（`npm run dev`），登录后打开 `/dify-workflows`。
2. 协作总览应为 7 个节点、6 条业务分工连线。左侧是 7 份流程。
3. 打开总协调，应显示 46 个 DSL 节点、57 条连线；任一专家是 9 个节点、9 条连线。
4. 点击专家的“专家分析”节点，检查模型与完整系统提示词；点击“证据分流”节点检查 IF 条件；点击引用校验节点检查 Python 配置。总览是分工示意，实际 DSL 才是执行结构。
5. 初始以可读缩放显示专家节点；通过滚动、放大/缩小和“适应画布”查看长流程。窄屏时详情区移到画布下面。
6. 搜索专家名，检查筛选和无结果状态。下载 DSL 后可在 Dify 页面导入或编辑。
7. 后端离线时仍可查看、搜索和下载流程；联调区应提示连接失败且禁用预览。默认不应出现运行按钮。
8. 后端启动后以不同岗位预览证据；管理员的演示角色切换不改变服务器判断的实际授权。

## 证据权限与接口

| 专家 | 可读岗位 | 业务来源 | 处理方式 |
| --- | --- | --- | --- |
| 订单计划 | ADMIN / PMC | PMC 工作台服务 | 专用 `getEvidenceOverview()`，跳过异常 AI 建议及无关汇总 |
| 收货入库 | ADMIN / WAREHOUSE | `/inbound/pending` 对应服务 | 仅读取待入库单 |
| 质量检测 | ADMIN / QUALITY | `/quality/workbench` 对应服务 | 选定的任务、计数和质量汇总字段 |
| 库存预警 | ADMIN / INVENTORY | `/inventory/alerts` 对应服务 | 只读已登记预警，不触发安全库存检查 |
| 领料出库 | ADMIN / WAREHOUSE | `/outbound/pending` 对应服务 | 仅读取待出库单 |
| 任务追踪 | ADMIN | `/agent/task/list` 对应服务 | 去掉操作人、错误详情等非必要字段 |

所有新接口沿用 JWT 会话过滤器，使用服务器 `userId` 属性和数据库角色。客户端传入角色、用户 ID、证据内容均不会授予权限。WORKER 当前无独立证据源，只可查看流程定义。

接口：

- `GET /agent/dify/settings`：返回启用状态、是否配置密钥、当前账号可用专家；不返回密钥。
- `POST /agent/dify/prepare`：`{"workflow":"supervisor","question":"综合分析当前业务"}`，也可选择 `plan/inbound/quality/inventory/outbound/task`。
- `POST /agent/dify/run`：`{"workflow":"supervisor","question":"综合分析当前业务"}`；每次重新读取权限和事实，默认返回 409，不会调用外部服务。

每个来源最多 20 个外层条目，嵌套列表最多 8 项，单字段最多 240 字，并限制总输入大小。页面会显示总条目、采用条目和截断状态；条目数不是业务明细总数。来源失败返回 `unavailable`，错误文本不作为证据。没有记录不能证明没有风险。后端权限按岗位隔离，尚未增加组织、仓库或租户级的数据范围规则。

引用编号只对本次证据快照有效。后端会校验回答引用与返回编号一致且全部存在；这不等于事实语义已经被自动验证。模型回答以文本显示，保留换行及引用，生成内容中的 HTML 不会作为页面代码执行。当前引用和结果只保留在页面内存；刷新后清除。需要审计持久化时，应另外设计用户归属、保存期限和敏感信息处理。

## 后续真实联调配置（本轮未启用）

工作台使用独立变量，不能替换 Python 资料库的 `DIFY_API_KEY`：

```dotenv
WMS_DIFY_WORKBENCH_ENABLED=false
WMS_DIFY_WORKBENCH_BASE_URL=https://api.dify.ai/v1
WMS_DIFY_WORKBENCH_API_KEY=
```

只有决定开始真实联调后，才发布总协调、在服务端配置该应用密钥并把 `ENABLED` 改为 `true`。不要放入 `VITE_*`、DSL、截图或 Git。应用密钥须属于接受 `question`、`evidence_json` 并输出 `answer`、`status`、`citation_ids_json` 的**总协调**。独立专家应用不走这个运行入口。

Maven Wrapper 不会自动读取仓库 `.env`。通过 Maven 启动时，在同一个 Java 终端设置环境变量，再运行 `.\mvnw.cmd spring-boot:run`。如果使用 `java -jar target/app.jar`，应先重新打包，并把变量设置到该启动进程。组员电脑的 MySQL `DB_PASSWORD` 必须在组员自己的环境配置，本次没有改动数据库账号。

适配使用后端 HTTPS 调用 Dify 的 `POST /workflows/run`；Dify 云端无需连接本机 `8088`。本机自托管开发可用 loopback HTTP，远程服务须 HTTPS。运行会把已授权、筛选后的业务证据送至配置的 Dify 实例，真实联调前需确认采用的实例适合这些数据。

当前是 blocking 最终结果模式：连接超时 5 秒、读取超时 100 秒，不自动重试；超时后上游可能仍在执行。查看器不会将超时说成“已取消”。六专家长任务仍需实际测量，必要时后续升级为 SSE 流式状态和恢复查询。

API 契约参考：[Dify Run Workflow](https://docs.dify.ai/en/api-reference/workflow-runs/run-workflow)、[服务端密钥说明](https://docs.dify.ai/en/api-reference/guides/get-started)。

## 构建与维护

DSL 是定义来源，查看页的数据和下载文件通过以下命令同步：

```powershell
python dify/workbench-drafts/export_catalog.py
```

需要 Python 的 PyYAML。该命令只检查结构与 Python 语法、复制文件和生成 JSON/ZIP；不会执行任何工作流节点或模型。不要手工修改生成的 `frontend-ai-workbench/public/dify-workflows/catalog.json`。Dify 云端编辑后，需要导出对应 DSL 到此目录再同步；网页编辑不会自动回写 Git。

本地校验：

```powershell
.\mvnw.cmd -q "-Dtest=WorkbenchEvidenceServiceTest,DifyWorkbenchClientTest,DifyWorkbenchControllerTest,PmcEvidenceOverviewTest" test
cd frontend-ai-workbench
npm run build
```

HTTP 验证沿用仓库的 JDK `HttpServer` 测试夹具，绑定随机 loopback 端口，不需要真实密钥、数据库或模型。本机未安装 Postman CLI，没有查询外部 mock 所有者，也没有创建、上传或部署 Postman simulation。夹具依据上面的官方返回契约构造，只证明客户端在这些响应条件下的行为；不是 Dify 实机运行证据。

已覆盖：关闭状态不发请求、无证据不发请求、真实 HTTP 序列化、用户标识去标识化、错误/不存在引用、429 不重试、畸形或超限响应、岗位越权、账号停用、字段筛选与截断、PMC 预览不触发旧 AI 建议。真实云端超时、模型能力、额度、数据库实时查询性能仍需联调验收。

2026-12-06 验证记录：上述四个测试类共 17 项测试通过；前端生产构建通过（仍有既有大资源包提示）；浏览器确认了总览、流程切换、节点配置、搜索、宽窄屏布局和离线提示。通过页面实际下载 `06-task-expert.yml`，SHA-256 与仓库文件一致。检查时 Java 8088 服务未启动，因此没有声称真实业务证据预览或云端调用已经验收。

## 报告截图清单

| 图 | 截取内容 | 可以证明什么 |
| --- | --- | --- |
| 1 | WellLog 协作总览：左侧目录、中间六专家、右侧关系 | 工作台编排入口与岗位业务划分 |
| 2 | 总协调实际 DSL，适应画布后显示 46/57 | 总协调分流、并行分支与汇合结构 |
| 3 | 任一专家的“证据分流”节点与条件配置 | 证据不足时的分支设计 |
| 4 | 专家分析节点的提示词配置 | 业务适配、引用约束与事实边界 |
| 5 | 引用校验节点代码 | 引用编号和结果格式校验的设计 |
| 6 | 真实账号的证据预览与来源表 | Java 授权和业务查询；须后端启动后再截 |
| 7 | 仓管账号访问任务追踪的无权限状态 | 岗位隔离；须真实仓管账号，不能用管理员演示角色替代 |
| 8 | Dify 网页对应应用的草稿画布 | Dify 页面编排保存；与本项目查看器区分 |
| 9 | 后续已发布应用的实际回执、来源展开、Dify 运行日志 | 只有完成真实运行后才能证明端到端调用 |

现在可以完成 1–5、8 的设计展示。6–7 依赖各自账号和数据库环境。9 尚未进行，不能用草稿截图或模拟测试冒充运行成功截图。
