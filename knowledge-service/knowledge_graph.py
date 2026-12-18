import hashlib
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone

from neo4j import GraphDatabase

from graph_extract import (
    ALIAS, BATCH, CODE, LOCATION, ORDER, TERMS,
    code_kind, extract_graph, signature, stable_id,
)
from storage import KnowledgeError


LOGGER = logging.getLogger(__name__)
ROW_LIMIT = 10000

# B1 路径检索的硬上限：不允许外部传入超过 2 跳
MAX_QUERY_HOPS = 2
DEFAULT_QUERY_LIMIT = 64


def stable_path_id(node_ids, fact_ids, sources):
    """按路径内容生成确定性 pathId。

    同一有序节点链、同一组 Fact、同一组来源（含文档版本）会得到相同标识；
    任一来源版本或路径结构变化都会得到不同标识。pathId 仅用于前端定位，
    不代表授权，使用时必须在当前用户授权子图中重新验证。
    """
    source_keys = sorted({
        (str(source.get("id") or ""), str(source.get("documentId") or ""),
         str(source.get("version") or ""))
        for source in (sources or []) if isinstance(source, dict)
    })
    payload = {
        "nodes": [str(node) for node in (node_ids or [])],
        "facts": [str(fact) for fact in (fact_ids or [])],
        "sources": source_keys,
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return "p-" + digest[:32]

# 与 graph_extract 编码规则一致，但允许编码紧贴中文字符（中文属于 \\w，\\b 不成立）。
# 仅作为“无词边界”变体补充，实体 ID 仍由 stable_id 生成，保证命中已存实体。
_QUESTION_BATCH = re.compile(r"(?<![A-Z0-9])B\d{11,16}(?![A-Z0-9])")
_QUESTION_LOCATION = re.compile(r"(?<![A-Z0-9-])[A-Z]{1,6}-\d{2}-\d{2}(?![A-Z0-9-])")
_QUESTION_ORDER = re.compile(r"(?<![A-Z0-9])(?:TXN|ST|ADJ|FZ|IN|OUT)\d{12,24}(?![A-Z0-9])")
_QUESTION_CODE = re.compile(r"(?<![A-Z0-9-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){1,5}(?![A-Z0-9-])")


def _question_matches_filename(question, file_name):
    """问题是否指向某份资料：取问题中长度 >=4 的子串与文件名比对。

    仅用于“问题没有明确业务编号、但点名了资料”的图谱回退；
    不会仅凭“记录/资料”等短词匹配。
    """
    text = str(question or "").strip()
    name = str(file_name or "")
    if not text or not name:
        return False
    limit = min(12, len(text))
    for size in range(limit, 3, -1):
        for start in range(0, len(text) - size + 1):
            part = text[start:start + size]
            if any("\u4e00" <= char <= "\u9fff" for char in part) and part in name:
                return True
    return False


def _find_codes(pattern, fallback, text):
    """合并带 \\b 与不带 \\b 的匹配结果，保持出现顺序并去重。"""
    found = []
    for value in pattern.findall(text):
        if value not in found:
            found.append(value)
    for value in fallback.findall(text):
        if value not in found:
            found.append(value)
    return found


def extract_question_entities(question):
    """从自然语言问题中识别可映射到已存实体的线索。

    复用 graph_extract 的正则/词典与 stable_id，确保实体 ID 能命中已存储实体。
    只识别有实际意义的编码与业务术语；不做任何 ID 猜测。
    返回 [{kind, text, normalized, entityId}]，按 (kind, normalized) 去重。
    """
    if not isinstance(question, str) or not question.strip():
        return []
    hits = []

    def add(kind, text):
        normalized = str(text).strip()
        if not normalized:
            return
        hits.append({"kind": kind, "text": normalized, "normalized": normalized,
                     "entityId": stable_id(kind, normalized)})

    for value in _find_codes(BATCH, _QUESTION_BATCH, question):
        add("批次", value)
    for value in _find_codes(ORDER, _QUESTION_ORDER, question):
        add("单据", value)
    location_values = _find_codes(LOCATION, _QUESTION_LOCATION, question)
    for value in location_values:
        add("库位", value)
    # CODE 会同时匹配库位编码，需排除（与 extract_graph 的 LOCATION.fullmatch 规则一致）
    for code in _find_codes(CODE, _QUESTION_CODE, question):
        if code in location_values or LOCATION.fullmatch(code):
            continue
        add(code_kind(code), code)
    for alias_name, alias_code in ALIAS.findall(question):
        if LOCATION.fullmatch(alias_code):
            continue
        kind = code_kind(alias_code)
        add(kind, alias_name)
        add(kind, alias_code)
    for kind, names in TERMS.items():
        for name in names:
            if name in question:
                add(kind, name)

    unique, seen = [], set()
    for hit in hits:
        key = (hit["kind"], hit["normalized"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(hit)
    return unique


def _build_authorized_graph(manifest, docs, mentions, facts):
    """从已通过 ACL 的 snapshot 结果构建授权子图（view 与 query 共用）。

    返回 nodes/sources/edges/nodeIds：
    - sources 仅来自授权文档版本的 chunk；
    - edges 仅保留至少有一个授权 sourceId 的关系，并按逻辑关系合并来源；
    - nodeIds 仅包含授权边的两个端点。
    """
    documents = {d["id"]: d for d in docs}
    nodes, sources, edges = {}, {}, {}

    def source(row):
        chunk, document = row["chunk"], documents[row["documentId"]]
        key = chunk["id"]
        sources[key] = {"id": key, "documentId": document["id"], "fileName": document["fileName"],
                        "version": document["version"], "location": chunk["location"],
                        "excerpt": chunk["text"][:850]}
        return key

    def entity(value):
        key = "e:" + value["id"]
        nodes[key] = {"id": key, "label": value["name"], "type": value["type"], "kind": "entity"}
        return key

    for document in docs:
        key = "d:" + document["id"]
        nodes[key] = {"id": key, "label": document["fileName"].rsplit(".", 1)[0], "type": "资料",
                      "kind": "document", "documentId": document["id"]}
    for row in mentions:
        left, right = "d:" + row["documentId"], entity(row["entity"])
        key = left + ":" + right
        edge = edges.setdefault(key, {"id": key, "source": left, "target": right, "label": "提及",
                                      "kind": "mention", "sourceIds": []})
        source_id = source(row)
        if source_id not in edge["sourceIds"]:
            edge["sourceIds"].append(source_id)
    for row in facts:
        left, right = entity(row["subject"]), entity(row["object"])
        predicate = row["fact"]["predicate"]
        key = f"{left}:{predicate}:{right}"
        edge = edges.setdefault(key, {"id": key, "source": left, "target": right, "label": predicate,
                                      "kind": "fact", "sourceIds": [], "factIds": [],
                                      "subjectId": row["subject"]["id"], "subjectName": row["subject"]["name"],
                                      "objectId": row["object"]["id"], "objectName": row["object"]["name"]})
        source_id = source(row)
        if source_id not in edge["sourceIds"]:
            edge["sourceIds"].append(source_id)
        fact_id = row["fact"]["id"]
        if fact_id not in edge["factIds"]:
            edge["factIds"].append(fact_id)

    authorized_source_ids = set(sources.keys())
    filtered_edges = []
    for edge in edges.values():
        valid_source_ids = [sid for sid in edge["sourceIds"] if sid in authorized_source_ids]
        if valid_source_ids:
            kept = dict(edge)
            kept["sourceIds"] = valid_source_ids
            filtered_edges.append(kept)
    authorized_node_ids = set()
    for edge in filtered_edges:
        authorized_node_ids.add(edge["source"])
        authorized_node_ids.add(edge["target"])
    return {"nodes": nodes, "sources": sources, "edges": filtered_edges,
            "nodeIds": authorized_node_ids}


class Neo4jRepository:
    def __init__(self, uri, username, password, database="neo4j"):
        self.database = database
        self.driver = GraphDatabase.driver(uri, auth=(username, password), connection_timeout=5,
            max_connection_pool_size=3, connection_acquisition_timeout=20, max_transaction_retry_time=5)
        self.initialized = False
        self.lock = threading.Lock()

    @classmethod
    def from_env(cls):
        uri = os.environ.get("NEO4J_URI", "").strip()
        password = os.environ.get("NEO4J_PASSWORD", "")
        if not uri or not password:
            return None
        return cls(uri, os.environ.get("NEO4J_USERNAME", "neo4j"), password,
                   os.environ.get("NEO4J_DATABASE", "neo4j"))

    def session(self):
        return self.driver.session(database=self.database)

    def prepare(self):
        with self.lock:
            if self.initialized:
                return
            self.driver.verify_connectivity()
            with self.session() as session:
                for label in ("Document", "Entity", "Chunk", "Fact"):
                    session.run(f"CREATE CONSTRAINT welllog_{label.lower()}_id IF NOT EXISTS "
                                f"FOR (n:WellLog{label}) REQUIRE n.id IS UNIQUE").consume()
            self.initialized = True

    def manifest(self):
        self.prepare()
        with self.session() as session:
            return {row["id"]: row["signature"] for row in session.run(
                "MATCH (d:WellLogDocument) RETURN d.id AS id, d.signature AS signature")}

    @staticmethod
    def delete_projection(tx, document_id, remove_document):
        tx.run("""MATCH (d:WellLogDocument {id:$id})-[:HAS_CHUNK]->(c:WellLogChunk)
            OPTIONAL MATCH (c)-[:SUPPORTS]->(f:WellLogFact)
            WITH collect(DISTINCT c)+collect(DISTINCT f) AS obsolete
            FOREACH (node IN obsolete | DETACH DELETE node)""", id=document_id).consume()
        if remove_document:
            tx.run("MATCH (d:WellLogDocument {id:$id}) DETACH DELETE d", id=document_id).consume()

    def replace(self, projection):
        def write(tx):
            self.delete_projection(tx, projection["document"]["id"], False)
            document = {**projection["document"], "syncedAt": datetime.now(timezone.utc).isoformat()}
            tx.run("MERGE (d:WellLogDocument {id:$document.id}) SET d = $document", document=document).consume()
            tx.run("UNWIND $rows AS row MERGE (e:WellLogEntity {id:row.id}) SET e.name=row.name, e.type=row.type",
                   rows=projection["entities"]).consume()
            tx.run("""MATCH (d:WellLogDocument {id:$id}) UNWIND $rows AS row
                CREATE (c:WellLogChunk) SET c=row CREATE (d)-[:HAS_CHUNK]->(c)""",
                   id=document["id"], rows=projection["chunks"]).consume()
            tx.run("""UNWIND $rows AS row MATCH (c:WellLogChunk {id:row.chunkId}),
                (e:WellLogEntity {id:row.entityId}) CREATE (c)-[:MENTIONS]->(e)""",
                   rows=projection["mentions"]).consume()
            tx.run("""UNWIND $rows AS row MATCH (c:WellLogChunk {id:row.chunkId}),
                (a:WellLogEntity {id:row.subjectId}), (b:WellLogEntity {id:row.objectId})
                CREATE (f:WellLogFact {id:row.id,predicate:row.predicate})
                CREATE (c)-[:SUPPORTS]->(f) CREATE (f)-[:SUBJECT]->(a) CREATE (f)-[:OBJECT]->(b)""",
                   rows=projection["facts"]).consume()
        with self.session() as session:
            session.execute_write(write)

    def delete(self, document_id):
        with self.session() as session:
            session.execute_write(lambda tx: self.delete_projection(tx, document_id, True))

    def clean_orphans(self):
        with self.session() as session:
            session.run("MATCH (e:WellLogEntity) WHERE NOT (e)--() DELETE e").consume()

    def snapshot(self, sources):
        self.prepare()
        # Every traversal begins at documents that passed the live SQLite ACL/version check.
        predicate = "any(source IN $sources WHERE source.id=d.id AND source.version=d.version)"
        with self.session() as session:
            def read(tx):
                docs = [dict(row["document"]) for row in tx.run(
                    f"MATCH (d:WellLogDocument) WHERE {predicate} RETURN properties(d) AS document", sources=sources)]
                mentions = [dict(row) for row in tx.run(f"""MATCH (d:WellLogDocument)-[:HAS_CHUNK]->(c:WellLogChunk)
                    -[:MENTIONS]->(e:WellLogEntity) WHERE {predicate}
                    RETURN d.id AS documentId, properties(c) AS chunk, properties(e) AS entity
                    ORDER BY d.id,c.id,e.id LIMIT {ROW_LIMIT}""", sources=sources)]
                facts = [dict(row) for row in tx.run(f"""MATCH (d:WellLogDocument)-[:HAS_CHUNK]->(c:WellLogChunk)
                    -[:SUPPORTS]->(f:WellLogFact)-[:SUBJECT]->(a:WellLogEntity),
                    (f)-[:OBJECT]->(b:WellLogEntity) WHERE {predicate}
                    RETURN d.id AS documentId, properties(c) AS chunk, properties(f) AS fact,
                    properties(a) AS subject, properties(b) AS object ORDER BY f.id LIMIT {ROW_LIMIT}""", sources=sources)]
                return docs, mentions, facts
            return session.execute_read(read)

    def close(self):
        self.driver.close()


class KnowledgeGraph:
    def __init__(self, store, repository):
        self.store, self.repository = store, repository or None
        self.stopping = threading.Event()
        self.thread = None

    def start(self):
        if self.repository:
            self.thread = threading.Thread(target=self.work, name="knowledge-graph", daemon=True)
            self.thread.start()

    def stop(self):
        self.stopping.set()
        if self.thread:
            self.thread.join(6)
        if self.repository:
            self.repository.close()

    def delete_document(self, document_id):
        """立即清理单份资料的图谱投影；失败时保留删除任务供后台重试。

        返回 True 表示已同步清理，False 表示已记录待重试。
        """
        if not self.repository:
            return True
        try:
            self.repository.delete(document_id)
            self.repository.clean_orphans()
            self.store.complete_graph_deletion(document_id)
            return True
        except Exception:
            LOGGER.warning("Knowledge graph deletion deferred for retry.")
            self.store.fail_graph_deletion(document_id, "图谱清理失败，后台重试。")
            return False

    def _process_deletions(self):
        if not self.repository:
            return
        for document_id in self.store.pending_graph_deletions():
            try:
                self.repository.delete(document_id)
                self.store.complete_graph_deletion(document_id)
            except Exception:
                LOGGER.warning("Knowledge graph deletion retry failed; keeping task.")
                self.store.fail_graph_deletion(document_id, "图谱清理失败，后台重试。")

    def sync_once(self):
        if not self.repository:
            raise KnowledgeError(503, "知识图谱尚未启用。")
        self._process_deletions()
        manifest = self.store.graph_manifest()
        expected = {document["id"]: signature(document) for document in manifest}
        try:
            existing = self.repository.manifest()
        except Exception:
            for document in manifest:
                self.store.update_graph_status(document["id"], document["version"],
                                               "failed", "知识图谱暂时无法连接，请稍后重试。")
            raise
        for document in manifest:
            if self.stopping.is_set():
                return
            doc_id = document["id"]
            doc_ver = document["version"]
            if existing.get(doc_id) != expected[doc_id]:
                self.store.update_graph_status(doc_id, doc_ver, "syncing")
                try:
                    chunks = self.store.graph_chunks(doc_id, doc_ver)
                    if chunks:
                        self.repository.replace(extract_graph(document, chunks))
                    self.store.update_graph_status(doc_id, doc_ver, "ready")
                except Exception:
                    self.store.update_graph_status(doc_id, doc_ver, "failed", "图谱同步失败，请稍后重试。")
                    raise
            else:
                self.store.update_graph_status(doc_id, doc_ver, "ready")
        for document_id in existing.keys() - expected.keys():
            self.repository.delete(document_id)
            self.store.complete_graph_deletion(document_id)
        self.repository.clean_orphans()

    def work(self):
        failed = False
        while not self.stopping.is_set():
            try:
                self.sync_once()
                failed = False
            except Exception:
                if not failed:
                    LOGGER.warning("Knowledge graph sync unavailable; scheduled retry will keep source data intact.")
                failed = True
            self.stopping.wait(10)

    def _authorized_snapshot(self, identity, library, role_code, document_id=None):
        """共用授权链：SQL scope 过滤 manifest → 仅授权且有效版本的子图 snapshot。

        view() 与 query() 必须共用本方法，避免复制两套权限过滤实现。
        """
        manifest = self.store.graph_manifest(identity, library, role_code)
        if document_id:
            manifest = [document for document in manifest if document["id"] == document_id]
            if not manifest:
                raise KnowledgeError(404, "资料不存在或当前账号无权访问。")
        if not self.repository:
            raise KnowledgeError(503, "知识图谱尚未启用。")
        try:
            docs, mentions, facts = self.repository.snapshot(
                [{"id": document["id"], "version": document["version"]} for document in manifest])
        except Exception as cause:
            raise KnowledgeError(503, "知识图谱暂时无法连接，请稍后刷新。") from cause
        if not self.store.all_still_active(identity, {(d["id"], d["version"]) for d in manifest}):
            raise KnowledgeError(409, "资料已更新，请刷新图谱。")
        return manifest, docs, mentions, facts

    def view(self, identity, library, role_code, query, document_id, limit):
        manifest, docs, mentions, facts = self._authorized_snapshot(identity, library, role_code, document_id)
        return graph_response(manifest, docs, mentions, facts, query, limit)

    def resolve_node(self, identity, library, role_code, node_id):
        """在调用方当前的授权子图中解析节点。

        仅接受服务端从图谱返回的节点 ID，不信任前端 label；节点不存在、
        无授权或非实体节点时统一返回 404，避免泄漏他人资料是否存在。
        """
        if not isinstance(node_id, str) or not node_id.startswith("e:"):
            raise KnowledgeError(404, "图谱对象不存在或当前账号无权访问。")
        manifest, docs, mentions, facts = self._authorized_snapshot(identity, library, role_code)
        built = _build_authorized_graph(manifest, docs, mentions, facts)
        node = built["nodes"].get(node_id)
        if node is None or node_id not in built["nodeIds"] or node.get("kind") != "entity":
            raise KnowledgeError(404, "图谱对象不存在或当前账号无权访问。")
        return {"id": node_id, "nodeId": node_id, "label": node["label"],
                "type": node["type"], "kind": node["kind"]}

    def _document_fallback(self, question, manifest, mentions, nodes, authorized_node_ids, sources):
        """问题没有明确业务编码、但点名了某份资料时，以该资料的实体为起点。

        只使用授权 manifest 中文件名命中问题的文档；不猜测编号、不跨文档取证据。
        返回 (matched_entities, focus_source_ids)。focus_source_ids 用于把路径限制在
        命中资料的来源边内，避免把其他文档的关系混入。
        """
        document_ids = {document["id"] for document in manifest
                        if _question_matches_filename(question, document["file_name"])}
        if not document_ids:
            return [], None
        matched = []
        seen = set()
        for row in mentions:
            if row["documentId"] not in document_ids:
                continue
            entity = row["entity"]
            entity_id = entity.get("id") if isinstance(entity, dict) else None
            node_id = "e:" + entity_id if entity_id else None
            if not node_id or node_id in seen:
                continue
            if node_id not in authorized_node_ids or node_id not in nodes:
                continue
            seen.add(node_id)
            node = nodes[node_id]
            matched.append({"kind": node["type"], "text": node["label"],
                            "normalized": node["label"], "entityId": entity_id,
                            "name": node["label"], "nodeId": node_id, "matched": True})
        # 单据/批次/物料/库位优先，保证业务链路的主实体先被展开。
        matched.sort(key=lambda item: (item["kind"] not in {"单据", "批次", "物料", "库位"},
                                       item["name"]))
        focus_sources = {source_id for source_id, source in sources.items()
                         if source.get("documentId") in document_ids}
        return matched, focus_sources

    def query(self, identity, library, role_code, question, hops=1, limit=DEFAULT_QUERY_LIMIT,
              start_nodes=None):
        """B1：在授权子图内，从问题实体或显式起点出发做最多 2 跳的 Fact 路径检索。

        不调用大模型；不使用全局图谱；Mention 不参与业务路径遍历。
        """
        question = question.strip() if isinstance(question, str) else ""
        try:
            hops = max(0, min(int(hops), MAX_QUERY_HOPS))
        except (TypeError, ValueError):
            hops = 1
        try:
            limit = max(1, min(int(limit), 300))
        except (TypeError, ValueError):
            limit = DEFAULT_QUERY_LIMIT

        empty = {"status": "ready", "question": question, "entities": [], "ambiguous": [],
                 "paths": [], "relations": [], "sources": [],
                 "stats": {"entityCandidates": 0, "matchedEntities": 0, "paths": 0,
                           "relations": 0, "sources": 0, "hops": hops, "limited": False},
                 "message": "未找到可识别的实体或明确关系。"}
        if not question or not self.repository:
            if not self.repository:
                raise KnowledgeError(503, "知识图谱尚未启用。")
            return empty

        manifest, docs, mentions, facts = self._authorized_snapshot(identity, library, role_code)
        built = _build_authorized_graph(manifest, docs, mentions, facts)
        nodes, sources = built["nodes"], built["sources"]
        authorized_node_ids = built["nodeIds"]

        # 单批次问题：禁止从目标批次经共享实体（物料/单据）绕到其他批次。
        # 多批次对比问题不做此限制。
        question_batches = set(BATCH.findall(question))
        target_batch = next(iter(question_batches)) if len(question_batches) == 1 else None
        blocked_batch_nodes = set()
        if target_batch:
            for node_id, node in nodes.items():
                if (node.get("kind") == "entity" and node.get("type") == "批次"
                        and node.get("label") != target_batch
                        and BATCH.fullmatch(str(node.get("label") or ""))):
                    blocked_batch_nodes.add(node_id)

        # 只在授权实体节点中匹配问题实体；显式起点必须由调用方先完成授权校验
        candidates = []
        focus_sources = None
        if start_nodes:
            matched, seen_starts = [], set()
            for node_id in start_nodes:
                if node_id in seen_starts:
                    continue
                if (node_id not in authorized_node_ids or node_id not in nodes
                        or not node_id.startswith("e:")):
                    raise KnowledgeError(404, "图谱对象不存在或当前账号无权访问。")
                seen_starts.add(node_id)
                node = nodes[node_id]
                matched.append({"kind": node["type"], "text": node["label"],
                                "normalized": node["label"], "entityId": node_id[2:],
                                "name": node["label"], "nodeId": node_id, "matched": True})
            entity_candidate_count = len(matched)
            ambiguous = []
        else:
            candidates = extract_question_entities(question)
            authorized_entity_ids = {nid for nid in authorized_node_ids if nid.startswith("e:")}
            matched = []
            for candidate in candidates:
                node_id = "e:" + candidate["entityId"]
                if node_id in authorized_entity_ids and node_id in nodes:
                    item = dict(candidate)
                    item["matched"] = True
                    item["name"] = nodes[node_id]["label"]
                    item["nodeId"] = node_id
                    matched.append(item)
            entity_candidate_count = len(candidates)

            # 歧义：同一文本匹配到多个不同实体类型/ID，不静默合并
            ambiguity_groups = {}
            for item in matched:
                ambiguity_groups.setdefault(item["text"], set()).add(item["entityId"])
            ambiguous = [{"text": text, "entityIds": sorted(ids)}
                         for text, ids in sorted(ambiguity_groups.items()) if len(ids) > 1]

            # 回退：问题没有明确业务编码，但点名了资料（如“生产领料记录”）。
            # 只在该资料授权来源内展开，不伪造编号，不跨资料取证据。
            focus_sources = None
            if not matched:
                matched, focus_sources = self._document_fallback(
                    question, manifest, mentions, nodes, authorized_node_ids, sources)
                entity_candidate_count = len(matched)
                if focus_sources:
                    # 资料级回退会从多个记录实体同时出发；适度提高内部路径上限，
                    # 避免靠后的记录（如第 3 条领料记录）被前几条记录挤掉。
                    limit = max(limit, min(300, len(matched) * 8))

        # 邻接表：只使用 Fact 边（Mention 不参与业务路径遍历）
        adjacency = {}
        for edge in built["edges"]:
            if edge["kind"] != "fact":
                continue
            if focus_sources is not None and not any(
                    source_id in focus_sources for source_id in edge["sourceIds"]):
                continue
            adjacency.setdefault(edge["source"], []).append((edge["target"], edge))
            adjacency.setdefault(edge["target"], []).append((edge["source"], edge))
        for key in adjacency:
            adjacency[key].sort(key=lambda pair: pair[1]["id"] + pair[0])

        def hop(edge, from_node, to_node):
            source_ids = [sid for sid in edge["sourceIds"] if sid in sources]
            return {
                "edgeId": edge["id"],
                "factId": edge["factIds"][0] if edge["factIds"] else edge["id"],
                "factIds": list(edge["factIds"]),
                "subjectId": edge["subjectId"], "subjectName": edge["subjectName"],
                "predicate": edge["label"],
                "objectId": edge["objectId"], "objectName": edge["objectName"],
                "direction": "out" if edge["source"] == from_node else "in",
                "fromNode": from_node, "toNode": to_node,
                "sourceIds": source_ids,
                "sources": [sources[sid] for sid in source_ids],
            }

        start_nodes = list(dict.fromkeys(item["nodeId"] for item in matched))
        paths, relation_map, used_source_ids, seen_paths = [], {}, [], set()
        for start in start_nodes:
            if hops <= 0:
                continue
            queue = [(start, [], {start})]
            while queue and len(paths) < limit:
                current, hop_list, visited = queue.pop(0)
                if len(hop_list) >= hops:
                    continue
                for nxt, edge in adjacency.get(current, []):
                    if nxt in visited or nxt in blocked_batch_nodes:
                        continue
                    new_hops = hop_list + [hop(edge, current, nxt)]
                    node_chain = [start] + [h["toNode"] for h in new_hops]
                    path_source_ids = list(dict.fromkeys(sid for h in new_hops for sid in h["sourceIds"]))
                    path_fact_ids = [h["factId"] for h in new_hops]
                    path_sources = [sources[sid] for sid in path_source_ids]
                    path_key = (tuple(node_chain), tuple(path_fact_ids))
                    if path_key in seen_paths:
                        continue
                    seen_paths.add(path_key)
                    paths.append({
                        "pathId": stable_path_id(node_chain, path_fact_ids, path_sources),
                        "nodes": node_chain,
                        "nodeIds": list(node_chain),
                        "edgeIds": [h["edgeId"] for h in new_hops],
                        "factIds": path_fact_ids,
                        "relations": new_hops,
                        "sourceIds": path_source_ids,
                        "sources": path_sources,
                    })
                    for h in new_hops:
                        key = (h["factId"], h["fromNode"], h["toNode"])
                        if key not in relation_map:
                            relation_map[key] = h
                    for sid in path_source_ids:
                        if sid not in used_source_ids:
                            used_source_ids.append(sid)
                    if len(paths) >= limit:
                        break
                    queue.append((nxt, new_hops, visited | {nxt}))

        limited = len(paths) >= limit
        result = {
            "status": "ready", "question": question,
            "entities": matched, "ambiguous": ambiguous,
            "paths": paths, "relations": list(relation_map.values()),
            "sources": [sources[sid] for sid in used_source_ids],
            "stats": {"entityCandidates": entity_candidate_count, "matchedEntities": len(matched),
                      "paths": len(paths), "relations": len(relation_map),
                      "sources": len(used_source_ids), "hops": hops, "limited": limited},
            "message": "" if paths else "未找到明确关系。",
        }
        return result


def graph_response(manifest, docs, mentions, facts, query, limit):
    # 与 query() 共用同一套授权子图构建逻辑（来源授权过滤 + 节点授权过滤）
    built = _build_authorized_graph(manifest, docs, mentions, facts)
    nodes, sources = built["nodes"], built["sources"]
    filtered_edges = built["edges"]

    # Candidates are now restricted to nodes that are reachable through
    # authorised edges only. We still keep the original nodes dict for labels,
    # but the "candidates" set will be limited to authorised node ids only.
    candidates = built["nodeIds"]

    # --- Keyword filter (B6-safe) ---
    # The query is applied ONLY to the already-authorised graph above.  We never
    # search the global/Neo4j graph, so no unauthorised node, relation, file name
    # or count can leak into the result.  A node/edge survives only if it is
    # backed by an authorised, version-valid source that was returned by snapshot.
    if query and query.strip():
        needle = query.strip().lower()
        matched = set()
        # 1. Match authorised node labels (entity names / document file names).
        for key in candidates:
            if needle in str(nodes.get(key, {}).get("label", "")).lower():
                matched.add(key)
        # 2. Also match authorised source excerpts, but only attribute a hit to
        #    the endpoints of edges that are backed by that authorised source.
        for edge in filtered_edges:
            for sid in edge["sourceIds"]:
                excerpt = sources.get(sid, {}).get("excerpt", "")
                if needle in str(excerpt).lower():
                    matched.add(edge["source"])
                    matched.add(edge["target"])
        # 3. Keep matched nodes plus their directly-connected neighbours so the
        #    matched entities' relationships stay visible.  One hop only; every
        #    neighbour is still an authorised node reachable via an authorised edge.
        keyword_candidates = set(matched)
        for edge in filtered_edges:
            if edge["source"] in matched:
                keyword_candidates.add(edge["target"])
            if edge["target"] in matched:
                keyword_candidates.add(edge["source"])
        candidates = keyword_candidates

    # Re‑compute degree *only* from the filtered edges.
    degree = {key: 0 for key in candidates}
    for edge in filtered_edges:
        if edge["source"] in degree and edge["target"] in degree:
            weight = 3 if edge["kind"] == "fact" else 1
            degree[edge["source"]] += weight
            degree[edge["target"]] += weight

    # Choose the top‑`limit` candidates by filtered degree (break tie by label).
    chosen = set(sorted(candidates, key=lambda key: (-degree[key], nodes[key]["label"]))[:limit])

    # Visible edges are those kept edges whose both ends are in chosen.
    visible_edges = sorted((edge for edge in filtered_edges if edge["source"] in chosen and edge["target"] in chosen),
                           key=lambda edge: (edge["kind"] != "fact", edge["id"]))[:1600]

    # --- Compute stats based on final filtered edges and chosen nodes ---
    # Relations: total visible edges (fact + mention)
    # BusinessRelations: fact-only edges
    # Entities: entity kind nodes in the chosen set (excluding document nodes)
    relations_count = sum(1 for edge in filtered_edges if edge["kind"] in ("fact", "mention"))
    business_relations_count = sum(1 for edge in filtered_edges if edge["kind"] == "fact")
    entities_count = sum(1 for key in chosen if nodes.get(key, {}).get("kind") == "entity")

    totals = {"documents": len(manifest), "syncedDocuments": len(docs),
              "entities": entities_count, "relations": relations_count,
              "businessRelations": business_relations_count}

    result = {"status": "ready" if len(docs) == len(manifest) else "syncing", "nodes": [], "edges": [], "sources": [],
              "documents": [{"id": d["id"], "fileName": d["file_name"], "version": d["version"]} for d in manifest],
              "stats": totals, "lastSyncedAt": max((d["syncedAt"] for d in docs), default=None),
              "truncated": len(candidates) > limit or len(mentions) >= ROW_LIMIT or len(facts) >= ROW_LIMIT}

    def finish():
        # Build the set of authorized source IDs from the sources dictionary.
        # The sources dict is already keyed by chunk_id; its keys are the
        # chunk IDs that passed the SQLite ACL + version + may_read check.
        authorized_source_ids = set(sources.keys())

        # Filter every visible edge's sourceIds to only those that are
        # authorized for the current user.  If at least one authorized
        # source remains, keep the fact; otherwise drop it from visible_edges.
        filtered_edges = []
        for edge in visible_edges:
            valid_source_ids = [sid for sid in edge["sourceIds"] if sid in authorized_source_ids]
            if valid_source_ids:                     # at least one authorized source → keep the fact
                edge = dict(edge)                  # shallow copy so we don't mutate the original
                edge["sourceIds"] = valid_source_ids
                filtered_edges.append(edge)
            # if no authorized source, drop the edge entirely

        # Re‑compute degree from the filtered edges only, so that the
        # returned degree never counts relationships that belong to other
        # users or to documents the current user cannot read.
        degree_filtered = {key: 0 for key in chosen}
        for edge in filtered_edges:
            if edge["source"] in degree_filtered and edge["target"] in degree_filtered:
                weight = 3 if edge["kind"] == "fact" else 1
                degree_filtered[edge["source"]] += weight
                degree_filtered[edge["target"]] += weight

        # Re‑compute the "used" set from the filtered edges' sourceIds.
        used = {key for edge in filtered_edges for key in edge["sourceIds"]}
        result.update(nodes=[{**nodes[key], "degree": degree_filtered[key]} for key in sorted(chosen)],
                      edges=filtered_edges, sources=[sources[key] for key in sorted(used)])

    finish()
    # Stay below the existing 1 MB authenticated proxy response bound.
    while len(json.dumps(result, ensure_ascii=False).encode()) > 850 * 1024 and visible_edges:
        visible_edges = visible_edges[:max(0, len(visible_edges) * 4 // 5)]
        result["truncated"] = True
        finish()
    return result
