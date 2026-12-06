"""TXT 生产领料记录 GraphRAG 资料级回退与 Hybrid 双路证据测试。"""
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from rag import answer_from_graph, answer_from_hybrid
from storage import Identity, KnowledgeStore
from test_graph import MemoryRepository
from test_graph_b3 import FakeEngine, _Settings, sqlite_vector_row

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
TXT = "03A_TXT_生产领料记录_UTF16_LE.txt"
QUESTION = ("请查询生产领料记录中与工单相关的领料信息，列出工单编号、领料单编号、"
            "物料编码、物料名称、领料库位和领料数量，并展示工单、领料单、物料之间的关系路径及原文依据。")
EXPECTED = {
    ("ISSUE20261205003", "对应工单", "WO20261205003"),
    ("ISSUE20261205003", "涉及物料", "MAT-SEAL-013"),
    ("ISSUE20261205003", "发料库位", "D-04-01"),
    ("ISSUE20261205003", "实际发料数量", "实际发料数量 30 件"),
    ("ISSUE20261205003", "需求数量", "需求数量 30 件"),
    ("MAT-SEAL-013", "名称为", "耐油密封圈"),
}


class TxtModels:
    class _S:
        mode = "local"

    settings = _S()

    def __init__(self):
        self.calls = []

    def answer(self, question, evidence, user):
        self.calls.append((question, evidence))
        ids = [item["id"] for item in evidence]
        text = ("工单编号：WO20261205003；领料单编号：ISSUE20261205003；"
                "物料编码：MAT-SEAL-013；物料名称：耐油密封圈；"
                "领料库位：D-04-01；领料数量：30 件。")
        text += "".join(f"[{item}]" for item in ids)
        return {"answer": text, "status": "answered", "citation_ids": ids}

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


class TxtGraphFallbackTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("alice", "write", ())
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        raw = (MATERIALS / TXT).read_bytes()
        self.document = self.store.submit(self.identity, None, "personal", TXT,
                                          "text/plain", raw, None)
        job = self.store.claim(time.time())
        self.chunks = extract_chunks(TXT, raw)
        self.store.publish(job, "test-embedding",
                           [(location, text, pack_vector((1.0, 0.0)))
                            for location, text in self.chunks])
        self.graph.sync_once()

    def test_question_without_code_uses_document_fallback(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        self.assertGreater(result["stats"]["paths"], 0)
        relations = {(item["subjectName"], item["predicate"], item["objectName"])
                     for item in result["relations"]}
        self.assertTrue(EXPECTED <= relations, EXPECTED - relations)
        source_docs = {source["documentId"] for source in result["sources"]}
        self.assertEqual(source_docs, {self.document["id"]})
        self.assertTrue(any(source["location"].startswith("第 31") for source in result["sources"]))

    def test_graph_answer_uses_txt_evidence(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        models = TxtModels()
        answer = answer_from_graph(self.store, models, self.identity, QUESTION, result,
                                   contextualized_question=QUESTION)
        self.assertEqual(answer["status"], "answered")
        self.assertTrue(answer["citations"])
        self.assertTrue(all(item["sourceType"] == "graph" for item in answer["citations"]))
        self.assertEqual({item["documentId"] for item in answer["citations"]},
                         {self.document["id"]})
        texts = "\n".join(item["text"] for item in models.calls[0][1])
        for token in ("WO20261205003", "ISSUE20261205003", "MAT-SEAL-013",
                      "D-04-01", "30 件"):
            self.assertIn(token, texts)

    def test_hybrid_keeps_vector_and_graph_evidence(self):
        models = TxtModels()
        # 使用真实 TXT 第 31–45 行 chunk，其中包含 WO/ISSUE/MAT/库位/数量六项字段。
        row = sqlite_vector_row(document_id=self.document["id"], file_name=TXT,
                                location=self.chunks[-1][0], content=self.chunks[-1][1])
        engine = FakeEngine(results=[row], models=models)
        answer = answer_from_hybrid(self.store, engine, self.graph, self.identity,
                                    "personal", None, QUESTION, QUESTION)
        self.assertEqual(answer["retrievalMode"], "hybrid")
        self.assertEqual(answer["retrievalDetails"]["graph"]["status"], "success")
        self.assertGreater(answer["retrievalDetails"]["graph"]["count"], 0)
        source_types = {item["sourceType"] for item in answer["citations"]}
        self.assertEqual(source_types, {"vector", "graph"})
        self.assertTrue(answer["graphRefs"]["paths"])


if __name__ == "__main__":
    unittest.main()
