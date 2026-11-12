# WellLog 私有资料库与 RAG 问答

任务二提供个人资料库、系统资料库和基于授权资料的问答。个人资料仅由所属账号访问。系统资料由管理员上传和管理，已启用的 WellLog 账号可阅读。服务端用登录身份决定范围，问答与下载使用相同的访问规则。

| 课件要求 | 实现与验收 |
| --- | --- |
| 本地模型或模型 API | Ollama 提供 BGE-M3 向量化和 Qwen2.5 生成。配置 Dify 后由发布的工作流生成回答。 |
| 隔离的私有资料库 | 个人和系统资料分范围检索。不同个人账号互相无法列出、下载、更新或删除资料。 |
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
| `KNOWLEDGE_HTTP_TIMEOUT` / `OLLAMA_KEEP_ALIVE` | 模型调用默认超时 90 秒。默认在调用结束后卸载模型，可按本机显存设置保留时间。 |

[Ollama 向量接口](https://docs.ollama.com/api/embed) · [Ollama 对话接口](https://docs.ollama.com/api/chat)

## 演示步骤

1. 上传 [出库复核规程](examples/outbound-review.md)，等状态变为「可检索」。
2. 选择对应资料范围，问「库位 Z-07 的环境温度要求是什么？」。打开来源卡片，查看原文摘录和版本，下载原文件核对。
3. 用新文件替换，观察索引状态与生效版本。待新版本就绪后再提问，核对答案和来源版本更新。
4. 删除资料后再次提问，验证旧资料退出检索。若无其他有效证据，页面会提示依据不足。
5. 用第二个账号检查个人资料不可见。管理员可将获准共享的资料放入系统资料库。

索引任务以单服务进程运行。资料内容、索引和模型密钥应保存在私有数据目录与运行环境中。文本 PDF 支持页码定位，扫描件需先转成带文本层的文件。
