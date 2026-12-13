# 02 GraphRAG 整体架构与数据流

## 1. 系统模块关系

| 模块 | 目录/入口 | 职责 |
|---|---|---|
| Vue 前端 | `frontend-ai-workbench/src` | 资料库、知识问答、图谱展示、节点提问 |
| Spring Boot | `src/main/java/com/upc/wms` | JWT 登录、用户/角色、转发 `/api/knowledge/*` |
| Python 知识服务 | `knowledge-service/main.py` | 文档上传、解析、索引、RAG、图谱查询 |
| SQLite | `knowledge-service/data/knowledge.sqlite3` | 文档、版本、Chunk、向量、图谱删除任务 |
| Neo4j | `WellLogDocument/Entity/Chunk/Fact` | 图谱投影 |
| Ollama | `models.py` | Embedding 与 Chat 模型 |
| MySQL | `wms_db` | WMS 用户、角色、权限与业务数据 |

```mermaid
flowchart LR
  Vue[Vue 前端] -->|JWT + /api/knowledge| Spring[Spring Boot]
  Spring -->|X-Knowledge-Key/User/Roles| Py[Python FastAPI]
  Py --> SQLite[(SQLite 文档/Chunk/向量)]
  Py --> Neo4j[(Neo4j 图谱)]
  Py --> Ollama[Ollama Embedding/Chat]
  Spring --> MySQL[(MySQL 用户/角色/权限)]
```

## 2. 用户问题从前端到后端的调用链

```mermaid
sequenceDiagram
  participant U as 用户
  participant V as KnowledgePage.vue
  participant A as knowledge.js
  participant S as KnowledgeController
  participant P as main.py /chat
  participant E as KnowledgeEngine
  participant G as KnowledgeGraph
  participant N as Neo4j
  participant M as Ollama

  U->>V: 输入问题、选择 vector/graph/hybrid
  V->>A: ask({question, library, roleCode, history, retrievalMode, graphContext})
  A->>S: POST /api/knowledge/chat
  S->>P: POST /chat + 身份头
  alt retrievalMode=vector
    P->>E: chat()
    E->>E: search() 向量检索
    E->>M: embed(question)
    E->>M: answer(evidence)
  else retrievalMode=graph
    P->>G: query(identity, library, roleCode, question, hops=2)
    G->>N: snapshot(authorized docs)
    P->>M: answer_from_graph()
  else retrievalMode=hybrid
    P->>E: answer_from_hybrid()
    E->>E: search()
    P->>G: query()
    E->>M: answer(fused evidence)
  end
  P-->>S: answer/status/citations/graphRefs
  S-->>V: JSON
  V-->>U: 回答 + 来源卡片 + 关系路径入口
```

## 3. 资料入库流程

```mermaid
flowchart TD
  A[上传文件] --> B[Spring 转发 multipart]
  B --> C[main.py /documents]
  C --> D[validate_file]
  D --> E[KnowledgeStore.submit]
  E --> F[(versions.original BLOB)]
  C --> G[engine.enqueue]
  G --> H[KnowledgeEngine.index]
  H --> I[documents.extract_chunks]
  I --> J[PDF/DOCX/TXT/MD 解析]
  J --> K[Chunk + location]
  K --> L[Ollama embed]
  L --> M[(chunks + vector)]
  M --> N[graph sync]
  N --> O[extract_graph]
  O --> P[(Neo4j 投影)]
```

要点：

- 原始文件以 BLOB 保存在 SQLite `versions.original`，上传字节不转码。
- TXT 的 UTF-8/BOM/UTF-16/GB18030 在 `_decode_text()` 中识别。
- DOCX/PDF/Markdown 解析为统一 Chunk，不直接写图谱。
- 向量索引完成后状态为 `ready`；图谱同步是独立线程，`ready` 不等于图谱已同步。
- `records-v5` 是当前抽取器版本；版本变化会触发重新投影。

## 4. 三种检索模式

| 模式 | 入口 | 证据来源 | 是否使用图谱 | 返回标识 |
|---|---|---|---|---|
| VectorRAG | `KnowledgeEngine.chat()` | SQLite chunks 向量检索 | 否 | `retrievalMode=vector` |
| GraphRAG | `KnowledgeGraph.query()` + `answer_from_graph()` | Neo4j Fact + sources | 是 | `retrievalMode=graph` |
| HybridRAG | `answer_from_hybrid()` | Vector records + Graph records | 是 | `retrievalMode=hybrid` |

## 5. GraphRAG 检索流程

```mermaid
flowchart TD
  Q[问题] --> A[extract_question_entities]
  A --> B{识别到业务实体?}
  B -- 是 --> C[授权 snapshot]
  B -- 否 --> D[资料名回退 _document_fallback]
  D --> C
  C --> E[_build_authorized_graph]
  E --> F[目标实体匹配]
  F --> G[Fact 邻接表]
  G --> H[最多 2 跳 BFS]
  H --> I[路径/关系/来源]
  I --> J[单批次阻断其他批次]
  J --> K[返回 paths/relations/sources]
```

关键点：

- `hops` 最大 2，`limit` 1—300；
- 只遍历 `kind=fact`，Mention 不参与业务路径；
- 单批次问题禁止穿过其他批次节点；
- 没有业务编号但点名资料时，用文件名匹配回退到该资料实体；
- 每条边必须有 `sourceIds/sources`，否则不进入结果。

## 6. HybridRAG 融合流程

```mermaid
flowchart LR
  Q[问题] --> V[Vector search]
  Q --> G[Graph query hops=2]
  V --> VR[vector_records]
  G --> GR[graph_records]
  VR --> F[rrf_fuse]
  GR --> F
  F --> T[top 8]
  T --> E[统一 evidence]
  E --> M[模型回答]
  M --> C[引用/覆盖校验]
  C --> R[answer + citations + graphRefs]
```

融合公式：

```text
RRF(d) = Σ 1 / (k + rank_i)
k = HYBRID_RRF_K = 60
```

- 去重键包含 `sourceType`，向量 Chunk 与图谱关系不会跨类型合并；
- 单批次 Hybrid 会把同时包含其他批次的向量 chunk 排除，避免跨批次污染；
- 两路独立异常隔离，状态聚合为 `complete/partial/unavailable`。

## 7. 用户权限过滤流程

```mermaid
flowchart TD
  J[JWT] --> S[Spring userId]
  S --> O[ownerKey = SHA-256(userId:createdAt)]
  S --> R[actualRoles from sys_user_role]
  O --> P[Python Identity]
  R --> P
  P --> SC[Identity.scope(library, roleCode)]
  SC --> SQL[SQLite WHERE 条件]
  SQL --> D[documents/versions/chunks]
  SQL --> M[graph_manifest]
  M --> N[Neo4j snapshot 只取授权文档版本]
  N --> G[_build_authorized_graph]
  G --> A[回答/图谱/统计]
```

- `library=personal`：`d.owner = identity.user`。
- `library=role`：必须拥有对应角色；否则 403。
- `library=all`：公共资料 + 本人岗位资料 + 本人个人资料。
- `library=all` 下不匹配/不可信 roleCode 回退到服务端真实角色，不再误拦个人资料；`library=role` 仍严格 403。
- Neo4j snapshot 只接收 SQLite 授权 manifest 中的 `(id, version)`，图谱统计也基于过滤后的子图。

## 8. 前端图谱联动流程

```mermaid
sequenceDiagram
  participant A as 回答消息
  participant V as KnowledgePage.vue
  participant G as KnowledgeGraph.vue
  participant E as ECharts
  A->>V: citations[].pathIds + graphRefs.paths
  V->>V: citedPaths(message)
  V->>G: highlightPath/evidencePaths
  G->>G: nodeMap / edges
  G->>E: setOption + highlight action
  E-->>用户: 高亮节点/边/路径
```

- 回答只引用 `citations.pathIds` 指向的路径；
- 前端按 `pathId` 精确选择一条路径，不跨路径合并；
- 高亮集合由路径 `nodeIds/edgeIds` 与当前授权图交集得到；
- 选中节点后可“围绕此对象提问”，通过 `graphContext.nodeId` 回传服务端重新解析。

## 9. 资料更新/删除后的证据清理

```mermaid
flowchart TD
  A[资料更新/删除] --> B[SQLite 事务]
  B --> C[删除旧 versions/chunks 或写入 graph_deletions]
  C --> D[graph worker]
  D --> E[repository.delete(document_id)]
  E --> F[delete_projection: Chunk/Fact]
  F --> G[clean_orphans: 无引用实体]
  G --> H[完成 outbox]
```

- 更新：`versions.active_version` 只指向当前版本；旧版本 chunks 不参与检索。
- 删除：`KnowledgeStore.delete()` 在同一事务写 `graph_deletions`；`KnowledgeGraph.delete_document()` 立即清理，失败由 worker 重试。
- `signature()` 包含 `EXTRACTOR_VERSION`，抽取器升级会触发重新投影。

---

[← 上一篇：01-项目任务与总体设计](01-项目任务与总体设计.md) | [返回目录](README.md) | [下一篇：03-B1问题到图谱检索实现 →](03-B1问题到图谱检索实现.md)
