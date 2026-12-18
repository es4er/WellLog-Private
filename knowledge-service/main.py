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
from rag import KnowledgeEngine
from storage import Identity, KnowledgeError, KnowledgeStore, ROLE_CODES


Library = Literal["personal", "system", "role"]
SearchLibrary = Literal["personal", "system", "role", "all"]
RoleCode = Literal["ADMIN", "PMC", "WAREHOUSE", "QUALITY", "INVENTORY", "WORKER"]
MAX_QUESTION_LENGTH = 1200
MAX_HISTORY_TURNS = 8
MAX_CHAT_BYTES = 80 * 1024
MULTIPART_OVERHEAD = 256 * 1024


class HistoryTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_QUESTION_LENGTH)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)
    library: SearchLibrary = "all"
    roleCode: RoleCode | None = None
    history: list[HistoryTurn] = Field(default_factory=list, max_length=MAX_HISTORY_TURNS)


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
        return {"status": "ok"}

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
        }

    @app.get("/graph")
    def knowledge_graph(library: SearchLibrary = "all", roleCode: RoleCode | None = None,
                        q: str = Query("", max_length=100),
                        documentId: str | None = Query(None, pattern=r"^[0-9a-f]{32}$"),
                        limit: int = Query(160, ge=20, le=300),
                        identity: Identity = Depends(authorized_identity)):
        return graph.view(identity, library, roleCode, q, documentId, limit)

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
        return Response(status_code=204)

    @app.post("/documents/{document_id}/retry", status_code=202)
    def retry(document_id: str, identity: Identity = Depends(authorized_identity)):
        document = store.retry(identity, document_id)
        engine.enqueue()
        return document

    @app.post("/documents/{document_id}/retry-graph", status_code=202)
    def retry_graph(document_id: str, identity: Identity = Depends(authorized_identity)):
        document = store.retry_graph(identity, document_id)
        graph.sync_once()
        return document

    @app.post("/chat")
    def chat(payload: ChatRequest, identity: Identity = Depends(authorized_identity)):
        question = payload.question.strip()
        if not question:
            raise KnowledgeError(400, "请输入要查询的问题。")
        return engine.chat(identity, payload.library, question, payload.history, payload.roleCode)

    return app
