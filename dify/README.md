# WellLog 私有知识问答编排

[welllog-private-knowledge.yml](welllog-private-knowledge.yml) 是面向 Dify 1.19.0 的 Workflow DSL（版本 0.7.0）。WellLog 在服务端完成用户鉴权、资料库权限校验和向量检索，再把当前请求可用的证据交给工作流。工作流按证据生成答案，并返回来源编号供 WellLog 关联原文。

```mermaid
flowchart LR
    A["接收授权检索结果"] --> B["清洗问题与证据"]
    B --> C{"证据可用性判断"}
    C -->|明确且有证据| D["仓储问答意图"]
    D --> E["依据资料生成回答"]
    E --> F["校验答案与引用"]
    C -->|问题不明确或证据不足| G["澄清问题或提示补充资料"]
    F --> H["汇合回答与澄清结果"]
    G --> H
    H --> I["整形 API 响应"]
    I --> J["返回答案和来源编号"]
```

## 导入和发布

1. 启动本地 Dify，并在模型供应商中安装 Ollama 插件。添加 `qwen2.5:3b` 聊天模型，Base URL 使用 Dify 容器能够访问的 Ollama 地址。Docker Desktop 常用 `http://host.docker.internal:11434`。模型节点可切换为工作区已配置的其他聊天模型。
2. 在 Dify 工作室选择「导入 DSL」，上传 [welllog-private-knowledge.yml](welllog-private-knowledge.yml)。检查「依据资料生成回答」节点的模型连接。运行下方示例，观察生成分支和无证据分支的节点执行记录。
3. 发布工作流并在 API 访问页创建应用密钥。将 `DIFY_BASE_URL`（例如 `http://127.0.0.1:18080/v1`）和 `DIFY_API_KEY` 配置在知识服务的运行环境。工作流可用于 Dify 自托管环境。Dify 的运行记录可能保存节点输入和输出，私有资料应使用用户认可的实例与访问范围。

[Dify 1.19.0 发布说明](https://github.com/langgenius/dify/releases/tag/1.19.0) · [Ollama 模型插件](https://marketplace.dify.ai/plugin/langgenius/ollama) · [Dify Workflow API 源码](https://github.com/langgenius/dify/blob/1.19.0/api/controllers/service_api/app/workflow.py)

## 输入与输出

Workflow API 使用 `POST /v1/workflows/run` 和 `response_mode=blocking`。请求中的 `user` 由知识服务生成，资料权限以 WellLog 的服务端校验为准。

| 输入 | 类型 | 含义 |
| --- | --- | --- |
| `question` | 字符串 | 当前问题，长度上限 2,000 字符 |
| `evidence_json` | JSON 数组字符串 | 检索结果，每项包含 `id`、`title`、`locator`、`text`、`score`。编号为 S1–S8，分值范围为 0–1 |

| 输出 | 类型 | 含义 |
| --- | --- | --- |
| `answer` | 字符串 | 中文答复或补充资料提示。回答中的关键事实按 `[S1]` 格式引用 |
| `status` | 字符串 | `answered`、`insufficient_evidence` 或 `needs_clarification` |
| `citation_ids_json` | JSON 数组字符串 | 从答复提取的有效来源编号，按首次出现顺序去重 |

在调试页将 `question` 填为 `库位 Z-07 在什么温度下保存？`，将 `evidence_json` 填为下列合成证据。

```json
[{"id":"S1","title":"合成仓储演示规程","locator":"第 2 节","text":"库位 Z-07 的保存温度为 18 至 22 摄氏度。","score":0.92}]
```

带证据时预期回答包含温度范围和 `[S1]`。将证据改为 `[]` 会走证据不足分支。将问题改为「怎么办？」会提示补充查询对象。工作流校验引用编号和答复格式，关键事实仍可通过来源片段复核。

## 验证命令

在仓库根目录运行以下命令。第一条执行 DSL 中的 Python 节点，用受控的模型返回值验证各分支、引用校验与无证据时跳过模型。第二条调用已发布的真实 Dify Workflow API，并校验三个实际返回结果。

```powershell
uv run --with PyYAML python dify/verify_workflow.py
python dify/verify_workflow.py --published
```
