# 角色资料库

每个角色的「资料与知识 → 资料库」提供公共资料、岗位资料、个人资料，以及知识问答。
管理员演示入口保留 `demoRole`；页面默认展示对应岗位，但服务器只信任真实登录身份。

## 范围与权限

- 公共资料：所有启用账号可读，仅系统管理员维护。兼容原 API 的 `library=system`。
- 岗位资料：`library=role`，按实际角色授权，管理员可选择和维护六种岗位。
- 个人资料：`library=personal`，仅实际所属账号可读写；管理员也不能读取他人的个人资料。
- 问答的 `library=all` 包含公共资料、选定且获授权的岗位资料、本人个人资料。

## API 约定

沿用 `/api/knowledge` 和 JWT。Spring 根据数据库中的实际角色生成内部 `X-Knowledge-Roles`，不接受浏览器伪造身份。

- `GET /settings` 增加 `roleCodes`、`availableRoleCodes`、`canManageRoleDocuments`。
- `GET /documents?library=all&roleCode=INVENTORY`：可选岗位筛选；越权岗位返回 403。
- `POST /documents`：表单包含 file、library；岗位资料必须带 `roleCode`。
- `POST /chat`：沿用 question、library、history，增加可选 `roleCode`；检索执行同样的岗位过滤。
- 文件返回增加 `roleCode`，岗位文件的 library 为 role。下载、更新、删除、索引重试按文件所属范围验证权限。

角色码为 ADMIN、PMC、WAREHOUSE、QUALITY、INVENTORY、WORKER。无权限文件下载返回 404，避免暴露文件存在性。

数据库通过新增 role_code 列兼容迁移：既有系统共享资料归为公共资料，既有个人文件、版本和向量索引不变。
资料分类说明和示例是界面提示，不自动创建虚构业务文件。

## Neo4j 知识图谱

`GET /api/knowledge/graph` 使用同一 JWT 与资料授权。参数 `library`（默认 all）、`roleCode` 与资料列表一致；`q` 是最多 100 字符的普通关键词，`documentId` 可限制某一份授权资料。`limit` 为 20–300（默认 160），限制展示节点数，超出时 `truncated=true`。

响应包含 `nodes`、`edges`、`sources`、`documents`、`stats`、`status`（ready / syncing）及 `lastSyncedAt`。边的 `sourceIds` 引用顶层 `sources`，其包含 documentId、fileName、version、location、excerpt，可通过已有下载接口核对原文。`stats` 只统计本次授权范围；不会返回其他账号个人资料的实体、关系、来源或数量。关键词搜索返回匹配节点及两跳内相邻节点。

图谱是当前生效资料的 Neo4j 投影。后台周期同步既有资料及上传、替换、删除；新版本图谱尚未就绪时不返回旧版本，响应状态为 syncing。每次读取依据 SQLite 中当前授权与生效版本筛选，返回前再次检查来源；资料正被更新时返回 409，刷新后重试。Neo4j 未配置或不可连接时返回 503，现有资料管理与问答仍可独立使用。

抽取使用可解释的术语识别及 Markdown 记录字段规则：文档涉及的业务概念、物料 / 批次 / 库位 / 单据标识，以及表格明确表达的库存数量、冻结原因、追溯关系。共同出现只标为“提及”，不推断因果；每条业务关系保留原文片段与版本。浏览器不连接 Neo4j，不接收数据库密码或执行任意 Cypher。
