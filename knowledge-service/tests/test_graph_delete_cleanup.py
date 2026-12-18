"""04 MD 文档内重复投影与资料删除图谱清理的定点测试。"""
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks
from graph_extract import extract_graph
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore
from test_graph import MemoryRepository

HEADER = ("| 记录编号 | 设备编号 | 设备名称 | 维护日期 | 维护类型 | 处理结果 | 责任班组 |\n"
          "|---|---|---|---|---|---|---|\n")
ROW = "| MT20261205001 | EQ-PUMP-001 | 循环水泵 | 2026-12-01 | 点检 | 运行正常 | 设备班组 A |"


def _project(chunks, name="04.md", doc_id="4" * 32):
    document = {"id": doc_id, "version": 1, "file_name": name,
                "library": "personal", "role_code": "", "owner": "alice"}
    return extract_graph(document, [{"location": location, "content": text}
                                    for location, text in chunks])


class TrackingRepository(MemoryRepository):
    def __init__(self, fail_deletes=0):
        super().__init__()
        self.fail_deletes = fail_deletes
        self.delete_calls = 0
        self.clean_calls = 0

    def delete(self, document_id):
        self.delete_calls += 1
        if self.fail_deletes > 0:
            self.fail_deletes -= 1
            raise RuntimeError("neo4j temporarily unavailable")
        super().delete(document_id)

    def clean_orphans(self):
        self.clean_calls += 1
        super().clean_orphans()


class Md04ProjectionTest(unittest.TestCase):
    def test_duplicate_overlapping_rows_collapse_within_document(self):
        chunks = [("第 1 行", HEADER + ROW), ("第 2 行", HEADER + ROW)]
        projection = _project(chunks)
        facts = [fact for fact in projection["facts"]
                 if fact["predicate"] in {"维护设备", "维护类型", "处理结果", "责任班组"}]
        self.assertEqual(len(facts), 4)
        semantic_keys = {(fact["subjectId"], fact["predicate"], fact["objectId"])
                         for fact in projection["facts"]}
        self.assertEqual(len(semantic_keys), len(projection["facts"]))
        self.assertEqual(len([e for e in projection["entities"] if e["name"] == "EQ-PUMP-001"]), 1)

    def test_repeated_extraction_is_stable(self):
        chunks = [("第 1 行", HEADER + ROW)]
        first = _project(chunks)
        second = _project(chunks)
        self.assertEqual({e["id"] for e in first["entities"]},
                         {e["id"] for e in second["entities"]})
        self.assertEqual({f["id"] for f in first["facts"]},
                         {f["id"] for f in second["facts"]})

    def test_same_relation_in_two_documents_keeps_separate_sources(self):
        chunks = [("第 1 行", HEADER + ROW)]
        first = _project(chunks, name="a.md", doc_id="a" * 32)
        second = _project(chunks, name="b.md", doc_id="b" * 32)
        first_ids = {f["id"] for f in first["facts"]}
        second_ids = {f["id"] for f in second["facts"]}
        self.assertEqual(len(first_ids), len(second_ids))
        self.assertFalse(first_ids & second_ids)


class DeleteCleanupTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("alice", "write", ())
        self.repository = TrackingRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)

    def publish(self, name, content):
        raw = content.encode("utf-8")
        document = self.store.submit(self.identity, None, "personal", name,
                                     "text/markdown", raw, None)
        job = self.store.claim(time.time())
        chunks = extract_chunks(name, raw)
        self.store.publish(job, "test-embedding",
                           [(location, text, pack_vector((1.0, 0.0)))
                            for location, text in chunks])
        return document["id"]

    def test_delete_removes_document_projection_and_keeps_shared_entities(self):
        first = self.publish("a.md", "批次 B20261205001 对应物料 MAT-FL-001。")
        second = self.publish("b.md", "批次 B20261205002 对应物料 MAT-FL-001。")
        self.graph.sync_once()
        self.assertEqual(set(self.repository.projections), {first, second})

        self.store.delete(self.identity, first)
        self.assertEqual(self.store.pending_graph_deletions(), [first])
        self.assertTrue(self.graph.delete_document(first))
        self.assertEqual(set(self.repository.projections), {second})
        self.assertEqual(self.store.pending_graph_deletions(), [])
        self.assertGreaterEqual(self.repository.clean_calls, 1)

        # 共享物料仍被第二份资料引用，不能误删。
        snapshot = self.repository.snapshot([{"id": second, "version": 1}])
        self.assertTrue(any(fact["object"]["name"] == "MAT-FL-001" for fact in snapshot[2]))

        # 删除后的文档不能再进入 GraphRAG 查询。
        result = self.graph.query(self.identity, "personal", None, "B20261205001", hops=2)
        self.assertEqual(result["entities"], [])
        self.assertEqual(result["paths"], [])

    def test_delete_failure_is_retried_and_not_reported_as_cleaned(self):
        document_id = self.publish("a.md", "批次 B20261205001 对应物料 MAT-FL-001。")
        self.graph.sync_once()
        self.store.delete(self.identity, document_id)
        self.repository.fail_deletes = 1
        self.assertFalse(self.graph.delete_document(document_id))
        self.assertEqual(self.store.pending_graph_deletions(), [document_id])

        # 下一次后台同步必须重试成功并清除任务。
        self.graph.sync_once()
        self.assertEqual(self.store.pending_graph_deletions(), [])
        self.assertNotIn(document_id, self.repository.projections)

    def test_store_delete_failure_does_not_enqueue_cleanup(self):
        with self.assertRaises(KnowledgeError):
            self.store.delete(self.identity, "f" * 32)
        self.assertEqual(self.store.pending_graph_deletions(), [])

    def test_legacy_projection_missing_from_manifest_is_deleted(self):
        document_id = self.publish("a.md", "批次 B20261205001 对应物料 MAT-FL-001。")
        self.graph.sync_once()
        # 模拟历史残留：数据库已无该文档，但图谱仍有投影。
        self.store.delete(self.identity, document_id)
        self.store.complete_graph_deletion(document_id)
        self.graph.sync_once()
        self.assertNotIn(document_id, self.repository.projections)


if __name__ == "__main__":
    unittest.main()
