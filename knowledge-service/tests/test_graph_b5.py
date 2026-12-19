"""B5：问答与图谱互跳的回归测试。

覆盖 pathId/edgeId、graphRefs、完整来源、Hybrid 兼容以及 /chat 节点上下文校验。
测试使用临时 SQLite 与内存图谱仓库，不依赖真实 Neo4j / Ollama。
"""
import tempfile
import time
import unittest
from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient

from knowledge_graph import KnowledgeGraph, stable_path_id
from main import create_app
from models import Settings, pack_vector
from rag import answer_from_graph, answer_from_hybrid
from storage import Identity, KnowledgeStore
from test_graph import MemoryRepository
from test_graph_b1 import make_docx
from test_graph_b3 import (
    FakeEngine,
    FakeModels,
    GraphStub,
    _Settings,
    _StoreProxy,
    graph_rel,
    graph_result,
    sqlite_vector_row,
)


KEY = "test-private-knowledge-sidecar-key-123"
BATCH_MATERIAL_FACT = "批次 B20260706009 对应物料 WATER-JOINT。"


class AllCiteModels:
    """引用全部 evidence 的模型替身，便于断言每条关系的 pathIds。"""

    def __init__(self):
        self.settings = _Settings()
        self.answer_calls = []

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence, "user": user})
        ids = [item["id"] for item in evidence]
        # B5 exercises citation/path metadata, so the model double must also
        # answer the explicit batch/material question supported by its fixtures.
        return {"answer": BATCH_MATERIAL_FACT + " ".join(f"[{sid}]" for sid in ids),
                "status": "answered", "citation_ids": ids}

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


def app_settings(path):
    return Settings(KEY, path, "http://127.0.0.1:1", "test-embedding", "test-chat",
                    "", "", 5, 1024 * 1024)


class B5GraphRefsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.identity = Identity("inventory", "read", ("INVENTORY",))
        self.models = FakeModels(result={"answer": BATCH_MATERIAL_FACT + "[S1]",
                                         "status": "answered", "citation_ids": ["S1"]})

    def publish_docx(self, owner, name, rows, model="test"):
        raw = make_docx(rows)
        doc = self.store.submit(owner, None, "personal", name,
                                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                raw, None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        chunks = extract_chunks(name, raw)
        self.store.publish(job, model, [(loc, text, pack_vector((1.0, 0.0))) for loc, text in chunks])
        return doc["id"]

    def query(self, question):
        return self.graph.query(self.identity, "all", "INVENTORY", question, hops=2)

    def test_path_id_and_edge_id_stable_and_match_graph_view(self):
        self.publish_docx(self.identity, "batch.docx", [
            ["批次编号", "物料名称"], ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        first = self.query("批次 B20260706009 对应什么物料")
        second = self.query("批次 B20260706009 对应什么物料")
        self.assertTrue(first["paths"])
        self.assertEqual([p["pathId"] for p in first["paths"]],
                         [p["pathId"] for p in second["paths"]])
        view_edges = {edge["id"] for edge in
                      self.graph.view(self.identity, "all", "INVENTORY", "", None, 160)["edges"]}
        for path in first["paths"]:
            self.assertEqual(path["nodeIds"], path["nodes"])
            self.assertTrue(path["pathId"].startswith("p-"))
            self.assertTrue(path["edgeIds"])
            self.assertTrue(path["factIds"])
            self.assertTrue(path["sourceIds"])
            self.assertTrue(path["sources"])
            self.assertEqual(len(path["nodeIds"]), len(path["edgeIds"]) + 1)
            for edge_id in path["edgeIds"]:
                self.assertIn(edge_id, view_edges)
            for hop in path["relations"]:
                self.assertIn(hop["edgeId"], path["edgeIds"])

    def test_graph_refs_keep_full_sources_beyond_context_limit(self):
        for index in range(5):
            self.publish_docx(self.identity, f"batch-{index}.docx", [
                ["批次编号", "物料名称"], ["B20260706009", "WATER-JOINT"],
            ])
        self.graph.sync_once()
        result = self.query("批次 B20260706009 对应什么物料")
        answer = answer_from_graph(self.store, self.models, self.identity,
                                   "批次 B20260706009 对应什么物料", result,
                                   contextualized_question="批次 B20260706009 对应什么物料")
        self.assertEqual(answer["status"], "answered")
        citation = answer["citations"][0]
        all_sources = {source["id"]: source
                       for path in result["paths"] for source in path["sources"]}
        self.assertGreaterEqual(len(all_sources), 5)
        evidence = next(item for item in self.models.answer_calls[0]["evidence"]
                        if item["id"] == citation["id"])
        # Citation display follows the sources actually supplied to the model;
        # full authorized relationship provenance remains in graphRefs instead.
        included_ids = {source_id for source_id, source in all_sources.items()
                        if f" {source['fileName']} v{source['version']} " in evidence["text"]}
        citation_ids = [source["id"] for source in citation["sources"]]
        self.assertTrue(included_ids)
        self.assertEqual(set(citation_ids), included_ids)
        self.assertEqual(len(citation_ids), len(set(citation_ids)))
        self.assertLessEqual(len(citation_ids), 4)
        self.assertLess(len(citation_ids), len(all_sources))
        self.assertTrue(citation["pathIds"])
        self.assertTrue(answer["graphRefs"]["paths"])
        complete_sources = {}
        for path in answer["graphRefs"]["paths"]:
            source_ids = [source["id"] for source in path["sources"]]
            self.assertEqual(len(source_ids), len(set(source_ids)))
            complete_sources.update({source["id"]: source for source in path["sources"]})
        self.assertEqual(complete_sources, all_sources)

    def test_stale_sources_not_returned_in_graph_refs(self):
        self.publish_docx(self.identity, "batch.docx", [
            ["批次编号", "物料名称"], ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.query("批次 B20260706009 对应什么物料")
        proxy = _StoreProxy(self.store, lambda identity, sources: False)
        answer = answer_from_graph(proxy, self.models, self.identity,
                                   "批次 B20260706009 对应什么物料", result,
                                   contextualized_question="批次 B20260706009 对应什么物料")
        self.assertEqual(answer["status"], "insufficient_evidence")
        self.assertEqual(answer["graphRefs"], {"paths": []})

    def test_relation_in_multiple_paths_keeps_all_path_ids(self):
        rel1 = graph_rel(fact_id="f1", subject="B20260706009", predicate="属于物料",
                         obj="WATER-JOINT", subject_id="b1", object_id="m1")
        rel2 = graph_rel(fact_id="f2", subject="WATER-JOINT", predicate="标识为",
                         obj="防水接头", subject_id="m1", object_id="a1",
                         sources=[{"id": "c2", "documentId": "d2", "fileName": "alias.md",
                                   "version": 2, "location": "第 2 行", "excerpt": "别名原文"}])
        paths = [
            {"nodes": ["e:b1", "e:m1"], "relations": [rel1],
             "sourceIds": rel1["sourceIds"], "sources": rel1["sources"]},
            {"nodes": ["e:b1", "e:m1", "e:a1"], "relations": [rel1, rel2],
             "sourceIds": rel1["sourceIds"] + rel2["sourceIds"],
             "sources": rel1["sources"] + rel2["sources"]},
        ]
        result = graph_result([rel1, rel2], paths)
        proxy = _StoreProxy(self.store, lambda identity, sources: True)
        answer = answer_from_graph(proxy, AllCiteModels(), self.identity,
                                   "B20260706009 对应什么物料", result,
                                   contextualized_question="B20260706009 对应什么物料")
        self.assertEqual(answer["status"], "answered")
        citation = next(c for c in answer["citations"] if c["factId"] == "f1")
        self.assertEqual(len(citation["pathIds"]), 2)
        self.assertEqual(set(citation["pathIds"]),
                         {path["pathId"] for path in answer["graphRefs"]["paths"]})

    def test_stable_path_id_changes_with_source_version(self):
        source_v1 = {"id": "c1", "documentId": "d1", "version": 1}
        source_v2 = dict(source_v1, version=2)
        self.assertNotEqual(stable_path_id(["e:a", "e:b"], ["f1"], [source_v1]),
                            stable_path_id(["e:a", "e:b"], ["f1"], [source_v2]))


class B5HybridRefsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("inventory", "read", ("INVENTORY",))

    def call(self, vector_results, gr, models):
        engine = FakeEngine(results=vector_results, models=models)
        graph = GraphStub(result=gr)
        proxy = _StoreProxy(self.store, lambda identity, sources: True)
        return answer_from_hybrid(proxy, engine, graph, self.identity, "all", "INVENTORY",
                                  "B20260706009 对应什么物料", "B20260706009 对应什么物料")

    def test_hybrid_refs_and_citation_fields(self):
        gr = graph_result([graph_rel()])
        models = AllCiteModels()
        answer = self.call([sqlite_vector_row(content=BATCH_MATERIAL_FACT)], gr, models)
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["retrievalStatus"], "complete")
        self.assertTrue(answer["graphRefs"]["paths"])
        graph_citations = [c for c in answer["citations"] if c["sourceType"] == "graph"]
        vector_citations = [c for c in answer["citations"] if c["sourceType"] == "vector"]
        self.assertTrue(graph_citations)
        self.assertTrue(vector_citations)
        self.assertTrue(graph_citations[0]["pathIds"])
        self.assertTrue(graph_citations[0]["edgeId"])
        self.assertTrue(graph_citations[0]["nodeIds"])
        self.assertNotIn("pathIds", vector_citations[0])
        self.assertNotIn("edgeId", vector_citations[0])
        self.assertEqual(answer["retrievalDetails"]["vector"]["status"], "success")

    def test_hybrid_no_graph_evidence_has_empty_refs(self):
        answer = self.call([sqlite_vector_row(content=BATCH_MATERIAL_FACT)], graph_result(), AllCiteModels())
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["graphRefs"], {"paths": []})


class B5NodeContextTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "knowledge.sqlite3"
        self.store = KnowledgeStore(self.db)
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.models = FakeModels()
        self.app = create_app(app_settings(self.db), self.models, graph_repository=self.repository)
        self.client = TestClient(self.app)
        self.headers = {"X-Knowledge-Key": KEY, "X-Knowledge-User": "inventory",
                        "X-Knowledge-System-Access": "read", "X-Knowledge-Roles": "INVENTORY"}
        self.identity = Identity("inventory", "read", ("INVENTORY",))
        self.admin = Identity("admin", "write", ("ADMIN",))
        self.batch_doc = self.publish(self.identity, "batch.md",
                                      "冻结记录：批次 B20260706009 对应物料 WATER-JOINT，物料名称为防水接头。")
        self.admin_doc = self.publish(self.admin, "secret.md",
                                      "冻结记录：批次 B99999999999 对应物料 SECRET-MATERIAL。")
        self.graph.sync_once()
        self.batch_node = next(
            item["nodeId"] for item in
            self.graph.query(self.identity, "all", "INVENTORY", "B20260706009", hops=2)["entities"]
            if item["text"] == "B20260706009")
        self.admin_node = next(
            item["nodeId"] for item in
            self.graph.query(self.admin, "personal", None, "B99999999999", hops=2)["entities"]
            if item["text"] == "B99999999999")

    def publish(self, owner, name, content):
        doc = self.store.submit(owner, None, "personal", name, "text/markdown",
                                content.encode(), None)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        chunks = extract_chunks(name, content.encode())
        self.store.publish(job, "test-embedding",
                           [(loc, text, pack_vector((1.0, 0.0))) for loc, text in chunks])
        return doc["id"]

    def post(self, payload):
        return self.client.post("/chat", json=payload, headers=self.headers)

    def test_valid_node_uses_server_resolved_label(self):
        server_label = self.graph.resolve_node(self.identity, "all", "INVENTORY",
                                               self.batch_node)["label"]
        response = self.post({"question": "对应什么物料", "library": "all",
                              "retrievalMode": "graph",
                              "graphContext": {"nodeId": self.batch_node,
                                               "label": "伪造标签"}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "answered")
        question = self.models.answer_calls[0]["question"]
        self.assertIn(server_label, question)
        self.assertNotIn("伪造标签", question)

    def test_unknown_node_returns_404(self):
        response = self.post({"question": "对应什么物料", "library": "all",
                              "retrievalMode": "graph",
                              "graphContext": {"nodeId": "e:" + "0" * 64}})
        self.assertEqual(response.status_code, 404)

    def test_unauthorized_node_returns_404(self):
        response = self.post({"question": "对应什么物料", "library": "personal",
                              "retrievalMode": "graph",
                              "graphContext": {"nodeId": self.admin_node}})
        self.assertEqual(response.status_code, 404)

    def test_vector_mode_uses_graph_context(self):
        self.models.answer_calls.clear()
        response = self.post({"question": "这个批次对应什么物料", "library": "personal",
                              "retrievalMode": "vector",
                              "graphContext": {"nodeId": self.batch_node}})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("graphRefs", response.json())
        for call in self.models.answer_calls:
            self.assertIn("B20260706009", call["question"])
            self.assertNotIn("围绕图谱对象", call["question"])


if __name__ == "__main__":
    unittest.main()
