import copy
import json
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks
from graph_extract import extract_graph
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore


class MemoryRepository:
    def __init__(self):
        self.projections = {}
        self.after_snapshot = None

    def manifest(self):
        return {key: value["document"]["signature"] for key, value in self.projections.items()}

    def replace(self, projection):
        self.projections[projection["document"]["id"]] = copy.deepcopy(projection)
        self.projections[projection["document"]["id"]]["document"]["syncedAt"] = "2026-11-22T00:00:00Z"

    def delete(self, key):
        del self.projections[key]

    def clean_orphans(self):
        pass

    def close(self):
        pass

    def snapshot(self, sources):
        allowed = {(item["id"], item["version"]) for item in sources}
        docs, mentions, facts = [], [], []
        for projection in self.projections.values():
            document = projection["document"]
            if (document["id"], document["version"]) not in allowed:
                continue
            docs.append(document)
            chunks = {chunk["id"]: chunk for chunk in projection["chunks"]}
            entities = {entity["id"]: entity for entity in projection["entities"]}
            for row in projection["mentions"]:
                mentions.append({"documentId": document["id"], "chunk": chunks[row["chunkId"]], "entity": entities[row["entityId"]]})
            for row in projection["facts"]:
                facts.append({"documentId": document["id"], "chunk": chunks[row["chunkId"]], "fact": row,
                              "subject": entities[row["subjectId"]], "object": entities[row["objectId"]]})
        if self.after_snapshot:
            self.after_snapshot()
        return docs, mentions, facts


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.admin = Identity("admin", "write", ("ADMIN",))
        self.inventory = Identity("inventory", "read", ("INVENTORY",))
        self.warehouse = Identity("warehouse", "read", ("WAREHOUSE",))

    def publish(self, owner, name, content, library="personal", role=None, document_id=None):
        doc = self.store.submit(owner, document_id, library, name, "text/markdown", content.encode(), role)
        job = self.store.claim(time.time())
        chunks = extract_chunks(name, content.encode())
        self.store.publish(job, "test", [(location, text, pack_vector((1.0, 0.0))) for location, text in chunks])
        return doc["id"]

    def view(self, identity=None, library="all", role="INVENTORY", q="", document_id=None, limit=160):
        return self.graph.view(identity or self.inventory, library, role, q, document_id, limit)

    def test_graph_never_leaks_private_nodes_sources_or_shared_entity_degree(self):
        self.publish(self.admin, "public.md", "GLOBAL-COMMON", "system")
        self.publish(self.admin, "job.md", "JOB-INVENTORY", "role", "INVENTORY")
        self.publish(self.admin, "admin-private.md", "PRIVATE-ADMIN GLOBAL-COMMON")
        self.publish(self.inventory, "inventory-private.md", "PRIVATE-INVENTORY GLOBAL-COMMON")
        self.graph.sync_once()
        visible = self.view()
        text = json.dumps(visible)
        self.assertNotIn("PRIVATE-ADMIN", text)
        self.assertNotIn("admin-private.md", text)
        self.assertEqual(visible["stats"]["documents"], 3)
        shared = next(node for node in visible["nodes"] if node["label"] == "GLOBAL-COMMON")
        self.assertEqual(shared["degree"], 2)
        admin_text = json.dumps(self.view(self.admin))
        self.assertNotIn("PRIVATE-INVENTORY", admin_text)
        with self.assertRaises(KnowledgeError) as denied:
            self.view(self.warehouse, "role")
        self.assertEqual(denied.exception.status, 403)
        self.assertEqual(self.view(self.warehouse, role="WAREHOUSE")["stats"]["documents"], 1)

    def test_replace_delete_and_read_race_do_not_return_old_evidence(self):
        key = self.publish(self.inventory, "record.md", "OLD-RECORD")
        self.graph.sync_once()
        self.assertIn("OLD-RECORD", json.dumps(self.view()))
        self.publish(self.inventory, "record.md", "NEW-RECORD", document_id=key)
        waiting = self.view()
        self.assertEqual(waiting["status"], "syncing")
        self.assertEqual(waiting["nodes"], [])
        self.graph.sync_once()
        updated = self.view()
        self.assertIn("NEW-RECORD", json.dumps(updated))
        self.assertNotIn("OLD-RECORD", json.dumps(updated))
        self.assertTrue(all(source["version"] == 2 for source in updated["sources"]))
        self.repository.after_snapshot = lambda: self.store.delete(self.inventory, key)
        with self.assertRaises(KnowledgeError) as stale:
            self.view()
        self.assertEqual(stale.exception.status, 409)
        self.repository.after_snapshot = None
        self.assertEqual(self.view()["nodes"], [])
        self.graph.sync_once()
        self.assertNotIn(key, self.repository.projections)

    def test_business_facts_require_explicit_records_and_keep_evidence(self):
        content = """# 冻结记录
| 项目 | 记录 |
| --- | --- |
| 物料与批次 | 防水接头（WATER-JOINT），B20260706009 |
| 库位 | A-02-08 |
| 数量 | 在手 99，可用 97，冻结 2 |
| 冻结原因 | 质检不合格 |
"""
        key = self.publish(self.inventory, "freeze.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertTrue({"属于物料", "存放于", "冻结数量", "冻结原因"} <= {edge["label"] for edge in facts})
        self.assertTrue(all(source["documentId"] == key and source["location"] for source in result["sources"]))
        self.assertTrue(all(edge["sourceIds"] for edge in facts))
        doc = self.store.graph_manifest()[0]
        mere_mentions = extract_graph(doc, [{"location": "line 1", "content": "B20260706009 WATER-JOINT A-02-08"}])
        self.assertEqual(mere_mentions["facts"], [])
        zone = extract_graph(doc, [{"location": "line 1", "content": "盘点范围 ZONE-QC"}])
        self.assertEqual(next(e["type"] for e in zone["entities"] if e["name"] == "ZONE-QC"), "库区")

    def test_keyword_filter_limits_and_unknown_document_do_not_cross_scope(self):
        for index in range(25):
            self.publish(self.inventory, f"doc-{index}.md", f"# 项目\nPART-CODE-{index}")
        secret = self.publish(self.admin, "admin.md", "PRIVATE-ADMIN")
        self.graph.sync_once()
        limited = self.view(limit=20)
        self.assertEqual(len(limited["nodes"]), 20)
        self.assertTrue(limited["truncated"])
        self.assertEqual(self.view(q="PRIVATE-ADMIN")["nodes"], [])
        self.assertTrue(self.view(q="PART-CODE-23")["nodes"])
        with self.assertRaises(KnowledgeError) as denied:
            self.view(document_id=secret)
        self.assertEqual(denied.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
