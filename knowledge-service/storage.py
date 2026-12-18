import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import sqlite_vec


SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    library TEXT NOT NULL CHECK (library IN ('personal', 'system')),
    role_code TEXT NOT NULL DEFAULT '',
    build_strategy TEXT NOT NULL DEFAULT 'rag_graph',
    latest_version INTEGER NOT NULL,
    active_version INTEGER
);
CREATE TABLE IF NOT EXISTS versions (
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    file_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    original BLOB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
    build_strategy TEXT NOT NULL DEFAULT 'rag_graph',
    graph_status TEXT NOT NULL DEFAULT 'pending',
    error TEXT,
    graph_error TEXT,
    updated_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    retry_at REAL NOT NULL DEFAULT 0,
    claim TEXT,
    PRIMARY KEY(document_id, version)
);
CREATE TABLE IF NOT EXISTS chunks (
    document_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    position INTEGER NOT NULL,
    location TEXT NOT NULL,
    content TEXT NOT NULL,
    model TEXT NOT NULL,
    vector BLOB NOT NULL,
    PRIMARY KEY(document_id, version, position),
    FOREIGN KEY (document_id, version) REFERENCES versions(document_id, version) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS documents_scope ON documents(library, owner);
CREATE INDEX IF NOT EXISTS index_queue ON versions(status, retry_at, updated_at);
CREATE TABLE IF NOT EXISTS graph_deletions (
    document_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
"""

DOC_VIEW = """
SELECT d.id, d.owner, d.library, d.role_code, v.build_strategy, d.latest_version, d.active_version,
       v.file_name, v.status, v.graph_status, v.updated_at, v.error, v.graph_error, length(v.original) AS size
FROM documents d JOIN versions v ON v.document_id = d.id AND v.version = d.latest_version
"""


class KnowledgeError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Identity:
    user: str
    system_access: str
    roles: tuple[str, ...] = ()

    @property
    def is_admin(self):
        return self.system_access == "write" and "ADMIN" in self.roles

    def role_scope(self, role_code=None):
        if self.system_access == "none":
            raise KnowledgeError(403, "当前账号无权访问岗位资料。")
        if role_code:
            if role_code not in ROLE_CODES:
                raise KnowledgeError(400, "岗位类型无效。")
            if not self.is_admin and role_code not in self.roles:
                raise KnowledgeError(403, "当前账号无权访问该岗位资料。")
            allowed = (role_code,)
        elif self.is_admin:
            return "d.library = 'system' AND d.role_code <> ''", ()
        else:
            allowed = self.roles
        if not allowed:
            return "0", ()
        placeholders = ",".join("?" for _ in allowed)
        return f"d.library = 'system' AND d.role_code IN ({placeholders})", allowed

    def scope(self, library: str, role_code=None):
        if library == "personal":
            return "d.library = 'personal' AND d.owner = ?", (self.user,)
        if library == "system":
            if self.system_access == "none":
                raise KnowledgeError(403, "当前账号无权访问公共资料。")
            return "d.library = 'system' AND d.role_code = ''", ()
        if library == "role":
            return self.role_scope(role_code)
        if self.system_access == "none":
            return self.scope("personal")
        # library=all 只用于“个人资料 + 公共资料 + 本人岗位资料”。
        # 前端传入的 roleCode 若不属于当前身份，不能据此 403（个人资料仍应可读），
        # 也不能放宽到其它岗位；这里忽略该 roleCode，回退到服务端真实角色。
        if role_code and not self.is_admin and role_code not in self.roles:
            role_code = None
        job_scope, job_params = self.role_scope(role_code)
        return (f"((d.library = 'system' AND d.role_code = '') OR ({job_scope}) "
                "OR (d.library = 'personal' AND d.owner = ?))", (*job_params, self.user))

    def may_read(self, document):
        if document["library"] == "personal":
            return document["owner"] == self.user
        if self.system_access == "none":
            return False
        return not document["role_code"] or self.is_admin or document["role_code"] in self.roles

    def check_write(self, library: str):
        if library == "system" and self.system_access != "write":
            raise KnowledgeError(403, "仅系统管理员可维护公共资料。")
        if library == "role" and not self.is_admin:
            raise KnowledgeError(403, "仅系统管理员可维护岗位资料。")


ROLE_CODES = ("ADMIN", "PMC", "WAREHOUSE", "QUALITY", "INVENTORY", "WORKER")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def public_document(row):
    keys = row.keys()
    build_strategy = row["build_strategy"] if "build_strategy" in keys else "rag_graph"
    graph_status = row["graph_status"] if "graph_status" in keys else ("disabled" if build_strategy == "rag" else "pending")
    graph_error = row["graph_error"] if "graph_error" in keys else None
    return {
        "id": row["id"],
        "fileName": row["file_name"],
        "library": "role" if row["role_code"] else row["library"],
        "roleCode": row["role_code"] or None,
        "buildStrategy": build_strategy,
        "status": row["status"],
        "vectorStatus": row["status"],
        "graphStatus": graph_status,
        "activeVersion": row["active_version"],
        "latestVersion": row["latest_version"],
        "updatedAt": row["updated_at"],
        "error": row["error"],
        "graphError": graph_error,
        "size": row["size"],
    }


class KnowledgeStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self, write=False, vectors=False):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA secure_delete=ON")
            if vectors:
                connection.enable_load_extension(True)
                try:
                    sqlite_vec.load(connection)
                finally:
                    connection.enable_load_extension(False)
            with connection:
                if write:
                    connection.execute("BEGIN IMMEDIATE")
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connect(vectors=True) as connection:
            connection.execute("SELECT vec_version()").fetchone()
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(documents)")}
            if "role_code" not in columns:
                connection.execute("ALTER TABLE documents ADD COLUMN role_code TEXT NOT NULL DEFAULT ''")
            if "build_strategy" not in columns:
                connection.execute("ALTER TABLE documents ADD COLUMN build_strategy TEXT NOT NULL DEFAULT 'rag_graph'")
            connection.execute("CREATE INDEX IF NOT EXISTS documents_role_scope ON documents(library, role_code)")

            v_columns = {row["name"] for row in connection.execute("PRAGMA table_info(versions)")}
            if "graph_status" not in v_columns:
                connection.execute("ALTER TABLE versions ADD COLUMN graph_status TEXT NOT NULL DEFAULT 'pending'")
            if "graph_error" not in v_columns:
                connection.execute("ALTER TABLE versions ADD COLUMN graph_error TEXT")
            if "build_strategy" not in v_columns:
                connection.execute("ALTER TABLE versions ADD COLUMN build_strategy TEXT NOT NULL DEFAULT 'rag_graph'")
                # PR27 stored the selected strategy on the document, which may
                # already describe an unpublished replacement. Its per-version
                # disabled status preserves which versions were vector-only.
                # Older databases have no graph_status; the new pending default
                # correctly retains their original rag_graph behavior.
                connection.execute("""UPDATE versions SET build_strategy=
                    CASE WHEN graph_status='disabled' THEN 'rag' ELSE 'rag_graph' END""")

        with self.connect(write=True) as connection:
            connection.execute("UPDATE versions SET status='pending', claim=NULL WHERE status='indexing'")

    @staticmethod
    def find_document(connection, document_id, identity, write=False):
        row = connection.execute(
            "SELECT * FROM documents WHERE id=?", (document_id,)
        ).fetchone()
        if row is None or not identity.may_read(row):
            raise KnowledgeError(404, "资料不存在或当前账号无权访问。")
        if write:
            identity.check_write("role" if row["role_code"] else row["library"])
        return row

    def list(self, identity, library, role_code=None):
        predicate, params = identity.scope(library, role_code)
        with self.connect() as connection:
            rows = connection.execute(
                DOC_VIEW + f" WHERE {predicate} ORDER BY v.updated_at DESC, d.id", params
            ).fetchall()
        return [public_document(row) for row in rows]

    def submit(self, identity, document_id, library, file_name, media_type, contents, role_code=None, build_strategy="rag_graph"):
        if build_strategy not in ("rag", "rag_graph"):
            build_strategy = "rag_graph"
        initial_graph_status = "disabled" if build_strategy == "rag" else "pending"
        with self.connect(write=True) as connection:
            if document_id is None:
                identity.check_write(library)
                if library == "role":
                    if role_code not in ROLE_CODES:
                        raise KnowledgeError(400, "请选择岗位资料所属岗位。")
                else:
                    role_code = ""
                document_id = uuid.uuid4().hex
                version = 1
                connection.execute(
                    "INSERT INTO documents(id, owner, library, role_code, build_strategy, latest_version, active_version) VALUES (?, ?, ?, ?, ?, ?, NULL)",
                    (document_id, identity.user if library == "personal" else "",
                     "system" if library == "role" else library, role_code, build_strategy, version),
                )
            else:
                document = self.find_document(connection, document_id, identity, write=True)
                version = document["latest_version"] + 1
                connection.execute(
                    "UPDATE documents SET latest_version=?, build_strategy=? WHERE id=?", (version, build_strategy, document_id)
                )
                connection.execute(
                    """DELETE FROM versions WHERE document_id=?
                       AND version <> COALESCE(?, 0)""",
                    (document_id, document["active_version"]),
                )
            connection.execute(
                """INSERT INTO versions(document_id,version,file_name,media_type,original,status,build_strategy,graph_status,updated_at)
                   VALUES (?,?,?,?,?,'pending',?,?,?)""",
                (document_id, version, file_name, media_type, contents, build_strategy, initial_graph_status, now()),
            )
            return public_document(connection.execute(DOC_VIEW + " WHERE d.id=?", (document_id,)).fetchone())

    def download(self, identity, document_id, version):
        with self.connect() as connection:
            # Keep authorization, version selection, and original file read in one snapshot.
            connection.execute("BEGIN")
            document = self.find_document(connection, document_id, identity)
            if version is None:
                version = document["latest_version"]
            if version not in (document["latest_version"], document["active_version"]):
                raise KnowledgeError(404, "该资料版本已失效。")
            return connection.execute(
                """SELECT file_name, media_type, original FROM versions
                   WHERE document_id=? AND version=?""",
                (document_id, version),
            ).fetchone()

    def delete(self, identity, document_id):
        with self.connect(write=True) as connection:
            self.find_document(connection, document_id, identity, write=True)
            connection.execute("DELETE FROM documents WHERE id=?", (document_id,))
            # 与资料删除同一事务记录图谱清理任务，进程重启后仍会重试。
            connection.execute(
                """INSERT INTO graph_deletions(document_id, created_at, attempts, last_error)
                   VALUES (?, ?, 0, NULL)
                   ON CONFLICT(document_id) DO UPDATE SET
                     created_at=excluded.created_at, attempts=0, last_error=NULL""",
                (document_id, now()),
            )

    def pending_graph_deletions(self, limit=100):
        with self.connect() as connection:
            return [row["document_id"] for row in connection.execute(
                "SELECT document_id FROM graph_deletions ORDER BY created_at LIMIT ?", (limit,))]

    def complete_graph_deletion(self, document_id):
        with self.connect(write=True) as connection:
            connection.execute("DELETE FROM graph_deletions WHERE document_id=?", (document_id,))

    def fail_graph_deletion(self, document_id, message):
        with self.connect(write=True) as connection:
            connection.execute(
                """UPDATE graph_deletions SET attempts=attempts+1, last_error=?
                   WHERE document_id=?""",
                (str(message)[:300], document_id),
            )

    def retry(self, identity, document_id):
        with self.connect(write=True) as connection:
            document = self.find_document(connection, document_id, identity, write=True)
            cursor = connection.execute(
                """UPDATE versions SET status='pending', attempts=0, retry_at=0, error=NULL, updated_at=?
                   WHERE document_id=? AND version=? AND status='failed'""",
                (now(), document_id, document["latest_version"]),
            )
            if cursor.rowcount != 1:
                raise KnowledgeError(409, "只有索引失败的资料可以重试。")
            return public_document(connection.execute(DOC_VIEW + " WHERE d.id=?", (document_id,)).fetchone())

    def retry_graph(self, identity, document_id):
        with self.connect(write=True) as connection:
            document = self.find_document(connection, document_id, identity, write=True)
            latest = connection.execute(
                "SELECT build_strategy FROM versions WHERE document_id=? AND version=?",
                (document_id, document["latest_version"]),
            ).fetchone()
            if latest["build_strategy"] != "rag_graph":
                raise KnowledgeError(400, "该资料未开启图谱索引策略。")
            cursor = connection.execute(
                """UPDATE versions SET graph_status='pending', graph_error=NULL, updated_at=?
                   WHERE document_id=? AND version=? AND graph_status='failed'""",
                (now(), document_id, document["latest_version"]),
            )
            if cursor.rowcount != 1:
                raise KnowledgeError(409, "只有图谱构建失败的资料可以重试。")
            return public_document(connection.execute(DOC_VIEW + " WHERE d.id=?", (document_id,)).fetchone())

    def update_graph_status(self, document_id, version, graph_status, error=None):
        with self.connect(write=True) as connection:
            connection.execute(
                """UPDATE versions SET graph_status=?, graph_error=?
                   WHERE document_id=? AND version=?""",
                (graph_status, error, document_id, version),
            )

    def claim(self, current_time):
        with self.connect(write=True) as connection:
            version = connection.execute(
                """SELECT v.* FROM versions v
                   JOIN documents d ON d.id=v.document_id AND d.latest_version=v.version
                   WHERE v.status='pending' AND v.retry_at <= ?
                   ORDER BY v.updated_at, v.document_id LIMIT 1""",
                (current_time,),
            ).fetchone()
            if version is None:
                return None
            job = dict(version, claim=uuid.uuid4().hex, attempts=version["attempts"] + 1)
            connection.execute(
                """UPDATE versions SET status='indexing', updated_at=?, claim=?, attempts=?
                   WHERE document_id=? AND version=?""",
                (now(), job["claim"], job["attempts"], job["document_id"], job["version"]),
            )
            return job

    def job_is_current(self, job):
        with self.connect() as connection:
            return connection.execute(
                """SELECT 1 FROM versions v
                   JOIN documents d ON d.id=v.document_id AND d.latest_version=v.version
                   WHERE v.document_id=? AND v.version=? AND v.claim=?""",
                (job["document_id"], job["version"], job["claim"]),
            ).fetchone() is not None

    def fail(self, job, message, retry_at=0):
        with self.connect(write=True) as connection:
            connection.execute(
                """UPDATE versions SET status=?, retry_at=?, error=?, updated_at=?, claim=NULL
                   WHERE document_id=? AND version=? AND claim=?""",
                (
                    "pending" if retry_at else "failed", retry_at, message, now(),
                    job["document_id"], job["version"], job["claim"],
                ),
            )

    def publish(self, job, model, chunks):
        document_id, version, claim = job["document_id"], job["version"], job["claim"]
        with self.connect(write=True) as connection:
            cursor = connection.execute(
                """UPDATE versions SET status='ready', updated_at=?, claim=NULL, error=NULL
                   WHERE document_id=? AND version=? AND claim=?
                   AND EXISTS (SELECT 1 FROM documents WHERE id=? AND latest_version=?)""",
                (now(), document_id, version, claim, document_id, version),
            )
            if cursor.rowcount != 1:
                return
            connection.executemany(
                "INSERT INTO chunks VALUES (?,?,?,?,?,?,?)",
                (
                    (document_id, version, index, location, content, model, vector)
                    for index, (location, content, vector) in enumerate(chunks)
                ),
            )
            connection.execute("UPDATE documents SET active_version=? WHERE id=?", (version, document_id))
            connection.execute(
                "DELETE FROM versions WHERE document_id=? AND version<>?", (document_id, version)
            )

    def has_candidates(self, identity, library, model, role_code=None):
        predicate, params = identity.scope(library, role_code)
        with self.connect() as connection:
            return connection.execute(
                f"""SELECT 1 FROM chunks c
                    JOIN documents d ON d.id=c.document_id AND d.active_version=c.version
                    WHERE {predicate} AND c.model=? LIMIT 1""",
                (*params, model),
            ).fetchone() is not None

    def chunks_mentioning(self, identity, library, model, role_code, text, limit=12):
        """按业务编号补全授权 chunks，避免向量 top-k 漏掉目标记录的关键字段。"""
        predicate, params = identity.scope(library, role_code)
        with self.connect(vectors=True) as connection:
            return connection.execute(
                f"""SELECT c.document_id, c.version, c.position, c.location, c.content,
                           c.model, v.file_name
                    FROM chunks c
                    JOIN documents d ON d.id=c.document_id AND d.active_version=c.version
                    JOIN versions v ON v.document_id=c.document_id AND v.version=c.version
                    WHERE {predicate} AND c.model=? AND c.content LIKE ?
                    ORDER BY c.document_id, c.position LIMIT ?""",
                (*params, model, f"%{text}%", limit),
            ).fetchall()

    def candidates(self, identity, library, model, query_vector, role_code=None):
        predicate, params = identity.scope(library, role_code)
        with self.connect(vectors=True) as connection:
            yield from connection.execute(
                f"""SELECT c.document_id, c.version, c.location, c.content, v.file_name,
                           vec_distance_cosine(c.vector, ?) AS distance
                    FROM chunks c JOIN documents d ON d.id=c.document_id AND d.active_version=c.version
                    JOIN versions v ON v.document_id=c.document_id AND v.version=c.version
                    WHERE {predicate} AND c.model=? AND length(c.vector)=?
                    ORDER BY c.document_id, c.position""",
                (query_vector, *params, model, len(query_vector)),
            )

    def all_still_active(self, identity, sources):
        with self.connect() as connection:
            connection.execute("BEGIN")
            for document_id, version in sources:
                row = connection.execute("SELECT * FROM documents WHERE id=?", (document_id,)).fetchone()
                if row is None or not identity.may_read(row) or row["active_version"] != version:
                    return False
        return True

    def graph_manifest(self, identity=None, library="all", role_code=None):
        predicate, params = identity.scope(library, role_code) if identity else ("1", ())
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                f"""SELECT d.id, d.owner, d.library, d.role_code, d.active_version AS version, v.file_name
                    FROM documents d JOIN versions v ON v.document_id=d.id AND v.version=d.active_version
                    WHERE {predicate} AND v.build_strategy='rag_graph' ORDER BY d.id""", params)]

    def graph_chunks(self, document_id, version):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                """SELECT c.location, c.content FROM chunks c JOIN documents d
                   ON d.id=c.document_id AND d.active_version=c.version
                   WHERE c.document_id=? AND c.version=? ORDER BY c.position""", (document_id, version))]
