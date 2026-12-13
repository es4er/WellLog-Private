"""图谱节点上下文传递的端到端回归测试（离线）。

覆盖 7 类场景：
1. 批次节点 B20260706009 → 冻结原因「质检不合格」（VectorRAG）；
2. 批次节点 B20260717006 → 物料法兰连接盘（VectorRAG）；
3. 无节点普通问答保持原行为；
4. 节点上下文不能越权检索个人资料；
5. GraphRAG / HybridRAG 同样能解析节点指代；
6. 节点与问题显式指定的其它批次冲突时返回 409，不静默混用；
7. 清除节点引用后，后续普通问答不沿用旧上下文。

测试使用临时 SQLite 与内存图谱仓库，不连接真实数据库 / Neo4j / Ollama。
"""
import copy
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from documents import extract_chunks
from knowledge_graph import KnowledgeGraph
from main import ChatRequest, GraphContext, create_app
from models import Settings, pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore

try:  # discovery 时 tests/ 在 sys.path；显式模块运行时走 tests.* 前缀
    from tests.test_graph import MemoryRepository
except ImportError:  # pragma: no cover - 取决于运行方式
    from test_graph import MemoryRepository


KEY = "test-private-knowledge-sidecar-key-123"
MATERIALS = Path(__file__).resolve().parents[1] / "materials" / "inventory-reference-20261121" / "personal-admin"
P05 = (MATERIALS / "个人05_冻结库存原因核查记录.md").read_text(encoding="utf-8")
P06 = (MATERIALS / "个人06_法兰连接盘批次追溯记录.md").read_text(encoding="utf-8")


class ScriptedModels:
    """只依据问题决定固定回答，并引用全部传入证据的模型替身。"""

    def __init__(self):
        self.settings = SimpleNamespace(mode="local", embedding_model="test-embedding")
        self.calls = []

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]

    def answer(self, question, evidence, user):
        self.calls.append({
            "question": question,
            "evidence": [dict(item) for item in evidence],
            "user": user,
        })
        ids = [item["id"] for item in evidence]
        if "冻结原因" in question:
            body = "冻结原因：质检不合格。"
        elif "物料" in question:
            body = "物料：法兰连接盘。"
        elif "库位" in question:
            body = "库位：A-04-01。"
        else:
            body = "已根据资料回答。"
        return {
            "answer": body + " " + " ".join(f"[{source}]" for source in ids),
            "status": "answered",
            "citation_ids": ids,
        }


def settings(path):
    return Settings(KEY, path, "http://127.0.0.1:1", "test-embedding", "test-chat",
                    "", "", 5, 1024 * 1024)


class GraphNodeContextTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.models = ScriptedModels()
        self.alice = Identity("alice", "read", ("INVENTORY",))
        self.bob = Identity("bob", "read", ("INVENTORY",))
        self.publish(self.alice, "personal05.md", P05)
        self.publish(self.alice, "personal06.md", P06)
        self.publish(self.bob, "bob-private.md",
                     "个人秘密资料：批次 B20260709999 的冻结原因：不属于他人。")
        self.graph.sync_once()
        self.app = create_app(settings(Path(self.folder.name) / "knowledge.sqlite3"),
                              models=self.models, graph_repository=self.repository)
        self.route = next(route for route in self.app.routes
                          if getattr(route, "path", None) == "/chat")

    def publish(self, owner, name, content):
        self.store.submit(owner, None, "personal", name, "text/markdown",
                          content.encode(), None)
        job = self.store.claim(time.time())
        chunks = extract_chunks(name, content.encode())
        self.store.publish(job, "test-embedding",
                           [(location, text, pack_vector((1.0, 0.0)))
                            for location, text in chunks])

    def node(self, label, identity=None):
        identity = identity or self.alice
        view = self.graph.view(identity, "personal", None, label, None, 300)
        return next(item for item in view["nodes"]
                    if item.get("label") == label and item.get("kind") == "entity")

    def ask(self, question, mode="vector", label=None, identity=None, library="personal"):
        identity = identity or self.alice
        context = (GraphContext(nodeId=self.node(label, identity)["id"],
                                entityType="批次", entityName=label, source="graph")
                   if label else None)
        payload = ChatRequest(question=question, library=library, retrievalMode=mode,
                              graphContext=context)
        return self.route.endpoint(payload, identity)

    def spy_query(self):
        from unittest.mock import patch
        calls, original = [], KnowledgeGraph.query

        def query(graph, *args, **kwargs):
            calls.append(kwargs)
            return original(graph, *args, **kwargs)

        patcher = patch.object(KnowledgeGraph, "query", query)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_batch_node_vector_resolves_reference_and_filters_batch(self):
        node = self.node("B20260706009")
        result = self.ask("这个批次的冻结原因是什么？", "vector", "B20260706009")
        self.assertEqual(result["status"], "answered")
        self.assertIn("质检不合格", result["answer"])
        call = self.models.calls[-1]
        self.assertIn("B20260706009", call["question"])
        self.assertNotIn("B20260717006", call["question"])
        self.assertTrue(call["evidence"])
        for item in call["evidence"]:
            self.assertIn("B20260706009", item.get("batch_ids") or [])
        self.assertTrue(self.graph.resolve_node(self.alice, "personal", None, node["id"]))

    def test_vector_citations_only_document_evidence(self):
        result = self.ask("这个批次的冻结原因是什么？", "vector", "B20260706009")
        self.assertEqual(result["status"], "answered")
        self.assertNotIn("graphRefs", result)
        self.assertTrue(result["citations"])
        for citation in result["citations"]:
            self.assertEqual(citation["sourceType"], "vector")
            self.assertTrue(citation["documentId"])
            self.assertTrue(citation["fileName"])
            self.assertTrue(citation["location"])
            self.assertTrue(citation["excerpt"])
            for graph_only in ("subjectName", "predicate", "objectName",
                               "pathIds", "edgeId", "nodeIds", "sources"):
                self.assertNotIn(graph_only, citation)
        for item in self.models.calls[-1]["evidence"]:
            self.assertNotEqual(item.get("sourceType"), "graph")

    def test_graph_then_vector_does_not_reuse_graph_paths(self):
        graph_result = self.ask("这个批次的冻结原因是什么？", "graph", "B20260706009")
        self.assertTrue(graph_result["graphRefs"]["paths"])
        vector_result = self.ask("这个批次的冻结原因是什么？", "vector", "B20260706009")
        self.assertNotIn("graphRefs", vector_result)
        self.assertEqual({c["sourceType"] for c in vector_result["citations"]}, {"vector"})
        for citation in vector_result["citations"]:
            self.assertNotIn("pathIds", citation)
            self.assertNotIn("edgeId", citation)
            self.assertNotIn("nodeIds", citation)

    def test_vector_then_graph_shows_graph_paths(self):
        vector_result = self.ask("这个批次的冻结原因是什么？", "vector", "B20260706009")
        self.assertNotIn("graphRefs", vector_result)
        graph_result = self.ask("这个批次的冻结原因是什么？", "graph", "B20260706009")
        self.assertTrue(graph_result["graphRefs"]["paths"])
        graph_citations = [c for c in graph_result["citations"]
                           if c.get("sourceType") == "graph"]
        self.assertTrue(graph_citations)
        self.assertTrue(graph_citations[0]["subjectName"])
        self.assertTrue(graph_citations[0]["pathIds"])

    def test_batch_node_vector_resolves_material(self):
        result = self.ask("这个批次对应的物料是什么？", "vector", "B20260717006")
        self.assertEqual(result["status"], "answered")
        self.assertIn("法兰连接盘", result["answer"])
        call = self.models.calls[-1]
        self.assertIn("B20260717006", call["question"])
        self.assertNotIn("B20260706009", call["question"])
        for item in call["evidence"]:
            self.assertIn("B20260717006", item.get("batch_ids") or [])

    def test_material_node_resolves_entity_reference(self):
        result = self.ask("这个物料的库位是什么？", "vector", "法兰连接盘")
        self.assertEqual(result["status"], "answered")
        call = self.models.calls[-1]
        self.assertIn("法兰连接盘", call["question"])
        self.assertNotIn("这个物料", call["question"])

    def test_material_node_graph_and_hybrid_resolve_reference(self):
        for mode in ("graph", "hybrid"):
            result = self.ask("这个物料的库位是什么？", mode, "法兰连接盘")
            self.assertEqual(result["status"], "answered", mode)
            self.assertIn("法兰连接盘", self.models.calls[-1]["question"])
            self.assertNotIn("这个物料", self.models.calls[-1]["question"])

    def test_graph_node_uses_start_nodes(self):
        calls = self.spy_query()
        result = self.ask("这个批次的冻结原因是什么？", "graph", "B20260706009")
        self.assertEqual(result["status"], "answered")
        self.assertTrue(calls)
        expected = self.node("B20260706009")["id"]
        self.assertEqual(calls[-1].get("start_nodes"), [expected])
        self.assertIn("质检不合格", result["answer"])

    def test_hybrid_node_uses_both_routes(self):
        calls = self.spy_query()
        result = self.ask("这个批次的冻结原因是什么？", "hybrid", "B20260706009")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["retrievalStatus"], "complete")
        expected = self.node("B20260706009")["id"]
        self.assertEqual(calls[-1].get("start_nodes"), [expected])
        source_types = {citation.get("sourceType") for citation in result["citations"]}
        self.assertIn("vector", source_types)
        self.assertIn("graph", source_types)
        self.assertTrue(result["graphRefs"]["paths"])

    def test_no_node_question_keeps_original_query(self):
        from unittest.mock import patch
        question = "批次 B20260706009 的冻结原因是什么？"
        resolved = []
        original = KnowledgeGraph.resolve_node

        def resolve_node(graph, *args, **kwargs):
            resolved.append(args)
            return original(graph, *args, **kwargs)

        with patch.object(KnowledgeGraph, "resolve_node", resolve_node):
            result = self.ask(question, "vector")
        self.assertEqual(result["status"], "answered")
        self.assertFalse(resolved)
        self.assertIn(question, self.models.calls[-1]["question"])
        self.assertNotIn("graphContext", self.models.calls[-1]["question"])

    def test_unauthorized_node_returns_404(self):
        secret = self.node("B20260709999", identity=self.bob)
        before = len(self.models.calls)
        with self.assertRaises(KnowledgeError) as denied:
            self.route.endpoint(
                ChatRequest(question="这个批次的冻结原因是什么？", library="personal",
                            retrievalMode="vector",
                            graphContext=GraphContext(nodeId=secret["id"])),
                self.alice)
        self.assertEqual(denied.exception.status, 404)
        self.assertEqual(len(self.models.calls), before)

    def test_conflicting_explicit_batch_returns_409(self):
        before = len(self.models.calls)
        with self.assertRaises(KnowledgeError) as conflict:
            self.ask("批次 B20260717006 的冻结原因是什么？", "vector", "B20260706009")
        self.assertEqual(conflict.exception.status, 409)
        self.assertIn("B20260706009", str(conflict.exception))
        self.assertIn("B20260717006", str(conflict.exception))
        self.assertEqual(len(self.models.calls), before)

    def test_cleared_context_is_not_reused(self):
        first = self.ask("这个批次的冻结原因是什么？", "vector", "B20260706009")
        self.assertEqual(first["status"], "answered")
        question = "这个批次的冻结原因是什么？"
        self.ask(question, "vector")
        self.assertEqual(self.models.calls[-1]["question"], question)
        self.assertNotIn("B20260706009", self.models.calls[-1]["question"])

    def test_frontend_sends_and_clears_node_context(self):
        page = (Path(__file__).resolve().parents[2] / "frontend-ai-workbench"
                / "src" / "pages" / "KnowledgePage.vue").read_text(encoding="utf-8")
        self.assertIn("entityType: node.type", page)
        self.assertIn("entityName: node.label", page)
        self.assertIn("source: 'graph'", page)
        self.assertIn("entityType: context.entityType", page)
        self.assertIn("entityName: context.entityName", page)
        self.assertIn("source: context.source", page)
        self.assertGreaterEqual(page.count("graphContext.value = null"), 4)
        # 模式切换只改 retrievalMode，不能顺带清空节点引用。
        for line in page.splitlines():
            if "@click=\"retrievalMode =" in line:
                self.assertNotIn("graphContext", line)


if __name__ == "__main__":
    unittest.main()
