"""HybridRAG 正文来源尾注去重定点测试。"""
import tempfile
import unittest
from pathlib import Path

from rag import _strip_source_tail, answer_from_hybrid
from storage import Identity, KnowledgeStore
from test_graph_b3 import (FakeEngine, GraphStub, _Settings, _StoreProxy,
                           graph_rel, graph_result, sqlite_vector_row)


class TailModels:
    def __init__(self, with_tail=True):
        self.settings = _Settings()
        self.with_tail = with_tail
        self.calls = []

    def answer(self, question, evidence, user):
        self.calls.append((question, evidence))
        ids = [item["id"] for item in evidence]
        text = "批次 B20260706009 对应的物料是 WATER-JOINT。"
        text += "".join(f"[{item}]" for item in ids)
        if self.with_tail and ids:
            text += "[原文来自：" + ", ".join(ids) + "]"
        return {"answer": text, "status": "answered", "citation_ids": ids}

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


class StripSourceTailUnitTest(unittest.TestCase):
    def test_bracketed_tail_is_removed(self):
        self.assertEqual(_strip_source_tail("答案内容。[原文来自：S2, S3]"), "答案内容。")

    def test_fullwidth_and_chinese_variants(self):
        self.assertEqual(_strip_source_tail("答案【原文来源：S2、S3】"), "答案")
        self.assertEqual(_strip_source_tail("答案（资料来源：S1）"), "答案")

    def test_no_tail_is_unchanged(self):
        self.assertEqual(_strip_source_tail("答案内容。[S2]"), "答案内容。[S2]")
        self.assertEqual(_strip_source_tail("普通答案，没有来源尾注。"), "普通答案，没有来源尾注。")

    def test_tail_only_answer_is_not_emptied(self):
        text = "[原文来自：S1]"
        self.assertEqual(_strip_source_tail(text), text)


class HybridSourceTailTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("inventory", "read", ("INVENTORY",))

    def call(self, models, graph_sources=None):
        rel = graph_rel(sources=graph_sources)
        graph = GraphStub(result=graph_result([rel]))
        engine = FakeEngine(results=[sqlite_vector_row()], models=models)
        proxy = _StoreProxy(self.store, lambda identity, sources: True)
        return answer_from_hybrid(proxy, engine, graph, self.identity, "all", "INVENTORY",
                                  "B20260706009 的情况如何？",
                                  "B20260706009 的情况如何？")

    def test_body_tail_removed_but_clickable_citations_kept(self):
        answer = self.call(TailModels(with_tail=True))
        self.assertEqual(answer["status"], "answered")
        self.assertNotIn("原文来自", answer["answer"])
        self.assertNotIn("[原文来自", answer["answer"])
        self.assertTrue(answer["citations"])
        self.assertTrue(answer["graphRefs"]["paths"])
        source_types = {item["sourceType"] for item in answer["citations"]}
        self.assertEqual(source_types, {"vector", "graph"})

    def test_no_body_tail_keeps_answer_and_citations(self):
        answer = self.call(TailModels(with_tail=False))
        self.assertEqual(answer["status"], "answered")
        self.assertIn("WATER-JOINT", answer["answer"])
        self.assertTrue(answer["citations"])
        self.assertTrue(answer["graphRefs"]["paths"])

    def test_distinct_documents_are_not_merged(self):
        graph_sources = [{"id": "c2", "documentId": "d2", "fileName": "rel.docx",
                          "version": 1, "location": "第 2 行", "excerpt": "图谱原文"}]
        answer = self.call(TailModels(with_tail=True), graph_sources=graph_sources)
        document_ids = {item["documentId"] for item in answer["citations"]}
        self.assertEqual(document_ids, {"d1", "d2"})
        self.assertEqual(len(answer["citations"]), 2)
        self.assertNotIn("原文来自", answer["answer"])


if __name__ == "__main__":
    unittest.main()
