import re
import secrets
from contextlib import asynccontextmanager
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException

from documents import validate_file
from models import Models, Settings
from knowledge_graph import KnowledgeGraph, Neo4jRepository
from rag import (KnowledgeEngine, answer_from_graph, answer_from_hybrid,
                 contextualize, contextualize_graph_node)
from storage import Identity, KnowledgeError, KnowledgeStore, ROLE_CODES


Library = Literal["personal", "system", "role"]
SearchLibrary = Literal["personal", "system", "role", "all"]
RETRIEVAL_MODE = Literal["vector", "graph", "hybrid"]
RoleCode = Literal["ADMIN", "PMC", "WAREHOUSE", "QUALITY", "INVENTORY", "WORKER"]
MAX_QUESTION_LENGTH = 1200
MAX_HISTORY_TURNS = 8
MAX_CHAT_BYTES = 80 * 1024
MULTIPART_OVERHEAD = 256 * 1024


class HistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_QUESTION_LENGTH)


class GraphContext(BaseModel):
    """图谱节点提问上下文。

    nodeId 是唯一可信字段，服务端按当前身份和资料范围重新解析；
    label / entityType / entityName / source 仅用于兼容展示和前端状态恢复。
    """
    model_config = ConfigDict(extra="forbid")
    nodeId: str = Field(pattern=r"^(e|d):[0-9a-f]{32,64}$")
    label: str | None = Field(default=None, max_length=200)
    entityType: str | None = Field(default=None, max_length=40)
    entityName: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=40)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    library: SearchLibrary = "all"
    retrievalMode: RETRIEVAL_MODE = "vector"
    roleCode: RoleCode | None = None
    history: list[HistoryTurn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)
    graphContext: GraphContext | None = None


class GraphQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    library: SearchLibrary = "all"
    roleCode: RoleCode | None = None
    hops: int = Field(default=1, ge=0, le=2)
    limit: int = Field(default=64, ge=1, le=300)


class BoundedRequest:
    def __init__(self, app, max_file_bytes):
        self.app = app
        self.max_file_bytes = max_file_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in {"POST", "PUT"}:
            await self.app(scope, receive, send)
            return
        limit = MAX_CHAT_BYTES if scope["path"] == "/chat" else self.max_file_bytes + MULTIPART_OVERHEAD
        received = 0
        size = next((value for key, value in scope["headers"] if key == b"content-length"), b"")
        if size.isdigit() and int(size) > limit:
            await JSONResponse({"detail": "请求内容超过大小限制。"}, status_code=413)(scope, receive, send)
            return

        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(413, "请求内容超过大小限制。")
            return message

        await self.app(scope, bounded_receive, send)


def create_app(settings: Settings | None = None, models=None, graph_repository=None):
    settings = settings or Settings.from_env()
    store = KnowledgeStore(settings.db_path)
    engine = KnowledgeEngine(store, models or Models(settings))
    graph = KnowledgeGraph(store, graph_repository if graph_repository is not None else Neo4jRepository.from_env())

    # 启动时一次性缓存 Neo4j 健康状态（轻量级连通性探测）。
    # 避免每次请求都建立事务，改为在后台一次性探测并缓存结果。
    _graph_health_cache: dict = {"ready": False, "detail": "未初始化"}
    try:
        repo = graph.repository
        if repo is not None:
            with repo.session() as session:
                session.run("RETURN 1")
            _graph_health_cache = {"ready": True, "detail": "Neo4j 连接正常"}
    except Exception as e:
        _graph_health_cache = {"ready": False, "detail": f"Neo4j 探测失败: {e}"}

    @asynccontextmanager
    async def lifespan(_app):
        store.initialize()
        engine.start()
        graph.start()
        try:
            yield
        finally:
            engine.stop()
            graph.stop()

    app = FastAPI(title="WellLog 私有资料服务", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(BoundedRequest, max_file_bytes=settings.max_file_bytes)

    def authorized_identity(
        key: Annotated[str, Header(alias="X-Knowledge-Key")] = "",
        user: Annotated[str, Header(alias="X-Knowledge-User")] = "",
        system_access: Annotated[str, Header(alias="X-Knowledge-System-Access")] = "",
        role_codes: Annotated[str, Header(alias="X-Knowledge-Roles")] = "",
    ):
        if not secrets.compare_digest(key.encode(), settings.key.encode()):
            raise KnowledgeError(401, "服务凭据无效。")
        if not re.fullmatch(r"[a-zA-Z0-9_:-]{1,100}", user) or system_access not in {"read", "write", "none"}:
            raise KnowledgeError(401, "缺少有效的资料库访问身份。")
        roles = tuple(dict.fromkeys(role_codes.split(","))) if role_codes else ()
        if any(role not in ROLE_CODES for role in roles):
            raise KnowledgeError(401, "资料库岗位身份无效。")
        return Identity(user, system_access, roles)

    @app.exception_handler(KnowledgeError)
    async def handle_knowledge_error(_request: Request, cause: KnowledgeError):
        return JSONResponse({"detail": str(cause)}, status_code=cause.status)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _cause: RequestValidationError):
        return JSONResponse({"detail": "请求字段、文件或问题长度不符合要求。"}, status_code=422)

    @app.get("/health")
    def health():
        return {"status": "ok", "graphHealth": _graph_health_cache["ready"], "graphDetail": _graph_health_cache["detail"]}

    @app.get("/settings")
    def settings_route(identity: Identity = Depends(authorized_identity)):
        return {
            "systemAccess": identity.system_access,
            "mode": settings.mode,
            "maxUploadBytes": settings.max_file_bytes,
            "maxQuestionLength": MAX_QUESTION_LENGTH,
            "roleCodes": identity.roles,
            "availableRoleCodes": ROLE_CODES if identity.is_admin else identity.roles,
            "canManageRoleDocuments": identity.is_admin,
            "graphEnabled": graph.repository is not None,
            "graphHealth": _graph_health_cache["ready"],
            "graphDetail": _graph_health_cache["detail"],
        }

    @app.get("/graph")
    def knowledge_graph(library: SearchLibrary = "all", roleCode: RoleCode | None = None,
                        q: str = Query("", max_length=100),
                        documentId: str | None = Query(None, pattern=r"^[0-9a-f]{32}$"),
                        limit: int = Query(160, ge=20, le=300),
                        identity: Identity = Depends(authorized_identity)):
        return graph.view(identity, library, roleCode, q, documentId, limit)

    @app.post("/graph/query")
    def graph_query(payload: GraphQueryRequest, identity: Identity = Depends(authorized_identity)):
        """B1：自然语言问题 → 授权子图内的实体/关系路径检索（不调用大模型）。"""
        if graph.repository is None:
            raise KnowledgeError(503, "知识图谱尚未启用。")
        return graph.query(identity, payload.library, payload.roleCode,
                           payload.question.strip(), payload.hops, payload.limit)

    @app.get("/documents")
    def documents(library: SearchLibrary = "all", roleCode: RoleCode | None = None,
                  identity: Identity = Depends(authorized_identity)):
        return store.list(identity, library, roleCode)

    def submit(identity, document_id, library, file, role_code=None, build_strategy="rag_graph"):
        try:
            contents = file.file.read(settings.max_file_bytes + 1)
            if len(contents) > settings.max_file_bytes:
                raise KnowledgeError(413, "文件超过大小限制，请拆分后上传。")
            filename, media_type = validate_file(file.filename, contents)
            document = store.submit(identity, document_id, library, filename, media_type, contents, role_code, build_strategy)
        finally:
            file.file.close()
        engine.enqueue()
        return document

    @app.post("/documents", status_code=202)
    def upload(
        file: Annotated[UploadFile, File()],
        library: Annotated[Library, Form()] = "personal",
        roleCode: Annotated[RoleCode | None, Form()] = None,
        buildStrategy: Annotated[Literal["rag", "rag_graph"], Form()] = "rag_graph",
        identity: Identity = Depends(authorized_identity),
    ):
        return submit(identity, None, library, file, roleCode, buildStrategy)

    @app.put("/documents/{document_id}", status_code=202)
    def replace(
        document_id: str,
        file: Annotated[UploadFile, File()],
        buildStrategy: Annotated[Literal["rag", "rag_graph"], Form()] = "rag_graph",
        identity: Identity = Depends(authorized_identity),
    ):
        return submit(identity, document_id, None, file, None, buildStrategy)

    @app.get("/documents/{document_id}/download")
    def download(document_id: str, version: int | None = None,
                 identity: Identity = Depends(authorized_identity)):
        file = store.download(identity, document_id, version)
        if file is None:
            raise KnowledgeError(404, "资料版本不存在。")
        suffix = file["file_name"].rsplit(".", 1)[-1].lower()
        filename = quote(file["file_name"], safe="")
        return Response(
            file["original"], media_type=file["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="document.{suffix}"; filename*=UTF-8\'\'{filename}',
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.delete("/documents/{document_id}", status_code=204)
    def delete(document_id: str, identity: Identity = Depends(authorized_identity)):
        store.delete(identity, document_id)
        # 资料已在同一事务中删除并登记图谱清理任务；这里立即尝试一次，
        # 失败时任务保留，由 graph worker 周期性重试。
        cleaned = graph.delete_document(document_id)
        return Response(status_code=204,
                        headers={"X-Graph-Cleanup": "done" if cleaned else "pending"})

    @app.post("/documents/{document_id}/retry", status_code=202)
    def retry(document_id: str, identity: Identity = Depends(authorized_identity)):
        document = store.retry(identity, document_id)
        engine.enqueue()
        return document

    @app.post("/documents/{document_id}/retry-graph", status_code=202)
    def retry_graph(document_id: str, identity: Identity = Depends(authorized_identity)):
        if not graph.repository:
            raise KnowledgeError(503, "知识图谱尚未启用。")
        document = store.retry_graph(identity, document_id)
        try:
            graph.sync_once()
        except KnowledgeError:
            raise
        except Exception as cause:
            raise KnowledgeError(503, "知识图谱暂时无法同步，请稍后重试。") from cause
        return document

    @app.post("/chat")
    def chat(payload: ChatRequest, identity: Identity = Depends(authorized_identity)):
        question = payload.question.strip()
        if not question:
            raise KnowledgeError(400, "请输入要查询的问题。")
        retrieval_mode = payload.retrievalMode

        # 节点上下文对三种模式统一解析：只信任服务端重新解析的 nodeId；
        # 批次节点与问题显式批次冲突时明确拒绝，避免静默混用。
        base_question = contextualize(question, payload.history)
        node_id = payload.graphContext.nodeId if payload.graphContext else None
        node, contextualized, start_nodes = contextualize_graph_node(
            graph, identity, payload.library, payload.roleCode, question,
            base_question, node_id)

        if retrieval_mode == "graph":
            # GraphRAG：仅使用 B1 图谱检索结果，绝不触发向量检索。
            # 图谱不可用时 graph.query 会抛 KnowledgeError(503)，在此明确透传。
            if graph.repository is None:
                raise KnowledgeError(503, "知识图谱尚未启用，无法进行图谱检索。")
            graph_result = graph.query(identity, payload.library, payload.roleCode,
                                       contextualized, hops=2, start_nodes=start_nodes)
            return answer_from_graph(store, engine.models, identity, question, graph_result,
                                     contextualized_question=contextualized,
                                     verification_question=question if node is not None else None)
        if retrieval_mode == "hybrid":
            # HybridRAG：双路独立检索 + RRF 融合；不修改 Vector/Graph 单独模式。
            result = answer_from_hybrid(store, engine, graph, identity, payload.library,
                                        payload.roleCode, question, contextualized,
                                        start_nodes=start_nodes,
                                        verification_question=question if node is not None else None)
            # 两路检索均不可用：通过现有 KnowledgeError 异常机制返回真正的 HTTP 503。
            # 单路不可用（partial）与两路成功但无证据（insufficient_evidence）保持原行为。
            if result.get("status") == "unavailable":
                raise KnowledgeError(503, result.get("message") or "向量与图谱检索均不可用。")
            return result
        # vector 模式（含缺省）只使用向量检索得到的文档证据；节点上下文仅用于
        # 消解查询对象和批次约束，不把图谱关系加入回答上下文或引用列表。
        if node is not None:
            return engine.chat(identity, payload.library, question, [],
                               payload.roleCode, retrieval_mode,
                               retrieval_question=contextualized)
        return engine.chat(identity, payload.library, question, payload.history, payload.roleCode,
                           retrieval_mode)

    return app
