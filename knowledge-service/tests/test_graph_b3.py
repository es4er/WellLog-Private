"""B3：HybridRAG 双路检索、RRF 融合、统一 evidence 的单元测试。

使用 FakeModels / FakeEngine / MemoryRepository 替身，不调用真实模型或收费 API。
"""
import io
import sqlite3
import tempfile
import time
import unittest
import zipfile
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from knowledge_graph import KnowledgeGraph
from main import create_app
from models import Settings
from rag import (
    HYBRID_TOP_K, answer_from_hybrid, graph_records_from_query,
    rrf_fuse, vector_records_from_search,
)
from storage import Identity, KnowledgeError, KnowledgeStore
from test_graph import MemoryRepository


@dataclass(frozen=True)
class _Settings:
    mode: str = "local"
    embedding_model: str = "test-embedding"


class FakeModels:
    def __init__(self, result=None, fail=False):
        self.settings = _Settings()
        self.fail = fail
        self.result = result or {"answer": "依据资料回答。[S1]", "status": "answered",
                                 "citation_ids": ["S1"]}
        self.answer_calls = []
        self.embed_calls = []

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence, "user": user})
        if self.fail:
            raise __import__("models").ModelError("模型不可用")
        return self.result

    def embed(self, texts):
        self.embed_calls.append(tuple(texts))
        return [(1.0, 0.0) for _ in texts]


class FakeEngine:
    def __init__(self, results=None, fail=False, models=None):
        self.results = results or []
        self.fail = fail
        self.models = models
        self.search_calls = []
        self.chat_calls = []

    def search(self, identity, library, query, role_code=None):
        self.search_calls.append((identity, library, query, role_code))
        if self.fail:
            raise KnowledgeError(503, "向量检索不可用")
        return self.results

    def chat(self, *args, **kwargs):
        self.chat_calls.append((args, kwargs))
        return {"answer": "向量答案 [S1]", "status": "answered"}


class GraphStub:
    def __init__(self, result=None, fail=False, repository=True):
        self.result = result if result is not None else {"status": "ready", "relations": [], "paths": [], "ambiguous": []}
        self.fail = fail
        self.repository = object() if repository else None
        self.query_calls = []

    def query(self, identity, library, role_code, question, hops=1):
        self.query_calls.append((identity, library, role_code, question, hops))
        if self.fail:
            raise KnowledgeError(503, "图谱不可用")
        return self.result


def make_docx(rows):
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">',
             '<w:body>']
    num_cols = max(len(row) for row in rows) if rows else 1
    parts.append('<w:tbl><w:tblPr/><w:tblGrid>')
    parts.extend('<w:gridCol w:w="6000"/>' for _ in range(num_cols))
    parts.append('</w:tblGrid>')
    for row in rows:
        parts.append('<w:tr>')
        for cell in row:
            parts.append('<w:tc><w:p><w:r><w:t>' + cell + '</w:t></w:r></w:p></w:tc>')
        parts.append('</w:tr>')
    parts.append('</w:tbl></w:body></w:document>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", "\n".join(parts).encode("utf-8"))
    buffer.seek(0)
    return buffer.read()


def vector_row(document_id="d1", version=1, location="第 1 行", content="物料最低库存为 20 件。",
               file_name="doc.md", score=0.9):
    return (score, {"document_id": document_id, "version": version, "location": location,
                    "content": content, "file_name": file_name, "distance": 1 - score})


def sqlite_vector_row(document_id="d1", version=1, location="第 1 行",
                      content="物料最低库存为 20 件。", file_name="doc.md", score=0.9):
    """返回真实的 sqlite3.Row，复现 KnowledgeStore.candidates 的返回类型。"""
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        connection.execute(
            "CREATE TABLE chunks (document_id TEXT, version INTEGER, location TEXT, "
            "content TEXT, file_name TEXT, distance REAL)"
        )
        connection.execute(
            "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?)",
            (document_id, version, location, content, file_name, 1 - score),
        )
        return score, connection.execute("SELECT * FROM chunks").fetchone()
    finally:
        connection.close()


def graph_rel(fact_id="f1", subject="B20260706009", predicate="属于物料", obj="WATER-JOINT",
              source_ids=None, sources=None, subject_id="sid", object_id="oid"):
    sources = sources or [{"id": "c1", "documentId": "d1", "fileName": "rel.docx",
                           "version": 1, "location": "表格1 第2行", "excerpt": "批次对应物料原文"}]
    source_ids = source_ids if source_ids is not None else [s["id"] for s in sources]
    return {"factId": fact_id, "factIds": [fact_id], "subjectId": subject_id,
            "subjectName": subject, "predicate": predicate, "objectId": object_id,
            "objectName": obj, "fromNode": "e:" + subject_id, "toNode": "e:" + object_id,
            "sourceIds": source_ids, "sources": sources}


def graph_result(relations=None, paths=None, ambiguous=None):
    relations = relations or []
    paths = paths or [{"nodes": [], "relations": relations, "sourceIds": [], "sources": []}]
    return {"status": "ready", "relations": relations, "paths": paths,
            "ambiguous": ambiguous or [], "entities": [], "sources": [], "message": ""}


class _StoreProxy:
    """测试用 store 代理：可控 all_still_active，其余透传真实 store。"""

    def __init__(self, real, active):
        self._real = real
        self._active = active

    def all_still_active(self, identity, sources):
        return self._active(identity, sources)

    def __getattr__(self, name):
        return getattr(self._real, name)


class B3Test(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.inventory = Identity("inventory", "read", ("INVENTORY",))
        # 默认允许来源复检通过；失效场景由具体测试覆盖
        self.active_override = lambda identity, sources: True

    def make_engine_graph(self, vector_results=None, graph_result_value=None,
                          vector_fail=False, graph_fail=False, graph_repo=True, answer_result=None):
        models = FakeModels(result=answer_result)
        engine = FakeEngine(results=vector_results or [], fail=vector_fail, models=models)
        graph = GraphStub(result=graph_result_value or graph_result(), fail=graph_fail,
                          repository=graph_repo)
        return models, engine, graph

    def call(self, store, models, engine, graph, question="批次对应什么物料？"):
        proxy = _StoreProxy(store, self.active_override)
        return answer_from_hybrid(proxy, engine, graph, self.inventory, "all", "INVENTORY",
                                  question, question)

    # ---- 1. 两路均有证据正常融合 ----
    def test_both_sources_fused(self):
        gr = graph_result([graph_rel()])
        answer = {"answer": "依据图谱与文档回答。[S1][S2]", "status": "answered",
                  "citation_ids": ["S1", "S2"]}
        models, engine, graph = self.make_engine_graph([vector_row()], gr, answer_result=answer)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "complete")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.answer_calls), 1)
        self.assertEqual(len(engine.search_calls), 1)
        self.assertEqual(len(graph.query_calls), 1)
        types = {c["sourceType"] for c in result["citations"]}
        self.assertIn("vector", types)
        self.assertIn("graph", types)

    # ---- 2/3. 单路有证据 ----
    def test_vector_only(self):
        models, engine, graph = self.make_engine_graph([vector_row()], graph_result())
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "complete")
        self.assertEqual(result["status"], "answered")
        self.assertTrue(all(c["sourceType"] == "vector" for c in result["citations"]))

    def test_graph_only(self):
        gr = graph_result([graph_rel()])
        models, engine, graph = self.make_engine_graph([], gr)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "complete")
        self.assertTrue(all(c["sourceType"] == "graph" for c in result["citations"]))

    # ---- 4. 两路均无证据 ----
    def test_no_evidence(self):
        models, engine, graph = self.make_engine_graph([], graph_result())
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(len(models.answer_calls), 0)

    # ---- 5/6. 一路不可用 ----
    def test_vector_unavailable(self):
        gr = graph_result([graph_rel()])
        models, engine, graph = self.make_engine_graph([], gr, vector_fail=True)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "partial")
        self.assertEqual(result["retrievalDetails"]["vector"]["status"], "unavailable")
        self.assertEqual(result["status"], "answered")

    def test_graph_unavailable(self):
        models, engine, graph = self.make_engine_graph([vector_row()], graph_result(),
                                                       graph_repo=False)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "partial")
        self.assertEqual(result["retrievalDetails"]["graph"]["status"], "unavailable")
        self.assertEqual(result["status"], "answered")

    # ---- 7. 两路均不可用 ----
    def test_both_unavailable(self):
        models, engine, graph = self.make_engine_graph([], graph_result(),
                                                       vector_fail=True, graph_fail=True)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "unavailable")
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["retrievalDetails"]["vector"]["status"], "unavailable")
        self.assertEqual(result["retrievalDetails"]["graph"]["status"], "unavailable")
        self.assertEqual(len(models.answer_calls), 0)

    # ---- 8. 一路不可用、另一路无证据 ----
    def test_unavailable_and_no_evidence(self):
        models, engine, graph = self.make_engine_graph([], graph_result(), vector_fail=True)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["retrievalStatus"], "partial")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(len(models.answer_calls), 0)

    # ---- 9. Vector 代理键去重 ----
    def test_vector_dedup(self):
        rows = [vector_row(content="相同内容"), vector_row(content="相同内容")]
        records = vector_records_from_search(rows)
        self.assertEqual(len(records), 1)

    # ---- 9a. 真实 sqlite3.Row 输入兼容 ----
    def test_vector_records_from_sqlite_row(self):
        row = sqlite_vector_row(document_id="row-doc", version=3,
                                location="表格1 第2行", content="真实 Row 内容",
                                file_name="row.docx", score=0.77)
        records = vector_records_from_search([row])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["sourceType"], "vector")
        self.assertEqual(records[0]["documentId"], "row-doc")
        self.assertEqual(records[0]["fileName"], "row.docx")
        self.assertEqual(records[0]["version"], 3)
        self.assertEqual(records[0]["location"], "表格1 第2行")
        self.assertEqual(records[0]["excerpt"], "真实 Row 内容")
        self.assertEqual(records[0]["score"], 0.77)
        self.assertEqual(records[0]["dedupKey"],
                         ("row-doc", 3, "表格1 第2行", "真实 Row 内容"))

    # ---- 9a2. 真实 KnowledgeStore.candidates 返回 sqlite3.Row 并可转换 ----
    def test_vector_records_from_store_candidates(self):
        raw = "批次 B20260706009 对应物料 WATER-JOINT。".encode("utf-8")
        doc = self.store.submit(self.inventory, None, "personal", "real.txt",
                                "text/plain", raw, None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks("real.txt", raw)
        self.store.publish(job, "test-embedding",
                           [(loc, txt, pack_vector((1.0, 0.0))) for loc, txt in chunks])
        rows = list(self.store.candidates(self.inventory, "personal", "test-embedding",
                                          pack_vector((1.0, 0.0))))
        self.assertTrue(rows)
        self.assertIsInstance(rows[0], sqlite3.Row)
        records = vector_records_from_search([(1 - row["distance"], row) for row in rows])
        self.assertTrue(records)
        self.assertEqual(records[0]["documentId"], doc["id"])
        self.assertEqual(records[0]["fileName"], "real.txt")
        self.assertEqual(records[0]["version"], 1)
        self.assertTrue(records[0]["excerpt"])

    # ---- 9b. dict 输入保持兼容 ----
    def test_vector_records_from_dict_still_compatible(self):
        records = vector_records_from_search([vector_row(document_id="dict-doc",
                                                          version=2, file_name="dict.md")])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["documentId"], "dict-doc")
        self.assertEqual(records[0]["fileName"], "dict.md")
        self.assertEqual(records[0]["version"], 2)

    # ---- 9c. sqlite3.Row 向量证据 + 多来源图谱证据可融合 ----
    def test_hybrid_sqlite_row_vector_and_multi_source_graph_fused(self):
        vector_result = sqlite_vector_row(document_id="v-doc", version=1,
                                          location="第 1 行", content="向量证据",
                                          file_name="vector.md")
        sources = [
            {"id": "c1", "documentId": "g-doc-1", "fileName": "graph-a.md", "version": 1,
             "location": "表格1 第2行", "excerpt": "图谱来源一"},
            {"id": "c2", "documentId": "g-doc-2", "fileName": "graph-b.md", "version": 1,
             "location": "表格1 第3行", "excerpt": "图谱来源二"},
        ]
        gr = graph_result([graph_rel(sources=sources, source_ids=["c1", "c2"])])
        answer = {"answer": "依据两路证据回答。[S1][S2]", "status": "answered",
                  "citation_ids": ["S1", "S2"]}
        models, engine, graph = self.make_engine_graph([vector_result], gr,
                                                       answer_result=answer)
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["retrievalStatus"], "complete")
        self.assertEqual({c["sourceType"] for c in result["citations"]},
                         {"vector", "graph"})
        graph_citation = next(c for c in result["citations"] if c["sourceType"] == "graph")
        self.assertEqual(len(graph_citation["sources"]), 2)
        self.assertEqual({s["id"] for s in graph_citation["sources"]}, {"c1", "c2"})

    # ---- 10. 同资料不同 Chunk 不合并 ----
    def test_different_chunks_not_merged(self):
        rows = [vector_row(location="第 1 行", content="内容一"),
                vector_row(location="第 2 行", content="内容二")]
        records = vector_records_from_search(rows)
        self.assertEqual(len(records), 2)

    # ---- 11. 同 Fact 多路径合并 ----
    def test_same_fact_multi_path_merge(self):
        r1 = graph_rel()
        r2 = graph_rel(source_ids=["c2"], sources=[{"id": "c2", "documentId": "d2",
                                                    "fileName": "rel2.docx", "version": 1,
                                                    "location": "表格1 第2行", "excerpt": "来源二"}])
        relations = [r1, r2]
        paths = [{"nodes": [], "relations": [r1], "sourceIds": ["c1"], "sources": [r1["sources"][0]]},
                 {"nodes": [], "relations": [r2], "sourceIds": ["c2"], "sources": r2["sources"]}]
        records = graph_records_from_query(graph_result(relations, paths))
        self.assertEqual(len(records), 1)
        self.assertEqual(len(records[0]["sources"]), 2)
        self.assertEqual(len(records[0]["sourceIds"]), 2)

    # ---- 12. Graph 多来源完整保留 ----
    def test_graph_multi_source_preserved(self):
        sources = [
            {"id": "c1", "documentId": "d1", "fileName": "a.docx", "version": 1,
             "location": "表格1 第2行", "excerpt": "来源一"},
            {"id": "c2", "documentId": "d2", "fileName": "b.docx", "version": 1,
             "location": "表格1 第2行", "excerpt": "来源二"},
        ]
        gr = graph_result([graph_rel(sources=sources, source_ids=["c1", "c2"])])
        models, engine, graph = self.make_engine_graph([], gr)
        result = self.call(self.store, models, engine, graph)
        graph_citation = next(c for c in result["citations"] if c["sourceType"] == "graph")
        self.assertEqual(len(graph_citation["sources"]), 2)
        self.assertEqual(len(graph_citation["sourceIds"]), 2)

    # ---- 13. Chunk 与 Fact 不跨类型合并 ----
    def test_no_cross_type_merge(self):
        v_records = vector_records_from_search([vector_row(document_id="d1", version=1)])
        g_records = graph_records_from_query(graph_result([graph_rel()]))
        fused = rrf_fuse(v_records, g_records)
        self.assertEqual(len(fused), 2)
        self.assertEqual({r["sourceType"] for r in fused}, {"vector", "graph"})

    # ---- 14. RRF 排名计算 ----
    def test_rrf_ranking(self):
        r1 = _vr("d1", 1, "L1", "A", 0.9, 1)
        r2 = _vr("d2", 1, "L2", "B", 0.8, 2)
        g1 = _gr("f1", 1)
        fused = rrf_fuse([r1, r2], [g1])
        self.assertEqual(fused[0]["sourceType"], "graph")  # rank1 graph RRF > vector rank2

    # ---- 15. RRF 不使用 Graph 占位 score ----
    def test_rrf_ignores_graph_score(self):
        gr = graph_result([graph_rel()])
        records = graph_records_from_query(gr)
        self.assertTrue(all(r["score"] is None for r in records))

    # ---- 16. 最终 Top-K ----
    def test_top_k(self):
        rows = [vector_row(document_id=f"d{i}", content=f"内容{i}") for i in range(20)]
        models, engine, graph = self.make_engine_graph(rows, graph_result())
        result = self.call(self.store, models, engine, graph)
        evidence = models.answer_calls[0]["evidence"]
        self.assertLessEqual(len(evidence), HYBRID_TOP_K)

    # ---- 17. 字符预算 ----
    def test_evidence_budget(self):
        rows = [vector_row(document_id=f"d{i}", content="内容" * 2000) for i in range(4)]
        models, engine, graph = self.make_engine_graph(rows, graph_result())
        result = self.call(self.store, models, engine, graph)
        evidence = models.answer_calls[0]["evidence"]
        total = sum(len(e["title"]) + len(e["locator"]) + len(e["text"]) for e in evidence)
        self.assertLessEqual(total, 6500)

    # ---- 18/19. S-ID 重分配与 citations 映射 ----
    def test_sid_remap_and_citations(self):
        gr = graph_result([graph_rel()])
        models, engine, graph = self.make_engine_graph([vector_row()], gr)
        result = self.call(self.store, models, engine, graph)
        ids = [c["id"] for c in result["citations"]]
        self.assertEqual(ids, sorted(set(ids)))
        self.assertTrue(all(i.startswith("S") for i in ids))
        self.assertTrue(all(c["sourceType"] for c in result["citations"]))

    # ---- 20. Graph 来源版本更新后旧证据不返回 ----
    def test_stale_graph_source(self):
        doc = self.store.submit(self.inventory, None, "personal", "rel.docx",
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                make_docx([["批次编号", "物料名称"], ["B20260706009", "WATER-JOINT"]]), None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks("rel.docx", make_docx([["批次编号", "物料名称"], ["B20260706009", "WATER-JOINT"]]))
        self.store.publish(job, "test", [(loc, txt, pack_vector((1.0, 0.0))) for loc, txt in chunks])
        old_version = 1  # 发布后的有效版本
        # 替换为新版本
        plain = "普通描述".encode("utf-8")
        self.store.submit(self.inventory, doc["id"], None, "rel.md", "text/markdown", plain, None)
        job2 = self.store.claim(time.time())
        chunks2 = extract_chunks("rel.md", plain)
        self.store.publish(job2, "test", [(loc, txt, pack_vector((1.0, 0.0))) for loc, txt in chunks2])
        sources = [{"id": "c1", "documentId": doc["id"], "fileName": "rel.docx",
                    "version": old_version, "location": "表格1 第2行", "excerpt": "原文"}]
        gr = graph_result([graph_rel(source_ids=["c1"], sources=sources)])
        models, engine, graph = self.make_engine_graph([], gr)
        # 版本已更新：复检必须失败，旧证据不返回
        self.active_override = lambda identity, sources: False
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["status"], "insufficient_evidence")

    # ---- 21. 删除来源后旧关系不返回 ----
    def test_deleted_source(self):
        sources = [{"id": "c1", "documentId": "nonexistent", "fileName": "gone.docx",
                    "version": 1, "location": "表格1 第2行", "excerpt": "原文"}]
        gr = graph_result([graph_rel(source_ids=["c1"], sources=sources)])
        models, engine, graph = self.make_engine_graph([], gr)
        self.active_override = lambda identity, sources: False
        result = self.call(self.store, models, engine, graph)
        self.assertEqual(result["status"], "insufficient_evidence")

    # ---- 22. 未授权来源不进入 evidence ----
    def test_unauthorized_not_in_evidence(self):
        # 使用真实 B1 授权链：admin 的 personal 文档对 inventory 不可见
        admin = Identity("admin", "write", ("ADMIN",))
        raw = make_docx([["批次编号", "物料名称"], ["B20260706009", "SECRET-MATERIAL"]])
        doc = self.store.submit(admin, None, "personal", "secret.docx",
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                raw, None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks("secret.docx", raw)
        self.store.publish(job, "test", [(loc, txt, pack_vector((1.0, 0.0))) for loc, txt in chunks])
        real_graph = KnowledgeGraph(self.store, MemoryRepository())
        real_graph.sync_once()
        gr = real_graph.query(self.inventory, "all", "INVENTORY", "B20260706009 对应什么物料", hops=2)
        models = FakeModels()
        engine = FakeEngine(results=[], models=models)
        result = answer_from_hybrid(_StoreProxy(self.store, self.active_override), engine,
                                    real_graph, self.inventory, "all", "INVENTORY",
                                    "B20260706009 对应什么物料", "B20260706009 对应什么物料")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(len(models.answer_calls), 0)

    # ---- 23/24. 单独模式回归 ----
    def test_vector_mode_untouched(self):
        from rag import KnowledgeEngine
        models = FakeModels()
        engine = KnowledgeEngine(self.store, models)
        self.assertIsNotNone(engine.chat)
        self.assertIsNotNone(engine.search)

    def test_graph_mode_untouched(self):
        from rag import answer_from_graph
        gr = graph_result([graph_rel()])
        models, engine, graph = self.make_engine_graph([], gr)
        result = answer_from_graph(self.store, models, self.inventory, "q", gr)
        self.assertEqual(result["retrievalMode"], "graph")

    # ---- 25. 单路失败不标 complete ----
    def test_partial_not_complete(self):
        gr = graph_result([graph_rel()])
        models, engine, graph = self.make_engine_graph([], gr, vector_fail=True)
        result = self.call(self.store, models, engine, graph)
        self.assertNotEqual(result["retrievalStatus"], "complete")
        self.assertEqual(result["retrievalStatus"], "partial")


class B3HttpStatusTest(unittest.TestCase):
    """验证 /chat Hybrid 分支把两路不可用的 status=unavailable 转为真正 HTTP 503，
    且 partial / insufficient_evidence 保持原行为。"""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        cfg = Settings(
            "test-private-knowledge-sidecar-key-123",
            Path(self.folder.name) / "http.sqlite3",
            "http://127.0.0.1:1", "test-embedding", "test-chat", "", "", 5, 1024 * 1024,
        )
        self.models = FakeModels()
        self.app = create_app(cfg, self.models, graph_repository=False)
        self.client = TestClient(self.app)
        self.headers = {
            "X-Knowledge-Key": "test-private-knowledge-sidecar-key-123",
            "X-Knowledge-User": "inventory",
            "X-Knowledge-System-Access": "read",
            "X-Knowledge-Roles": "INVENTORY",
        }
        self.payload = {"question": "批次对应什么物料？", "library": "all",
                        "retrievalMode": "hybrid"}

    def _post(self):
        return self.client.post("/chat", json=self.payload, headers=self.headers)

    @staticmethod
    def _result(status, retrieval_status, details, message=""):
        return {"answer": "答案", "status": status, "citations": [], "mode": "local",
                "retrievalMode": "hybrid", "retrievalStatus": retrieval_status,
                "retrievalDetails": details, "message": message}

    # ---- 两路不可用 → HTTP 503 ----
    def test_both_unavailable_http_503(self):
        details = {"vector": {"status": "unavailable"}, "graph": {"status": "unavailable"}}
        canned = self._result("unavailable", "unavailable", details, "向量与图谱检索均不可用。")
        with patch("main.answer_from_hybrid", return_value=canned):
            response = self._post()
        self.assertEqual(response.status_code, 503)
        self.assertIn("不可用", response.json()["detail"])

    # ---- Vector 不可用、Graph 正常 → partial（非 503）----
    def test_vector_unavailable_partial_http_200(self):
        details = {"vector": {"status": "unavailable"}, "graph": {"status": "success"}}
        canned = self._result("answered", "partial", details)
        with patch("main.answer_from_hybrid", return_value=canned):
            response = self._post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["retrievalStatus"], "partial")

    # ---- Graph 不可用、Vector 正常 → partial（非 503）----
    def test_graph_unavailable_partial_http_200(self):
        details = {"vector": {"status": "success"}, "graph": {"status": "unavailable"}}
        canned = self._result("answered", "partial", details)
        with patch("main.answer_from_hybrid", return_value=canned):
            response = self._post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["retrievalStatus"], "partial")

    # ---- 两路成功但无证据 → insufficient_evidence（非 503）----
    def test_no_evidence_http_200(self):
        details = {"vector": {"status": "no_evidence"}, "graph": {"status": "no_evidence"}}
        canned = self._result("insufficient_evidence", "complete", details,
                              "未找到足以回答该问题的有效证据。")
        with patch("main.answer_from_hybrid", return_value=canned):
            response = self._post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "insufficient_evidence")
        self.assertNotEqual(response.status_code, 503)


def _vr(doc_id, version, location, content, score, rank):
    rec = vector_records_from_search([(score, {"document_id": doc_id, "version": version,
                                                "location": location, "content": content,
                                                "file_name": "d.md", "distance": 1 - score})])[0]
    rec["rank"] = rank
    return rec


def _gr(fact_id, rank):
    rec = graph_records_from_query(graph_result([graph_rel(fact_id=fact_id)]))[0]
    rec["rank"] = rank
    return rec


if __name__ == "__main__":
    unittest.main()
