"""B4 修复：DOCX 纵向表 '│' 证据的数字/文本字段校验，以及 GraphRAG 证据入链。"""
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks
from graph_extract import extract_graph
from knowledge_graph import KnowledgeGraph
from models import (FIELD_SUPPORTED, _field_evaluation, _field_values,
                    answer_coverage)
from storage import Identity, KnowledgeStore
from test_graph import MemoryRepository
from models import pack_vector

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
DOCX = "01_DOCX_库存批次与冻结记录_modified.docx"

# 实际数据库中旧 chunks 的纵向表渲染格式（DOCX_TABLE_COL_SEP = U+2502）。
VERTICAL_EVIDENCE = (
    "字段  │  值\n"
    "批次编号  │  B20261205001\n"
    "物料名称  │  不锈钢法兰连接盘\n"
    "物料编码  │  MAT-FL-001\n"
    "库位  │  A-04-01\n"
    "在手数量  │  100 件\n"
    "可用数量  │  80 件\n"
    "冻结数量  │  20 件\n"
    "冻结原因  │  质检不合格\n"
    "冻结记录编号  │  FZ202612050001\n"
    "关联入库单  │  INBOUND20261205001"
)

NUMERIC_ANSWER = ("批次 B20261205001：在手数量 100 件，可用数量 80 件，"
                  "冻结数量 20 件。[S1]")


class VerticalEvidenceParseTest(unittest.TestCase):
    def test_numeric_fields_with_unicode_separator(self):
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "在手数量"), ["100"])
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "可用数量"), ["80"])
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "冻结数量"), ["20"])

    def test_text_fields_with_unicode_separator(self):
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "物料"),
                         ["不锈钢法兰连接盘", "MAT-FL-001"])
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "库位"), ["A-04-01"])
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "冻结原因"), ["质检不合格"])
        self.assertEqual(_field_values(VERTICAL_EVIDENCE, "冻结记录"),
                         ["FZ202612050001"])

    def test_numeric_field_evaluation_supported(self):
        for field, value in (("在手数量", "100"), ("可用数量", "80"), ("冻结数量", "20")):
            with self.subTest(field=field):
                status, branch = _field_evaluation(field, VERTICAL_EVIDENCE, NUMERIC_ANSWER)
                self.assertEqual(status, FIELD_SUPPORTED)
                self.assertEqual(branch, "numeric_value")
                self.assertIn(value, NUMERIC_ANSWER)

    def test_question_coverage_passes_with_real_evidence(self):
        question = "批次 B20261205001 的在手数量、可用数量、冻结数量分别是多少？"
        evidence = [{"id": "S1", "text": VERTICAL_EVIDENCE}]
        covered, missing, unknown = answer_coverage(
            question, NUMERIC_ANSWER, evidence, ["S1"])
        self.assertTrue(covered, missing)
        self.assertEqual(missing, [])

    def test_extracted_docx_evidence_also_supported(self):
        _, projection = _project_file()
        evidence_text = "\n".join(chunk["text"] for chunk in projection["chunks"])
        for field, value in (("在手数量", "100"), ("可用数量", "80"), ("冻结数量", "20")):
            with self.subTest(field=field):
                self.assertIn(value, _field_values(evidence_text, field))
                status, _ = _field_evaluation(field, evidence_text, NUMERIC_ANSWER)
                self.assertEqual(status, FIELD_SUPPORTED)


def _project_file():
    document = {"id": "d" * 32, "version": 1, "file_name": DOCX,
                "library": "personal", "role_code": "", "owner": "alice"}
    chunks = extract_chunks(DOCX, (MATERIALS / DOCX).read_bytes())
    projection = extract_graph(document, [{"location": location, "content": text}
                                          for location, text in chunks])
    return document, projection


class GraphEvidenceEntryTest(unittest.TestCase):
    """验证 GraphRAG 模式下图谱路径能进入 answer_from_graph 的 citations。"""

    def test_graph_relations_reach_final_answer(self):
        from rag import answer_from_graph

        class AllCiteModels:
            class _Settings:
                mode = "local"
            settings = _Settings()

            def answer(self, question, evidence, user):
                ids = [item["id"] for item in evidence]
                return {
                    "answer": ("批次 B20261205001：在手数量 100 件，可用数量 80 件，"
                               "冻结数量 20 件。" + "".join(f"[{i}]" for i in ids)),
                    "status": "answered", "citation_ids": ids,
                }

        class StillActiveStore:
            def all_still_active(self, identity, versions):
                return True

        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / "knowledge.sqlite3")
            store.initialize()
            graph = KnowledgeGraph(store, MemoryRepository())
            identity = Identity("alice", "write", ())
            raw = (MATERIALS / DOCX).read_bytes()
            document = store.submit(identity, None, "personal", DOCX,
                                    "application/vnd.openxmlformats-officedocument."
                                    "wordprocessingml.document", raw, None)
            job = store.claim(time.time())
            chunks = extract_chunks(DOCX, raw)
            store.publish(job, "test-embedding",
                          [(location, text, pack_vector((1.0, 0.0)))
                           for location, text in chunks])
            graph.sync_once()

            question = "B20261205001 的在手数量、可用数量、冻结数量分别是多少？"
            graph_result = graph.query(identity, "personal", None, question, hops=2)
            self.assertGreater(graph_result["stats"]["paths"], 0)
            self.assertTrue(graph_result["relations"])

            answer = answer_from_graph(StillActiveStore(), AllCiteModels(), identity,
                                       question, graph_result,
                                       contextualized_question=question)
            self.assertEqual(answer["status"], "answered")
            citations = answer["citations"]
            self.assertTrue(citations)
            self.assertTrue(all(item["sourceType"] == "graph" for item in citations))
            self.assertTrue(answer["graphRefs"]["paths"])


if __name__ == "__main__":
    unittest.main()
