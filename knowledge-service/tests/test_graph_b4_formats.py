"""B4 四格式图谱抽取定点测试（使用实际演示资料，不编造编号）。"""
import tempfile
import time
import unittest
from pathlib import Path

from pypdf import PdfReader

from documents import extract_chunks, split_blocks
from graph_extract import EXTRACTOR_VERSION, extract_graph, signature, stable_id
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from storage import Identity, KnowledgeStore
from test_graph import MemoryRepository

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
DOCX = "01_DOCX_库存批次与冻结记录_modified.docx"
PDF = "02_PDF_入库与质检业务记录_regen.pdf"
TXT = "03A_TXT_生产领料记录_UTF16_LE.txt"
MD = "04_MD_设备维护长表格_36条记录.md"


def _document(name, doc_id="a" * 32, version=1):
    return {"id": doc_id, "version": version, "file_name": name,
            "library": "personal", "role_code": "", "owner": "alice"}


def _project(name, chunks, doc_id="a" * 32, version=1):
    document = _document(name, doc_id, version)
    projection = extract_graph(document, [{"location": location, "content": text}
                                          for location, text in chunks])
    return document, projection


def _project_file(name):
    return _project(name, extract_chunks(name, (MATERIALS / name).read_bytes()))


def _entity_names(projection):
    return {entity["id"]: (entity["type"], entity["name"])
            for entity in projection["entities"]}


def _triples(projection):
    names = _entity_names(projection)
    result = set()
    for fact in projection["facts"]:
        subject = names.get(fact["subjectId"])
        obj = names.get(fact["objectId"])
        if subject and obj:
            result.add((subject[0], subject[1], fact["predicate"], obj[0], obj[1]))
    return result


def _pdf_text_chunks():
    reader = PdfReader(str(MATERIALS / PDF))
    chunks = []
    for index, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            chunks.extend(split_blocks([(f"第 {index} 页", text)]))
    return reader, chunks


class DocxB4Test(unittest.TestCase):
    def setUp(self):
        self.document, self.projection = _project_file(DOCX)
        self.triples = _triples(self.projection)

    def test_batch_a_relations_are_complete(self):
        expected = {
            ("批次", "B20261205001", "属于物料", "物料", "MAT-FL-001"),
            ("批次", "B20261205001", "物料名称", "物料", "不锈钢法兰连接盘"),
            ("批次", "B20261205001", "存放于", "库位", "A-04-01"),
            ("批次", "B20261205001", "在手数量", "库存指标", "在手数量 100 件"),
            ("批次", "B20261205001", "可用数量", "库存指标", "可用数量 80 件"),
            ("批次", "B20261205001", "冻结数量", "库存指标", "冻结数量 20 件"),
            ("批次", "B20261205001", "冻结原因", "异常原因", "质检不合格"),
            ("批次", "B20261205001", "冻结记录", "单据", "FZ202612050001"),
            ("批次", "B20261205001", "业务单据", "单据", "INBOUND20261205001"),
        }
        self.assertTrue(expected <= self.triples, expected - self.triples)

    def test_freeze_number_not_misused_as_batch_subject(self):
        self.assertFalse(any(
            subject_type == "批次" and subject_name == "FZ202612050001"
            and predicate in {"属于物料", "存放于"}
            for subject_type, subject_name, predicate, _, _ in self.triples))


class TxtB4Test(unittest.TestCase):
    def setUp(self):
        self.document, self.projection = _project_file(TXT)
        self.triples = _triples(self.projection)

    def test_first_issue_relations(self):
        expected = {
            ("单据", "ISSUE20261205001", "对应工单", "单据", "WO20261205001"),
            ("单据", "ISSUE20261205001", "涉及物料", "物料", "MAT-MOTOR-011"),
            ("单据", "ISSUE20261205001", "发料库位", "库位", "D-03-02"),
            ("单据", "ISSUE20261205001", "需求数量", "库存指标", "需求数量 12 件"),
            ("单据", "ISSUE20261205001", "实际发料数量", "库存指标", "实际发料数量 12 件"),
            ("单据", "PICK20261205001", "对应领料单", "单据", "ISSUE20261205001"),
        }
        self.assertTrue(expected <= self.triples, expected - self.triples)

    def test_later_record_is_extracted(self):
        expected = {
            ("单据", "ISSUE20261205003", "涉及物料", "物料", "MAT-SEAL-013"),
            ("单据", "ISSUE20261205003", "发料库位", "库位", "D-04-01"),
            ("单据", "ISSUE20261205003", "实际发料数量", "库存指标", "实际发料数量 30 件"),
        }
        self.assertTrue(expected <= self.triples, expected - self.triples)


class MarkdownB4Test(unittest.TestCase):
    def setUp(self):
        self.document, self.projection = _project_file(MD)
        self.triples = _triples(self.projection)

    def test_maintenance_records(self):
        expected = {
            ("单据", "MT20261205016", "维护设备", "设备", "EQ-ROBOT-034"),
            ("单据", "MT20261205016", "设备名称", "设备名称", "自动搬运机器人"),
            ("单据", "MT20261205016", "维护类型", "维护类型", "维修"),
            ("单据", "MT20261205016", "处理结果", "处理结果", "更换驱动轮组件后恢复运行"),
            ("单据", "MT20261205017", "维护设备", "设备", "EQ-OVEN-035"),
            ("单据", "MT20261205018", "维护设备", "设备", "EQ-CRANE-036"),
        }
        self.assertTrue(expected <= self.triples, expected - self.triples)

    def test_headerless_continuation_rows_are_parsed(self):
        self.assertIn(("单据", "MT20261205010", "维护设备", "设备", "EQ-MOTOR-002"),
                      self.triples)


class PdfB4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader, chunks = _pdf_text_chunks()
        cls.document, cls.projection = _project(PDF, chunks)
        cls.triples = _triples(cls.projection)

    def test_blank_first_page_is_reported(self):
        # 实际 PDF 首页无文本层；当前 read_pdf 按设计会拒绝，需要重新生成 PDF。
        self.assertEqual(len(self.reader.pages), 3)
        self.assertFalse((self.reader.pages[0].extract_text() or "").strip())

    def test_batch_material_and_documents(self):
        expected = {
            ("批次", "B20261205001", "属于物料", "物料", "不锈钢法兰连接盘"),
            ("批次", "B20261205001", "存放于", "库位", "A-04-01"),
            ("批次", "B20261205001", "业务单据", "单据", "INBOUND20261205001"),
            ("批次", "B20261205001", "业务单据", "单据", "PDF-IN-2026-001"),
            ("批次", "B20261205001", "冻结记录", "单据", "FZ202612050001"),
            ("批次", "B20261205001", "冻结原因", "异常原因", "质检不合格"),
            ("批次", "B20261205001", "状态", "状态", "已冻结"),
            ("批次", "B20261205001", "在手数量", "库存指标", "在手数量 100 件"),
        }
        self.assertTrue(expected <= self.triples, expected - self.triples)


class NegativeB4Test(unittest.TestCase):
    def test_adjacent_markdown_rows_are_not_cross_linked(self):
        _, projection = _project_file(MD)
        triples = _triples(projection)
        self.assertNotIn(("单据", "MT20261205001", "维护设备", "设备", "EQ-MOTOR-002"), triples)
        self.assertIn(("单据", "MT20261205001", "维护设备", "设备", "EQ-PUMP-001"), triples)

    def test_adjacent_txt_records_are_not_cross_linked(self):
        _, projection = _project_file(TXT)
        triples = _triples(projection)
        self.assertNotIn(("单据", "ISSUE20261205001", "涉及物料", "物料", "MAT-BOLT-012"), triples)
        self.assertIn(("单据", "ISSUE20261205002", "涉及物料", "物料", "MAT-BOLT-012"), triples)

    def test_field_definitions_do_not_create_business_facts(self):
        content = ("- 记录编号：维护记录唯一编号。\n"
                   "- 设备编号：设备唯一标识。\n"
                   "- 设备名称：设备规范名称。\n"
                   "- 维护日期：实际维护日期。\n")
        _, projection = _project("definitions.md", [("第 1–4 行", content)])
        self.assertEqual(projection["facts"], [])

    def test_cooccurrence_without_relation_keyword_creates_no_fact(self):
        content = "批次 B20261205001 和物料 MAT-FL-001 同时出现，但没有明确关系。"
        _, projection = _project("co.md", [("第 1 行", content)])
        self.assertEqual(projection["facts"], [])


class FactSourceAndVersionTest(unittest.TestCase):
    def test_every_fact_keeps_chunk_source_and_document_version(self):
        for name in (DOCX, TXT, MD):
            with self.subTest(name=name):
                document, projection = _project_file(name)
                chunk_ids = {chunk["id"] for chunk in projection["chunks"]}
                locations = {chunk["id"]: chunk["location"] for chunk in projection["chunks"]}
                self.assertEqual(projection["document"]["version"], document["version"])
                self.assertEqual(projection["document"]["signature"], signature(document))
                self.assertTrue(projection["facts"])
                for fact in projection["facts"]:
                    self.assertIn(fact["chunkId"], chunk_ids)
                    self.assertTrue(locations[fact["chunkId"]])

    def test_version_bump_changes_signature(self):
        document = _document(DOCX)
        old = stable_id("records-v2", "|".join(str(document[key]) for key in (
            "id", "version", "file_name", "library", "role_code", "owner")))
        self.assertEqual(EXTRACTOR_VERSION, "records-v5")
        self.assertNotEqual(signature(document), old)


class ReprojectionTest(unittest.TestCase):
    def test_sync_replaces_stale_projection_without_duplicates(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / "knowledge.sqlite3")
            store.initialize()
            repository = MemoryRepository()
            graph = KnowledgeGraph(store, repository)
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
            first = repository.projections[document["id"]]
            first_count = len(first["facts"])
            self.assertGreater(first_count, 0)

            # 模拟旧版本签名：sync 必须因签名不同而重新投影，而不是追加重复关系。
            repository.projections[document["id"]]["document"]["signature"] = "records-v2-old"
            graph.sync_once()
            second = repository.projections[document["id"]]
            self.assertEqual(len(repository.projections), 1)
            self.assertEqual(second["document"]["signature"],
                             signature(store.graph_manifest()[0]))
            self.assertEqual(len(second["facts"]), first_count)


if __name__ == "__main__":
    unittest.main()
