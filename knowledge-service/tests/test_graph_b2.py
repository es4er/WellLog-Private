"""B2：GraphRAG 图谱证据进入模型回答的单元测试。

使用 FakeModels（可记录调用次数与 incoming evidence）和 MemoryRepository，
不调用收费 API、不依赖真实 Ollama / Dify / Neo4j。
"""
import io
import tempfile
import time
import unittest
import zipfile
from dataclasses import dataclass
from pathlib import Path

from knowledge_graph import KnowledgeGraph
from models import CLARIFICATION, REFUSAL
from rag import answer_from_graph
from storage import Identity, KnowledgeError, KnowledgeStore
from test_graph import MemoryRepository


@dataclass(frozen=True)
class _Settings:
    mode: str = "local"
    embedding_model: str = "test-embedding"


class FakeModels:
    """可记录的模型替身：answer() 返回可配置的 result，并记录每次调用。"""

    def __init__(self, result=None):
        self.settings = _Settings()
        self.result = result or {"answer": "根据图谱，该批次对应物料 WATER-JOINT。[S1]",
                                 "status": "answered", "citation_ids": ["S1"]}
        self.answer_calls = []
        self.embed_calls = []

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence, "user": user})
        return self.result

    def embed(self, texts):
        self.embed_calls.append(tuple(texts))
        return [(1.0, 0.0) for _ in texts]


class FakeEngine:
    """向量检索替身：search() 记录调用并返回可配置结果。"""

    def __init__(self, results=None):
        self.results = results or []
        self.search_calls = []
        self.chat_calls = []

    def search(self, *args, **kwargs):
        self.search_calls.append((args, kwargs))
        return self.results

    def chat(self, *args, **kwargs):
        self.chat_calls.append((args, kwargs))
        return {"answer": "向量答案 [S1]", "status": "answered",
                "citations": [{"id": "S1"}], "mode": "local", "retrievalMode": "vector"}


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


class B2Test(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.admin = Identity("admin", "write", ("ADMIN",))
        self.inventory = Identity("inventory", "read", ("INVENTORY",))
        self.models = FakeModels()

    def publish_docx(self, owner, name, rows, document_id=None):
        raw = make_docx(rows)
        doc = self.store.submit(owner, document_id, "personal", name,
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                raw, None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks(name, raw)
        self.store.publish(job, "test",
                           [(location, text, pack_vector((1.0, 0.0))) for location, text in chunks])
        return doc["id"]

    def publish(self, owner, name, content, document_id=None, library="personal", role=None):
        doc = self.store.submit(owner, document_id, library, name, "text/markdown",
                                content.encode(), role)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks(name, content.encode())
        self.store.publish(job, "test",
                           [(location, text, pack_vector((1.0, 0.0))) for location, text in chunks])
        return doc["id"]

    def graph_result(self, question, identity=None):
        return self.graph.query(identity or self.inventory, "all", "INVENTORY", question, hops=2)

    def answer(self, result, question="批次 B20260706009 对应什么物料？", models=None, identity=None):
        return answer_from_graph(self.store, models or self.models, identity or self.inventory,
                                 question, result, contextualized_question=question)

    # ---- 1. Graph 模式成功回答 ----
    def test_graph_answer_success(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["retrievalMode"], "graph")
        self.assertEqual(len(self.models.answer_calls), 1)

    # ---- 2. citations 图谱字段 ----
    def test_graph_citations_fields(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        self.assertTrue(answer["citations"])
        citation = answer["citations"][0]
        for key in ("id", "documentId", "fileName", "version", "location", "excerpt",
                    "factId", "factIds", "subjectName", "predicate", "objectName",
                    "sourceIds", "pathIndex", "relationIndex"):
            self.assertIn(key, citation, f"citation 缺少字段 {key}")
        self.assertEqual(citation["subjectName"], "B20260706009")
        self.assertEqual(citation["predicate"], "属于物料")
        self.assertEqual(citation["objectName"], "WATER-JOINT")

    # ---- 3. 多来源全部保留 ----
    def test_multi_source_relation(self):
        for name in ("m1.docx", "m2.docx"):
            self.publish_docx(self.inventory, name, [
                ["批次编号", "物料名称"],
                ["B20260706009", "WATER-JOINT"],
            ])
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        citation = answer["citations"][0]
        self.assertGreaterEqual(len(citation["sourceIds"]), 2)
        self.assertGreaterEqual(len(citation["sources"]), 2)
        evidence = self.models.answer_calls[0]["evidence"]
        self.assertGreaterEqual(evidence[0]["text"].count("[来源"), 2)

    # ---- 4. 模型引用不存在 S-ID 时拒绝 ----
    def test_unknown_sid_rejected(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        self.models.result = {"answer": "答案 [S99]", "status": "answered", "citation_ids": ["S99"]}
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(answer["citations"], [])

    # ---- 5. 正文引用与 citation_ids 不一致时拒绝 ----
    def test_mismatched_citations_rejected(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        self.models.result = {"answer": "答案 [S1]", "status": "answered", "citation_ids": ["S2"]}
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")

    # ---- 6. 没有命中实体时不调用模型 ----
    def test_no_entity_no_model_call(self):
        self.graph.sync_once()
        result = self.graph_result("请问今天天气怎么样")
        answer = self.answer(result, question="请问今天天气怎么样")
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(len(self.models.answer_calls), 0)

    # ---- 7. 没有 Fact 关系时不调用模型 ----
    def test_no_fact_no_model_call(self):
        self.publish(self.inventory, "mention.md", "批次 B20260706009 物料 WATER-JOINT 库位 A-02-08")
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(len(self.models.answer_calls), 0)

    # ---- 8. 图谱无证据但向量能命中时仍拒绝（answer_from_graph 本身不调用向量）----
    def test_no_graph_evidence_no_vector_fallback(self):
        engine = FakeEngine(results=[{"score": 1.0, "row": {"x": 1}}])
        self.publish(self.inventory, "mention.md", "批次 B20260706009 物料 WATER-JOINT")
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(len(engine.search_calls), 0)
        self.assertEqual(len(engine.chat_calls), 0)
        self.assertEqual(len(self.models.answer_calls), 0)

    # ---- 9. 图谱服务不可用 ----
    def test_graph_unavailable(self):
        graph = KnowledgeGraph(self.store, None)
        with self.assertRaises(KnowledgeError) as denied:
            graph.query(self.inventory, "all", "INVENTORY", "B20260706009", 2)
        self.assertEqual(denied.exception.status, 503)
        self.assertEqual(len(self.models.answer_calls), 0)

    # ---- 10. 实体歧义不静默选择 ----
    def test_ambiguous_no_silent_choice(self):
        # 构造同名文本对应不同实体 ID 的歧义结果，直接验证 answer_from_graph 行为
        ambiguous_result = {
            "status": "ready", "paths": [{"relations": []}],
            "relations": [{
                "factId": "f1", "factIds": ["f1"],
                "subjectId": "sid", "subjectName": "B20260706009",
                "predicate": "属于物料", "objectId": "oid", "objectName": "WATER-JOINT",
                "sourceIds": ["c1"], "sources": [{"id": "c1", "documentId": "d1", "fileName": "a.docx",
                                                   "version": 1, "location": "第1行", "excerpt": "原文"}],
            }],
            "ambiguous": [{"text": "B20260706009", "entityIds": ["x", "y"]}],
            "sources": [], "entities": [], "message": "",
        }
        answer = self.answer(ambiguous_result)
        self.assertEqual(answer["status"], "needs_clarification")
        self.assertIn("B20260706009", answer["message"])
        self.assertEqual(len(self.models.answer_calls), 0)

    # ---- 11. 模型空回答 ----
    def test_empty_model_answer(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        self.models.result = {"answer": "", "status": "insufficient_evidence", "citation_ids": []}
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(answer["citations"], [])

    # ---- 12. 回答后来源被更新，旧答案与引用不返回 ----
    def test_stale_source_after_answer(self):
        doc_id = self.publish_docx(self.inventory, "stale.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009 对应什么物料")
        # 模型回答后用新版本替换（不同步图谱）
        self.publish(self.inventory, "stale.md", "普通描述，没有关系。", document_id=doc_id)
        answer = self.answer(result)
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(answer["citations"], [])

    # ---- 13. 未授权资料不进入 evidence 或 citations ----
    def test_unauthorized_not_in_evidence(self):
        self.publish_docx(self.admin, "secret.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "SECRET-MATERIAL"],
        ])
        self.publish_docx(self.inventory, "own.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.graph_result("批次 B20260706009 对应什么物料")
        answer = self.answer(result)
        evidence_text = str(self.models.answer_calls[0]["evidence"])
        self.assertNotIn("secret.docx", evidence_text)
        self.assertNotIn("SECRET-MATERIAL", evidence_text)
        self.assertNotIn("secret.docx", str(answer["citations"]))
        self.assertTrue(any(c["objectName"] == "WATER-JOINT" for c in answer["citations"]))

    # ---- 14. Vector 模式原有行为（answer_from_graph 不触碰向量）----
    def test_vector_path_untouched(self):
        from rag import KnowledgeEngine
        engine = KnowledgeEngine(self.store, self.models)
        self.assertIsNotNone(engine.chat)
        self.assertIsNotNone(engine.search)
        # answer_from_graph 不依赖 engine；验证其签名与向量无关
        self.assertNotIn("engine", answer_from_graph.__code__.co_varnames)


if __name__ == "__main__":
    unittest.main()
