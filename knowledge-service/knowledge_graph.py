import json
import logging
import os
import threading
from datetime import datetime, timezone

from neo4j import GraphDatabase

from graph_extract import extract_graph, signature
from storage import KnowledgeError


LOGGER = logging.getLogger(__name__)
ROW_LIMIT = 10000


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

    def sync_once(self):
        manifest = self.store.graph_manifest()
        expected = {document["id"]: signature(document) for document in manifest}
        existing = self.repository.manifest()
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
                except Exception as cause:
                    self.store.update_graph_status(doc_id, doc_ver, "failed", str(cause))
                    raise cause
            else:
                self.store.update_graph_status(doc_id, doc_ver, "ready")
        for document_id in existing.keys() - expected.keys():
            self.repository.delete(document_id)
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

    def view(self, identity, library, role_code, query, document_id, limit):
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
        result = graph_response(manifest, docs, mentions, facts, query, limit)
        if not self.store.all_still_active(identity, {(d["id"], d["version"]) for d in manifest}):
            raise KnowledgeError(409, "资料已更新，请刷新图谱。")
        return result


def graph_response(manifest, docs, mentions, facts, query, limit):
    documents = {d["id"]: d for d in docs}
    nodes, edges, sources = {}, {}, {}

    def source(row):
        chunk, document = row["chunk"], documents[row["documentId"]]
        key = chunk["id"]
        sources[key] = {"id": key, "documentId": document["id"], "fileName": document["fileName"],
                        "version": document["version"], "location": chunk["location"], "excerpt": chunk["text"][:850]}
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
                                      "kind": "fact", "sourceIds": []})
        source_id = source(row)
        if source_id not in edge["sourceIds"]:
            edge["sourceIds"].append(source_id)
    totals = {"documents": len(manifest), "syncedDocuments": len(docs),
              "entities": sum(n["kind"] == "entity" for n in nodes.values()), "relations": len(edges),
              "businessRelations": sum(e["kind"] == "fact" for e in edges.values())}
    candidates = set(nodes)
    if query.strip():
        term = query.strip().casefold()
        candidates = {key for key, node in nodes.items() if term in node["label"].casefold()}
        for _ in range(2):
            candidates |= {end for edge in edges.values() if edge["source"] in candidates or edge["target"] in candidates
                           for end in (edge["source"], edge["target"])}
    degree = {key: 0 for key in candidates}
    for edge in edges.values():
        if edge["source"] in degree and edge["target"] in degree:
            weight = 3 if edge["kind"] == "fact" else 1
            degree[edge["source"]] += weight
            degree[edge["target"]] += weight
    chosen = set(sorted(candidates, key=lambda key: (-degree[key], nodes[key]["label"]))[:limit])
    visible_edges = sorted((edge for edge in edges.values() if edge["source"] in chosen and edge["target"] in chosen),
                           key=lambda edge: (edge["kind"] != "fact", edge["id"]))[:1600]
    result = {"status": "ready" if len(docs) == len(manifest) else "syncing", "nodes": [], "edges": [], "sources": [],
              "documents": [{"id": d["id"], "fileName": d["file_name"], "version": d["version"]} for d in manifest],
              "stats": totals, "lastSyncedAt": max((d["syncedAt"] for d in docs), default=None),
              "truncated": len(candidates) > limit or len(mentions) >= ROW_LIMIT or len(facts) >= ROW_LIMIT}

    def finish():
        used = {key for edge in visible_edges for key in edge["sourceIds"]}
        result.update(nodes=[{**nodes[key], "degree": degree[key]} for key in sorted(chosen)],
                      edges=visible_edges, sources=[sources[key] for key in sorted(used)])

    finish()
    # Stay below the existing 1 MB authenticated proxy response bound.
    while len(json.dumps(result, ensure_ascii=False).encode()) > 850 * 1024 and visible_edges:
        visible_edges = visible_edges[:max(0, len(visible_edges) * 4 // 5)]
        result["truncated"] = True
        finish()
    return result
