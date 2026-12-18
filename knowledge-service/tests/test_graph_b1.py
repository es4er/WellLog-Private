"""B1：问题到图谱检索的单元测试。

复用 test_graph.py 的 MemoryRepository / 发布辅助方式，不启动 Neo4j。
"""
import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from knowledge_graph import KnowledgeGraph
from storage import Identity, KnowledgeError, KnowledgeStore
from test_graph import MemoryRepository


def make_docx(rows):
    """构造仅含一个表格的最小 DOCX（表头行 + 数据行）。"""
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


class B1Test(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)
        self.admin = Identity("admin", "write", ("ADMIN",))
        self.inventory = Identity("inventory", "read", ("INVENTORY",))

    def publish(self, owner, name, content, library="personal", role=None, document_id=None):
        doc = self.store.submit(owner, document_id, library, name, "text/markdown",
                                content.encode(), role)
        job = self.store.claim(time.time())
        from documents import extract_chunks
        from models import pack_vector
        chunks = extract_chunks(name, content.encode())
        self.store.publish(job, "test",
                           [(location, text, pack_vector((1.0, 0.0))) for location, text in chunks])
        return doc["id"]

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

    def query(self, question, identity=None, hops=1, limit=64):
        return self.graph.query(identity or self.inventory, "all", "INVENTORY", question, hops, limit)

    # ---- 1. 批次实体命中 ----
    def test_batch_entity_hit(self):
        self.publish_docx(self.inventory, "batch.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.query("批次 B20260706009 对应什么物料？")
        names = [e["text"] for e in result["entities"]]
        self.assertIn("B20260706009", names,
                      f"问题中的批次应被识别并命中授权实体, got {result}")
        self.assertTrue(all(e["matched"] for e in result["entities"]))

    # ---- 2. 关系检索 ----
    def test_relation_retrieval(self):
        self.publish_docx(self.inventory, "rel.docx", [
            ["批次编号", "物料名称", "储存位置"],
            ["B20260706009", "WATER-JOINT", "A-02-08"],
        ])
        self.graph.sync_once()
        result = self.query("批次 B20260706009 对应什么物料？存放在哪个库位？")
        predicates = {(r["subjectName"], r["predicate"], r["objectName"])
                      for r in result["relations"]}
        self.assertIn(("B20260706009", "属于物料", "WATER-JOINT"), predicates)
        self.assertIn(("B20260706009", "存放于", "A-02-08"), predicates)
        self.assertTrue(result["sources"], "每条关系都应带来源证据")

    # ---- 3. 两跳路径 ----
    def test_two_hop_path(self):
        self.publish_docx(self.inventory, "hop1.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.publish(self.inventory, "hop2.md",
                     "# 记录\n| 项目 | 记录 |\n| --- | --- |\n"
                     "| 物料 | WATER-JOINT |\n| 库位 | B-01-05 |\n")
        self.graph.sync_once()
        result = self.query("B20260706009 相关物料的库位", hops=2)
        two_hop = [p for p in result["paths"] if len(p["relations"]) == 2]
        self.assertTrue(two_hop, f"应找到两跳路径, got {result['paths']}")
        self.assertTrue(any(p["nodes"][-1].startswith("e:") for p in two_hop))

    # ---- 4. 跳数上限 ----
    def test_hop_cap(self):
        self.publish_docx(self.inventory, "cap1.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.publish(self.inventory, "cap2.md",
                     "# 记录\n| 项目 | 记录 |\n| --- | --- |\n"
                     "| 物料 | WATER-JOINT |\n| 库位 | B-01-05 |\n")
        self.publish_docx(self.inventory, "cap3.docx", [
            ["批次编号", "储存位置"],
            ["B20260800001", "B-01-05"],
        ])
        self.graph.sync_once()
        result = self.query("B20260706009", hops=2)
        self.assertTrue(result["paths"])
        self.assertTrue(all(len(p["relations"]) <= 2 for p in result["paths"]),
                        "hops=2 不应返回第三跳")
        three_hop = [p for p in result["paths"] if len(p["relations"]) == 3]
        self.assertEqual(three_hop, [])

    # ---- 5. Mention 隔离 ----
    def test_mention_not_business_relation(self):
        self.publish(self.inventory, "mention.md",
                     "批次 B20260706009 物料 WATER-JOINT 库位 A-02-08")
        self.graph.sync_once()
        result = self.query("B20260706009", hops=2)
        self.assertEqual(result["paths"], [],
                         "仅有 Mention、没有 Fact 时不能返回业务关系路径")
        self.assertEqual(result["relations"], [])
        self.assertEqual(result["message"], "未找到明确关系。")

    # ---- 6. 无关系 ----
    def test_no_relation(self):
        self.publish(self.inventory, "only.md", "批次 B20260706009 是一条普通记录。")
        self.graph.sync_once()
        result = self.query("B20260706009")
        self.assertEqual(result["paths"], [])
        self.assertTrue(result["entities"], "实体应命中但无关系")

    # ---- 7. 同名实体 ----
    def test_same_name_entity_isolation(self):
        self.publish(self.inventory, "a.md",
                     "# 记录\n| 项目 | 记录 |\n| --- | --- |\n"
                     "| 物料 | WATER-JOINT |\n| 库位 | A-02-08 |\n")
        self.publish(self.admin, "b.md",
                     "# 记录\n| 项目 | 记录 |\n| --- | --- |\n"
                     "| 物料 | WATER-JOINT |\n| 库位 | B-02-02 |\n")
        self.graph.sync_once()
        result = self.query("WATER-JOINT")
        payload = json.dumps(result, ensure_ascii=False)
        self.assertNotIn("B-02-02", payload, "不能返回其他用户同名实体的来源/关系")
        self.assertNotIn("b.md", payload)
        self.assertIn("A-02-08", payload)

    # ---- 8. 无权限 ----
    def test_no_permission(self):
        self.publish_docx(self.admin, "secret.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.query("B20260706009")
        self.assertEqual(result["entities"], [], "无权限的实体不应出现在结果中")
        self.assertEqual(result["paths"], [])
        self.assertEqual(result["sources"], [])

    # ---- 9. 过期来源 ----
    def test_stale_source(self):
        doc_id = self.publish_docx(self.inventory, "stale.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        before = self.query("B20260706009")
        self.assertTrue(before["relations"])
        # 替换为不含关系的新版本（不同步图谱）
        self.publish(self.inventory, "stale.md", "普通描述，没有关系。",
                     document_id=doc_id)
        after = self.query("B20260706009")
        self.assertEqual(after["paths"], [], "旧版本证据不得返回")
        self.assertEqual(after["sources"], [])

    # ---- 10. 多来源关系 ----
    def test_multi_source_relation(self):
        for name in ("m1.docx", "m2.docx"):
            self.publish_docx(self.inventory, name, [
                ["批次编号", "物料名称"],
                ["B20260706009", "WATER-JOINT"],
            ])
        self.graph.sync_once()
        result = self.query("B20260706009")
        material_relations = [r for r in result["relations"] if r["predicate"] == "属于物料"]
        self.assertEqual(len(material_relations), 1)
        self.assertGreaterEqual(len(material_relations[0]["sourceIds"]), 2,
                                "同一逻辑关系应保留多个有效来源")
        self.assertGreaterEqual(len(material_relations[0]["sources"]), 2)

    # ---- 11. 实体歧义/多候选不合并 ----
    def test_multiple_candidates_not_merged(self):
        self.publish_docx(self.inventory, "c1.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.publish_docx(self.inventory, "c2.docx", [
            ["批次编号", "物料名称"],
            ["B20260800001", "STEEL-PIPE"],
        ])
        self.graph.sync_once()
        result = self.query("批次 B20260706009 B20260800001 对应什么物料")
        texts = {e["text"] for e in result["entities"]}
        self.assertEqual(texts, {"B20260706009", "B20260800001"})
        pairs = {(r["subjectName"], r["objectName"]) for r in result["relations"]}
        self.assertIn(("B20260706009", "WATER-JOINT"), pairs)
        self.assertIn(("B20260800001", "STEEL-PIPE"), pairs)
        self.assertNotIn(("B20260706009", "STEEL-PIPE"), pairs,
                         "不能把多个不同实体合并成一条关系")

    # ---- 12. 空问题或无实体问题 ----
    def test_empty_or_no_entity_question(self):
        self.graph.sync_once()
        empty = self.query("")
        self.assertEqual(empty["entities"], [])
        self.assertEqual(empty["paths"], [])
        none = self.query("请问这个情况怎么样？")
        self.assertEqual(none["entities"], [])
        self.assertEqual(none["paths"], [])

    # ---- 13. 图谱不可用 ----
    def test_graph_unavailable(self):
        graph = KnowledgeGraph(self.store, None)
        with self.assertRaises(KnowledgeError) as denied:
            graph.query(self.inventory, "all", "INVENTORY", "B20260706009")
        self.assertEqual(denied.exception.status, 503)

    # ---- 14. 现有 view() 行为不变 ----
    def test_view_unchanged(self):
        self.publish_docx(self.inventory, "view.docx", [
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ])
        self.graph.sync_once()
        result = self.graph.view(self.inventory, "all", "INVENTORY", "", None, 160)
        self.assertTrue(result["nodes"])
        self.assertTrue(result["edges"])
        filtered = self.graph.view(self.inventory, "all", "INVENTORY", "WATER-JOINT", None, 160)
        self.assertTrue(filtered["nodes"])


if __name__ == "__main__":
    unittest.main()
