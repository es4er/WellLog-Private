# WellLog 角色资料库与 RAG 问答

资料库提供公共资料、岗位资料、个人资料，以及基于授权资料的问答。公共资料供各岗位共享；岗位资料按真实角色授权；个人资料仅所属账号可见。管理员维护公共和岗位资料，也不能读取他人的个人资料。列表、下载、变更和问答检索使用相同的访问规则。

入口在各角色菜单的「资料与知识 → 资料库」。管理员演示中心的各岗位也有独立入口，页面展示对应岗位的资料类型和操作权限。分类说明不会自动生成业务文件。
API 与数据兼容规则见 [角色资料库接口](../docs/knowledge-libraries.md)。

资料库的「知识图谱」页签通过 Neo4j 展示业务概念、物料、批次、库位、单据及明确记录的关系。支持节点拖动、画布缩放 / 平移、关键词搜索、资料范围与文件筛选；点击节点或关系可查看原文、版本并下载来源文件。图谱读取始终沿用资料授权，包含个人资料的关系也仅所属账号可见。

在 `infra/.env` 中配置至少 8 字符的 `NEO4J_PASSWORD`，启动 `docker compose --env-file infra/.env -f infra/docker-compose.yml up -d neo4j`。容器使用 Neo4j 5.26 Community，数据保存在独立卷中，仅本机开放 7474 / 7687。资料服务环境设置 `NEO4J_URI=bolt://127.0.0.1:7687`、`NEO4J_USERNAME=neo4j`、相同的 `NEO4J_PASSWORD` 和 `NEO4J_DATABASE=neo4j` 后启动。

后台每 10 秒同步生效资料；原文共同出现只表示“提及”，业务关系仅来自可核对的标识和记录字段，不自由推测因果。新版本尚未构图时隐藏旧版图谱，删除资料立即退出授权读取，后台随后清理 Neo4j 中的投影。Neo4j 暂不可用时显示重试状态，资料管理和 RAG 可独立运行。

| 课件要求 | 实现与验收 |
| --- | --- |
| 本地模型或模型 API | Ollama 提供 BGE-M3 向量化和 Qwen2.5 生成。配置 Dify 后由发布的工作流生成回答。 |
| 隔离的资料范围 | 公共、岗位与个人资料分范围检索。不同岗位不能越权读取岗位资料，不同账号不能互读个人资料。 |
| 多类型文件管理 | PDF（含文本层）、DOCX、TXT、Markdown 支持上传、下载、替换版本和删除。单文件上限 10 MB。 |
| 自动更新向量索引 | 上传或替换即创建持久化任务，界面显示待索引、索引中、可检索或失败。新版本就绪后才切换，删除后退出检索。 |
| 对话问答 | 问答可选资料范围并追问。答案附文件、版本、页码或段落和可下载原文。证据不足时提示补充资料。 |
| Dify 编排 | 导入十节点工作流，演示证据门控、仓储意图路由、生成、引用校验和澄清分支。详见 [Dify 工作流](../dify/README.md)。 |

## 本地运行

先按 [共享开发环境](../infra/README.md) 启动 WellLog 的数据库、Redis 和其他依赖，并准备 Spring Boot 连接参数。安装 [Ollama](https://ollama.com/download) 并启动后执行：

```powershell
ollama pull bge-m3
ollama pull qwen2.5:3b
```

在资料服务终端设置一个至少 32 字符的随机服务密钥。Spring Boot 与资料服务使用同一个值。以下命令从仓库根目录运行：

```powershell
$env:KNOWLEDGE_SERVICE_KEY = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
Set-Location knowledge-service
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn main:create_app --factory --host 127.0.0.1 --port 8092
```

在 Spring Boot 终端设置相同的 `KNOWLEDGE_SERVICE_KEY`。资料服务默认地址为 `http://127.0.0.1:8092`，可用 `KNOWLEDGE_SERVICE_URL` 修改。用 `.\mvnw.cmd spring-boot:run` 启动后端，前端按仓库说明运行 `npm install` 和 `npm run dev`。登录后在侧栏打开「资料库」。

| 资料服务变量 | 用途 |
| --- | --- |
| `KNOWLEDGE_DB_PATH` | 私有 SQLite + sqlite-vec 向量库路径，默认 `knowledge-service/data/knowledge.sqlite3`。服务进程需有读写权限。 |
| `OLLAMA_BASE_URL` | 本地模型接口，默认 `http://127.0.0.1:11434`。 |
| `OLLAMA_EMBED_MODEL` / `OLLAMA_CHAT_MODEL` | 默认分别为 `bge-m3` 和 `qwen2.5:3b`。换向量模型时使用新的数据库或重新上传资料构建索引。 |
| `DIFY_BASE_URL` / `DIFY_API_KEY` | 两项同时配置后切换至 Dify Workflow 生成。授权检索和 BGE-M3 索引仍在 WellLog 内执行。 |
| `KNOWLEDGE_HTTP_TIMEOUT` / `OLLAMA_KEEP_ALIVE` | 模型调用默认超时 90 秒。模型默认保留 10 分钟，连续问答复用已加载模型；显存紧张时可设为 `0`，调用结束即卸载。 |

资料服务启动后会在后台预热本地向量模型和回答模型，预热失败不影响服务启动，后续请求仍可重试加载。配置 `OLLAMA_KEEP_ALIVE=0` 时跳过预热；Dify 模式只预热本地向量模型。
问题向量按账号在内存中缓存 10 分钟，最多保留 128 项；不会缓存答案和原文。每次问答仍重新按当前权限检索生效资料，并在生成后再次检查来源版本，因此替换、删除及权限变更继续生效。

[Ollama 向量接口](https://docs.ollama.com/api/embed) · [Ollama 对话接口](https://docs.ollama.com/api/chat)

## 演示步骤

1. 上传 [出库复核规程](examples/outbound-review.md)，等状态变为「可检索」。
2. 选择对应资料范围，问「库位 Z-07 的环境温度要求是什么？」。打开来源卡片，查看原文摘录和版本，下载原文件核对。
3. 用新文件替换，观察索引状态与生效版本。待新版本就绪后再提问，核对答案和来源版本更新。
4. 删除资料后再次提问，验证旧资料退出检索。若无其他有效证据，页面会提示依据不足。
5. 用第二个账号检查个人资料不可见。管理员可将获准共享的资料放入公共资料，或选择具体岗位后上传岗位资料。
6. 库存管理员查看盘点资料，仓管员查看出入库资料，质检员查看检验标准。尝试修改 roleCode 不能越过真实账号的岗位授权。

索引任务以单服务进程运行。资料内容、索引和模型密钥应保存在私有数据目录与运行环境中。文本 PDF 支持页码定位，扫描件需先转成带文本层的文件。
