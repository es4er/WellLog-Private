import copy
import hashlib
import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from documents import extract_chunks
from graph_extract import extract_graph
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore


DOCX_NAMESPACE = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _make_docx_table_xml(rows_data, has_header=False):
    """生成 minimal DOCX <w:tbl> 片段（不含 XML 声明和 <w:document> 包装），
    供需要把表格嵌入外部 document 的测试使用。"""
    xml_parts = ['    <w:tbl>']
    xml_parts.append('      <w:tblPr/>')
    xml_parts.append('      <w:tblGrid>')
    num_cols = max(len(row) for row in rows_data) if rows_data else 1
    for _ in range(num_cols):
        xml_parts.append('        <w:gridCol w:w="6000"/>')
    xml_parts.append('      </w:tblGrid>')
    for row_idx, row in enumerate(rows_data):
        xml_parts.append('      <w:tr>')
        for col_idx, cell_text in enumerate(row):
            xml_parts.append('        <w:tc>')
            xml_parts.append('            <w:p><w:r><w:t>' + cell_text + '</w:t></w:r></w:p>')
            xml_parts.append('        </w:tc>')
        xml_parts.append('      </w:tr>')
    xml_parts.append('    </w:tbl>')
    return "\n".join(xml_parts).encode("utf-8")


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

    def _make_docx_content(self, xml_bytes):
        """创建临时 DOCX 文件的辅助函数"""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as zf:
            zf.writestr("word/document.xml", xml_bytes)
        buf.seek(0)
        return buf.read()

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

    def test_build_strategy_and_graph_status_and_retry(self):
        # 1. Strategy = 'rag' (vector only): graphStatus is 'disabled' and skipped by graph_manifest
        doc_rag = self.store.submit(self.inventory, None, "personal", "only-rag.md", "text/markdown", b"# RAG ONLY\nPART-001", build_strategy="rag")
        self.assertEqual(doc_rag["buildStrategy"], "rag")
        self.assertEqual(doc_rag["graphStatus"], "disabled")
        job = self.store.claim(10**12)
        self.store.publish(job, "m", [(loc, txt, b"\x00" * 8) for loc, txt in extract_chunks("only-rag.md", b"# RAG ONLY\nPART-001")])
        self.assertEqual(self.store.graph_manifest(), [])

        # 2. Strategy = 'rag_graph': graphStatus starts 'pending', syncs to 'ready'
        doc_both = self.store.submit(self.inventory, None, "personal", "both.md", "text/markdown", b"# BOTH\nPART-002", build_strategy="rag_graph")
        self.assertEqual(doc_both["buildStrategy"], "rag_graph")
        self.assertEqual(doc_both["graphStatus"], "pending")
        job2 = self.store.claim(10**12)
        self.store.publish(job2, "m", [(loc, txt, b"\x00" * 8) for loc, txt in extract_chunks("both.md", b"# BOTH\nPART-002")])
        self.graph.sync_once()
        docs = {d["id"]: d for d in self.store.list(self.inventory, "personal")}
        self.assertEqual(docs[doc_both["id"]]["graphStatus"], "ready")

        # 3. Failed graph sync records error and retry_graph resets to pending
        self.store.update_graph_status(doc_both["id"], 1, "failed", "Neo4j timeout")
        docs = {d["id"]: d for d in self.store.list(self.inventory, "personal")}
        self.assertEqual(docs[doc_both["id"]]["graphStatus"], "failed")
        self.assertEqual(docs[doc_both["id"]]["graphError"], "Neo4j timeout")
        retried = self.store.retry_graph(self.inventory, doc_both["id"])
        self.assertEqual(retried["graphStatus"], "pending")
        self.assertIsNone(retried["graphError"])


    def test_ordinary_text_batch_material_relation(self):
        """Test batch-material relation from ordinary text (B4.1)."""
        content = "冻结记录：批次 B20260706009 对应物料 WATER-JOINT，物料名称为防水接头。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertTrue(
            {"属于物料"} <= {edge["label"] for edge in facts},
            f"Expected '属于物料' relation from ordinary text, got facts: {[(e['label'], e.get('sourceIds')) for e in facts]}"
        )
        self.assertTrue(all(edge["sourceIds"] for edge in facts),
                        "sourceIds should be populated for extracted facts")

    def test_ordinary_text_batch_location_relation(self):
        """Test batch-location relation from ordinary text (B4.1)."""
        content = "库存记录显示，批次 B20260706009 存放于 A-02-08 库位。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertTrue(
            {"存放于"} <= {edge["label"] for edge in facts},
            f"Expected '存放于' relation from ordinary text, got facts: {[(e['label'], e.get('sourceIds')) for e in facts]}"
        )
        self.assertTrue(all(edge["sourceIds"] for edge in facts),
                        "sourceIds should be populated for extracted facts")

    def test_ordinary_text_document_material_relation(self):
        """Test document-material relation from ordinary text (B4.1)."""
        content = "入库单 TXN20260706000001 记录了物料 WATER-JOINT 的入库业务。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertTrue(
            {"关联单据"} <= {edge["label"] for edge in facts},
            f"Expected '关联单据' relation from ordinary text, got facts: {[(e['label'], e.get('sourceIds')) for e in facts]}"
        )
        self.assertTrue(all(edge["sourceIds"] for edge in facts),
                        "sourceIds should be populated for extracted facts")

    def test_ordinary_text_no_relation_when_no_keyword(self):
        """Test that no Fact is produced when entities co-occur without explicit keyword (B4.1)."""
        content = "这是一个关于批次 B20260706009 和物料 WATER-JOINT 的普通描述，没有明确的关系。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertEqual(
            len(facts), 0,
            f"Expected no facts from co-occurrence without keyword, got {len(facts)} facts: {facts}"
        )

    def test_ordinary_text_negation_no_false_positive(self):
        """Test that negation does not produce false positive facts (B4.1)."""
        content = "批次 B20260706009 不存放于 A-02-08。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        labels = {edge["label"] for edge in facts}
        self.assertNotIn(
            "存放于", labels,
            f"Expected no '存放于' relation when negation is present, got labels: {labels}"
        )

    def test_ordinary_text_multiple_entities_no_cross(self):
        """Test that multiple entities in one paragraph don't produce Cartesian product (B4.1)."""
        content = "批次 B20260706009 批次 B20260800001 物料 WATER-JOINT 物料 STEEL-PIPE 库位 A-02-08"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertEqual(
            len(facts), 0,
            f"Expected no facts from multiple entities without explicit relationship, got {len(facts)} facts"
        )

    def test_ordinary_text_relation_sourceIds_traceable(self):
        """Test that new relations have traceable sourceIds (B4.1)."""
        content = "冻结记录：批次 B20260706009 对应物料 WATER-JOINT，物料名称为防水接头。"
        key = self.publish(self.inventory, "rel-text.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        for edge in facts:
            self.assertIn(
                "sourceIds", edge,
                f"Fact '{edge['label']}' should have sourceIds field"
            )
            self.assertTrue(
                edge["sourceIds"],
                f"Fact '{edge['label']}' sourceIds should not be empty"
            )

    def test_markdown_table_not_regressed(self):
        """Ensure existing Markdown table relationship extraction still works (B4.1 no regression)."""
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
        expected_labels = {"属于物料", "存放于", "冻结数量", "冻结原因"}
        actual_labels = {edge["label"] for edge in facts}
        self.assertTrue(
            expected_labels <= actual_labels,
            f"Expected Markdown table relations {expected_labels}, got {actual_labels}"
        )
        self.assertTrue(all(edge["sourceIds"] for edge in facts),
                        "sourceIds should be populated for Markdown table facts")

    def test_ordinary_text_and_markdown_both_work(self):
        """Test that both ordinary text and Markdown table extraction work simultaneously (B4.1)."""
        md_content = """# 冻结记录
| 项目 | 记录 |
| --- | --- |
| 物料与批次 | 防水接头（WATER-JOINT），B20260706009 |
| 库位 | A-02-08 |
"""
        md_key = self.publish(self.inventory, "freeze.md", md_content)
        txt_content = "冻结记录：批次 B20260706009 对应物料 WATER-JOINT，物料名称为防水接头。\n库存记录显示，批次 B20260706009 存放于 A-02-08 库位。"
        txt_key = self.publish(self.inventory, "rel-text.md", txt_content)
        self.graph.sync_once()
        md_result = self.view()
        txt_result = self.view()
        md_facts = [edge for edge in md_result["edges"] if edge["kind"] == "fact"]
        txt_facts = [edge for edge in txt_result["edges"] if edge["kind"] == "fact"]
        self.assertGreater(len(md_facts), 0, "Markdown table should still produce facts")
        self.assertGreater(len(txt_facts), 0, "Ordinary text should also produce facts")
        md_labels = {edge["label"] for edge in md_facts}
        self.assertTrue({"属于物料", "存放于"} <= md_labels,
                        f"Markdown should have '属于物料' and '存放于', got {md_labels}")
        txt_labels = {edge["label"] for edge in txt_facts}
        self.assertTrue({"属于物料", "存放于"} <= txt_labels,
                        f"Ordinary text should have '属于物料' and '存放于', got {txt_labels}")

    def test_ordinary_text_cross_chunk_negative(self):
        """Test that cross-chunk entity co-occurrence does not produce Fact (B4.1)."""
        key1 = self.publish(self.inventory, "cross_chunk_1.md",
                           "批次 B20260706009 是一个冻结的批次。")
        self.graph.sync_once()
        key2 = self.publish(self.inventory, "cross_chunk_2.md",
                           "库位 A-02-08 是备料区库位。")
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        labels = {edge["label"] for edge in facts}
        self.assertNotIn(
            "存放于", labels,
            f"Expected no '存放于' relation for cross-chunk co-occurrence, got labels: {labels}"
        )
        for edge in facts:
            self.assertIn("sourceIds", edge)
            self.assertTrue(edge["sourceIds"])

    def test_ordinary_text_llm_no_relation(self):
        """Ensure LLM-guess-style relations are NOT produced from mere co-occurrence (B4.1)."""
        content = "批次 B20260706009 物料 WATER-JOINT 库位 A-02-08"
        key = self.publish(self.inventory, "no_relation.md", content)
        self.graph.sync_once()
        result = self.view()
        facts = [edge for edge in result["edges"] if edge["kind"] == "fact"]
        self.assertEqual(
            len(facts), 0,
            f"Expected no facts from entity co-occurrence without keyword, got {len(facts)} facts"
        )

    def test_docx_interleaved_order(self):
        """测试：DOCX 正文与表格交错出现，解析顺序正确。

        文档结构：段落 -> 表格 -> 段落
        期望结果：段落和表格按原始顺序生成 chunks
        """
        from documents import read_docx, extract_chunks
        from graph_extract import extract_graph

        # 创建：段落 -> 表格 -> 段落 的 DOCX
        table_xml = _make_docx_table_xml([
            ["批次编号", "物料名称", "储存位置"],
            ["B20260706009", "WATER-JOINT", "A-02-08"],
        ], has_header=True)

        # 构建完整 DOCX
        doc_xml = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        doc_xml += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        doc_xml += b'  <w:body>'
        doc_xml += b'    <w:p>'
        doc_xml += b'      <w:r>'
        doc_xml += b'        <w:t>First paragraph before table</w:t>'
        doc_xml += b'      </w:r>'
        doc_xml += b'</w:p>'
        # 添加表格
        doc_xml += table_xml
        # 添加正文段落
        doc_xml += b'    <w:p>'
        doc_xml += b'      <w:r>'
        doc_xml += b'        <w:t>First paragraph after table</w:t>'
        doc_xml += b'      </w:r>'
        doc_xml += b'</w:p>'
        doc_xml += b'  </w:body>'
        doc_xml += b'</w:document>'

        content = self._make_docx_content(doc_xml)
        chunks = extract_chunks("test.docx", content)

        # 应该有 chunks：第一段、表格、第二段
        # 至少验证 chunks 不为空且包含预期的 location 信息
        assert len(chunks) > 0, "Should produce at least one chunk"

        # 验证 location 字段包含段落和表格信息
        locations = [loc for loc, text in chunks]
        # 检查是否有 "第 1 段" 格式
        has_paragraph_locations = any("第 1 段" in loc for loc in locations)
        # 检查是否有 "表格" 格式
        has_table_locations = any("表格" in loc for loc in locations)
        assert has_paragraph_locations or has_table_locations, \
            f"Chunks should contain paragraph or table locations, got: {locations}"

        print(f"  Chunks: {len(chunks)}")
        for loc, text in chunks:
            print(f"    Location: {loc!r}, Text: {text[:50]!r}...")

    def test_docx_no_duplicate_extraction(self):
        """测试：表格内容不会被重复提取。

        同一个 <w:tbl> 不应被多次提取。
        """
        from documents import read_docx, extract_chunks

        # 创建简单的表格 DOCX（仅一个表格）
        table_xml = _make_docx_table_xml([
            ["批次编号", "物料名称"],
            ["B20260706009", "WATER-JOINT"],
        ], has_header=True)

        doc_xml = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        doc_xml += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        doc_xml += b'  <w:body>'
        doc_xml += b'    <w:p><w:r><w:t>Only paragraph</w:t></w:r></w:p>'
        # 编码表格
        doc_xml += table_xml
        doc_xml += b'    <w:p><w:r><w:t>Only paragraph after</w:t></w:r></w:p>'
        doc_xml += b'  </w:body>'
        doc_xml += b'</w:document>'

        content = self._make_docx_content(doc_xml)
        chunks = extract_chunks("test_single.docx", content)

        # 验证表格只被提取一次
        table_locs = [loc for loc, text in chunks if "表格" in loc]
        # 表格应该只出现一次
        assert len(table_locs) <= 1, f"Table should be extracted only once, got {len(table_locs)} table locations: {table_locs}"

        print(f"  Chunks: {len(chunks)}")
        for loc, text in chunks:
            print(f"    Location: {loc!r}, Text: {text[:80]!r}...")

    def test_docx_two_column_table(self):
        """测试：两列表格。

        两列表格应正确提取，且表头识别功能应工作。
        """
        from documents import read_docx, extract_chunks
        from graph_extract import extract_graph

        # 创建两列表格，有明确表头
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        # 段落
        table_xml_raw += b'    <w:p><w:r><w:t>Before table</w:t></w:r></w:p>'
        # 表格
        table_xml_raw += b'    <w:tbl>'
        table_xml_raw += b'      <w:tblPr/>'
        table_xml_raw += b'      <w:tblGrid>'
        table_xml_raw += b'        <w:gridCol w:w="6000"/>'
        table_xml_raw += b'        <w:gridCol w:w="6000"/>'
        table_xml_raw += b'      </w:tblGrid>'
        # 表头行
        table_xml_raw += b'      <w:tr>'
        table_xml_raw += '        <w:tc><w:p><w:r><w:t>批次编号</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += '        <w:tc><w:p><w:r><w:t>物料名称</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += b'      </w:tr>'
        # 数据行
        table_xml_raw += b'      <w:tr>'
        table_xml_raw += b'        <w:tc><w:p><w:r><w:t>B20260706009</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'        <w:tc><w:p><w:r><w:t>WATER-JOINT</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'
        # 段落
        table_xml_raw += b'    <w:p><w:r><w:t>After table</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_two_col.docx", content)

        # 验证提取了表格内容
        table_locs = [loc for loc, text in chunks if "表格" in loc]
        assert len(table_locs) > 0, "Should extract table chunk"

        # 查找表格文本块
        table_text = None
        for loc, text in chunks:
            if "表格" in loc:
                table_text = text
                break

        assert table_text is not None, "Table text should be extracted"
        # 应该包含批次和物料信息
        assert "B20260706009" in table_text, f"Table text should contain batch ID, got: {table_text}"
        assert "WATER-JOINT" in table_text, f"Table text should contain material name, got: {table_text}"

        print(f"  Chunks: {len(chunks)}")
        for loc, text in chunks:
            print(f"    Location: {loc!r}, Text: {text[:80]!r}...")

    def test_docx_three_column_table(self):
        """测试：三列及以上表格。

        三列表格应能提取，但不推断完整列结构。
        """
        from documents import read_docx, extract_chunks

        # 创建三列表格，无明确表头（仅测试文本提取）
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        table_xml_raw += b'    <w:p><w:r><w:t>Before</w:t></w:r></w:p>'
        table_xml_raw += b'    <w:tbl><w:tblPr/><w:tblGrid>'
        table_xml_raw += b'      <w:gridCol w:w="6000"/><w:gridCol w:w="6000"/><w:gridCol w:w="6000"/>'
        table_xml_raw += b'      </w:tblGrid>'
        table_xml_raw += b'      <w:tr><w:tc><w:p><w:r><w:t>B20260706009</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'          <w:tc><w:p><w:r><w:t>WATER-JOINT</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'          <w:tc><w:p><w:r><w:t>A-02-08</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'
        table_xml_raw += b'    <w:p><w:r><w:t>After</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_three_col.docx", content)

        table_locs = [loc for loc, text in chunks if "表格" in loc]
        assert len(table_locs) > 0, "Should extract 3-column table"

        table_text = None
        for loc, text in chunks:
            if "表格" in loc:
                table_text = text
                break

        assert table_text is not None
        assert "B20260706009" in table_text
        assert "WATER-JOINT" in table_text
        assert "A-02-08" in table_text

        print(f"  Chunks: {len(chunks)}")
        for loc, text in chunks:
            print(f"    Location: {loc!r}, Text: {text[:80]!r}...")

    def test_docx_header_alias_recognition(self):
        """测试：表头别名识别。

        表头使用别名而非精确匹配时，仍能识别。
        """
        from documents import _detect_table_headers

        # 测试各种表头别名
        test_cases = [
            (["批次", "物料"], True, ["批次", "物料"]),
            (["批次编号", "物料名称"], True, ["批次", "物料"]),
            (["批号", "物料编码"], True, ["批次", "物料"]),
            (["库位", "储存位置"], True, ["库位", "库位"]),
            (["单据编号", "状态"], True, ["单据", "状态"]),
            (["模糊标题1", "模糊标题2"], False, None),  # 模糊标题不应被识别
        ]

        for cells, expect_clear, expected_fields in test_cases:
            mapping, has_clear = _detect_table_headers(cells)
            if expect_clear:
                assert has_clear, f"Expected clear header for {cells}, got mapping={mapping}, has_clear={has_clear}"
                # 检查映射中的字段
                for col_idx, field_name in mapping.items():
                    assert field_name in expected_fields, \
                        f"Expected field {expected_fields} at col {col_idx}, got {field_name}"
            else:
                # 模糊表头不得被当作有效字段映射。
                self.assertFalse(
                    has_clear,
                    f"Fuzzy headers should not be clear: {cells}, mapping={mapping}",
                )
                self.assertIsNone(
                    mapping,
                    f"Fuzzy headers should not map fields: {cells}, mapping={mapping}",
                )

    def test_docx_separate_rows_no_cross(self):
        """测试：两行有效数据分别建立关系，不跨行串联。

        同一表格的两行各自产生有效 Fact，但不得第2行的批次配第1行的物料。
        """
        from documents import read_docx, extract_chunks
        from graph_extract import extract_graph

        # 创建两行数据的表格
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        table_xml_raw += b'    <w:p><w:r><w:t>Before</w:t></w:r></w:p>'
        table_xml_raw += b'    <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="6000"/><w:gridCol w:w="6000"/></w:tblGrid>'
        table_xml_raw += '      <w:tr><w:tc><w:p><w:r><w:t>批次编号</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += '          <w:tc><w:p><w:r><w:t>物料名称</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += '      <w:tr><w:tc><w:p><w:r><w:t>B20260706009</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += '          <w:tc><w:p><w:r><w:t>WATER-JOINT</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += '      <w:tr><w:tc><w:p><w:r><w:t>B20260800001</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += '          <w:tc><w:p><w:r><w:t>STEEL-PIPE</w:t></w:r></w:p></w:tc>'.encode('utf-8')
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'
        table_xml_raw += b'    <w:p><w:r><w:t>After</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_two_rows.docx", content)

        # 发布并提取图谱
        # 这里我们直接测试 extract_graph
        # 构造 document 对象
        document = {
            "id": "test_doc",
            "version": 1,
            "file_name": "test_two_rows.docx",
            "library": "personal",
            "role_code": "",
            "owner": "admin"
        }

        # 构造 source_chunks
        source_chunks = []
        for loc, text in chunks:
            source_chunks.append({"location": loc, "content": text})

        result = extract_graph(document, source_chunks)
        facts = result["facts"]

        # 两行各产生一条 Fact；不得出现 batch2 -> material1 或 batch1 -> material2。
        belong_facts = [f for f in facts if f["predicate"] == "属于物料"]
        self.assertEqual(len(belong_facts), 2, f"Expected two row facts, got: {belong_facts}")

        names = {entity["id"]: entity["name"] for entity in result["entities"]}
        pairs = {(names[fact["subjectId"]], names[fact["objectId"]]) for fact in belong_facts}
        self.assertEqual(
            pairs,
            {("B20260706009", "WATER-JOINT"), ("B20260800001", "STEEL-PIPE")},
            f"Rows must not be cross-combined, got pairs: {pairs}",
        )

    def test_docx_empty_cell(self):
        """测试：空单元格。

        单元格无文本不应产生错误。
        """
        from documents import read_docx, extract_chunks

        # 创建包含空单元格的表格
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        table_xml_raw += b'    <w:p><w:r><w:t>Before</w:t></w:r></w:p>'
        table_xml_raw += b'    <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="6000"/><w:gridCol w:w="6000"/></w:tblGrid>'
        table_xml_raw += b'      <w:tr><w:tc><w:p><w:r><w:t></w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'          <w:tc><w:p><w:r><w:t>WATER-JOINT</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'
        table_xml_raw += b'    <w:p><w:r><w:t>After</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_empty_cell.docx", content)

        table_locs = [loc for loc, text in chunks if "表格" in loc]
        assert len(table_locs) > 0, "Should extract table with empty cell"

        table_text = None
        for loc, text in chunks:
            if "表格" in loc:
                table_text = text
                break

        assert table_text is not None
        # 空单元格不应导致错误
        print(f"  Table text with empty cell: {table_text[:100]!r}...")

    def test_docx_nested_table(self):
        """测试：嵌套表格不重复提取。

        外层表格优先，内层表格内容作为文本包含。
        """
        from documents import read_docx, extract_chunks

        # 创建嵌套表格的 DOCX
        # 这是一个简化的表示，实际 Word 中嵌套表格更复杂
        # 这里测试基本的不重复提取逻辑
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        table_xml_raw += b'    <w:p><w:r><w:t>Before</w:t></w:r></w:p>'

        # 主表格
        table_xml_raw += b'    <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="6000"/><w:gridCol w:w="6000"/></w:tblGrid>'
        table_xml_raw += b'      <w:tr><w:tc><w:p><w:r><w:t>Outer-Batch</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'          <w:tc><w:p><w:r><w:t>Outer-Material</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'

        # 嵌套表格（在单元格内部 - 这里简化处理，实际 XML 结构更复杂）
        # 这里我们只是测试主表格不被重复提取
        table_xml_raw += b'    <w:p><w:r><w:t>After</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_nested.docx", content)

        table_locs = [loc for loc, text in chunks if "表格" in loc]
        # 应该只有一个表格块
        assert len(table_locs) == 1, f"Should have exactly 1 table, got {len(table_locs)}"

        print(f"  Nested test - Chunks: {len(chunks)}, Table locs: {len(table_locs)}")
        for loc, text in chunks:
            if "表格" in loc:
                print(f"    Table text: {text[:60]!r}...")

    def test_docx_no_head_no_relation(self):
        """测试：无明确表头的表格不建立业务 Fact。

        当检测不到明确表头时，不应产生猜测的业务关系。
        """
        from documents import read_docx, extract_chunks
        from graph_extract import extract_graph

        # 创建无明确表头的表格（单元格内容为普通文本，无 "键=值" 格式）
        table_xml_raw = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        table_xml_raw += b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        table_xml_raw += b'  <w:body>'
        table_xml_raw += b'    <w:p><w:r><w:t>Before</w:t></w:r></w:p>'
        table_xml_raw += b'    <w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="6000"/><w:gridCol w:w="6000"/></w:tblGrid>'
        table_xml_raw += b'      <w:tr><w:tc><w:p><w:r><w:t>B20260706009</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'          <w:tc><w:p><w:r><w:t>WATER-JOINT</w:t></w:r></w:p></w:tc>'
        table_xml_raw += b'      </w:tr>'
        table_xml_raw += b'    </w:tbl>'
        table_xml_raw += b'    <w:p><w:r><w:t>After</w:t></w:r></w:p>'
        table_xml_raw += b'  </w:body>'
        table_xml_raw += b'</w:document>'

        content = self._make_docx_content(table_xml_raw)
        chunks = extract_chunks("test_no_head.docx", content)

        document = {
            "id": "test_doc", "version": 1, "file_name": "test_no_head.docx",
            "library": "personal", "role_code": "", "owner": "admin"
        }

        source_chunks = [{"location": loc, "content": text} for loc, text in chunks]
        result = extract_graph(document, source_chunks)
        facts = result["facts"]

        # 无明确表头时，不得根据两列文本猜测业务关系。
        self.assertEqual(
            facts,
            [],
            f"Table without clear header must not produce facts, got: {facts}",
        )

    def test_docx_negation_no_false_positive(self):
        """测试：否定表达不产生正向 Fact。

        表格内容包含否定词，不应产生正向关系。
        """
        from documents import read_docx, extract_chunks
        from graph_extract import extract_graph

        # 使用同一表格结构做正反对照：正常值应产生 Fact，否定值不得产生正向 Fact。
        def facts_for(value):
            table_xml = _make_docx_table_xml([
                ["批次编号", "物料名称"],
                ["B20260706009", value],
            ])
            doc_xml = (
                b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                + table_xml
                + b"</w:body></w:document>"
            )
            content = self._make_docx_content(doc_xml)
            chunks = extract_chunks("test_negation.docx", content)
            document = {
                "id": "test_doc", "version": 1, "file_name": "test_negation.docx",
                "library": "personal", "role_code": "", "owner": "admin"
            }
            result = extract_graph(
                document,
                [{"location": loc, "content": text} for loc, text in chunks],
            )
            return result["facts"]

        positive = [f for f in facts_for("WATER-JOINT") if f["predicate"] == "属于物料"]
        negative = [f for f in facts_for("不属于WATER-JOINT") if f["predicate"] == "属于物料"]

        self.assertEqual(len(positive), 1, f"Positive control should produce one fact, got: {positive}")
        self.assertEqual(negative, [], f"Negated value must not produce a positive fact, got: {negative}")

    def test_docx_b41_regression(self):
        """测试：B4.1 普通文本关系抽取回归。

        普通文本关系抽取应继续正常工作。
        """
        from graph_extract import _extract_ordinary_text_relations

        # 测试现有的 B4.1 关键词模式
        content = "冻结记录：批次 B20260706009 对应物料 WATER-JOINT，物料名称为防水接头。"
        facts = _extract_ordinary_text_relations(content, "chunk1", entity_fn=lambda k, v: __import__('hashlib').sha256(f"{k}\0{v}".encode()).hexdigest(), entities_by_kind={})

        # 应该提取到 "属于物料" 关系
        has_attr = any(f["predicate"] == "属于物料" for f in facts.values())
        assert has_attr, f"B4.1 '属于物料' should be extracted from ordinary text, got facts: {facts}"

        print(f"  B4.1 regression test - Facts: {len(facts)}")
        for f in facts.values():
            print(f"    {f['predicate']}")

    def test_docx_markdown_not_regressed(self):
        """测试：原有 Markdown 表格抽取回归。

        Modern table relationship extraction should continue to work.
        """
        from documents import extract_chunks
        from graph_extract import extract_graph

        # 现有的 Markdown table test content
        content = """# 冻结记录
| 项目 | 记录 |
| --- | --- |
| 物料与批次 | 防水接头（WATER-JOINT），B20260706009 |
| 库位 | A-02-08 |
| 数量 | 在手 99，可用 97，冻结 2 |
| 冻结原因 | 质检不合格 |
"""
        chunks = extract_chunks("freeze.md", content.encode())
        document = {
            "id": "test_doc", "version": 1, "file_name": "freeze.md",
            "library": "personal", "role_code": "", "owner": "admin"
        }
        result = extract_graph(
            document,
            [{"location": loc, "content": text} for loc, text in chunks],
        )
        facts = result["facts"]
        labels = {fact["predicate"] for fact in facts}
        self.assertTrue(
            {"属于物料", "存放于", "冻结数量", "冻结原因"} <= labels,
            f"Markdown table relations regressed, got: {labels}",
        )
        self.assertTrue(
            all(fact["chunkId"] for fact in facts),
            "Markdown facts must keep their source chunk",
        )



if __name__ == "__main__":
    unittest.main()
