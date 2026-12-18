"""实体类型规范化、库存指标归一与多来源保留的定点测试。"""
import unittest
from pathlib import Path

from documents import extract_chunks
from graph_extract import (EXTRACTOR_VERSION, _quantity_metric_name,
                           extract_graph, signature, stable_id)

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
DOCX = "01_DOCX_库存批次与冻结记录_modified.docx"


def _project(chunks, name="synthetic.md", doc_id="d" * 32):
    document = {"id": doc_id, "version": 1, "file_name": name,
                "library": "personal", "role_code": "", "owner": "alice"}
    projection = extract_graph(document, [{"location": location, "content": text}
                                          for location, text in chunks])
    return document, projection


def _by_name(projection, name):
    return [entity for entity in projection["entities"] if entity["name"] == name]


class CodeClassificationTest(unittest.TestCase):
    def setUp(self):
        content = ("PDF-IN-2026-001\nEQ-PUMP-001\nMAT-FL-001\n"
                   "A-04-01\nB20261205001\n")
        _, self.projection = _project([("第 1 行", content)])

    def test_order_code_is_document_not_material(self):
        rows = _by_name(self.projection, "PDF-IN-2026-001")
        self.assertEqual([entity["type"] for entity in rows], ["单据"])

    def test_device_code_is_device_not_material(self):
        rows = _by_name(self.projection, "EQ-PUMP-001")
        self.assertEqual([entity["type"] for entity in rows], ["设备"])

    def test_material_code_stays_material(self):
        rows = _by_name(self.projection, "MAT-FL-001")
        self.assertEqual([entity["type"] for entity in rows], ["物料"])

    def test_location_and_batch_unchanged(self):
        self.assertEqual([entity["type"] for entity in _by_name(self.projection, "A-04-01")],
                         ["库位"])
        self.assertEqual([entity["type"] for entity in _by_name(self.projection, "B20261205001")],
                         ["批次"])

    def test_device_prefix_question_kind_matches_stored(self):
        from graph_extract import code_kind
        self.assertEqual(code_kind("EQ-PUMP-001"), "设备")
        self.assertEqual(code_kind("MAT-FL-001"), "物料")


class MaterialNameDedupTest(unittest.TestCase):
    def test_material_name_has_single_entity(self):
        document, projection = _project(
            extract_chunks(DOCX, (MATERIALS / DOCX).read_bytes()), DOCX)
        rows = _by_name(projection, "不锈钢法兰连接盘")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "物料")
        # 物料编码与物料名称仍是不同实体，不能被强行合并。
        self.assertEqual(len(_by_name(projection, "MAT-FL-001")), 1)
        self.assertNotEqual(_by_name(projection, "MAT-FL-001")[0]["id"], rows[0]["id"])


class QuantityNormalizationTest(unittest.TestCase):
    def test_missing_unit_and_piece_unit_are_same_node(self):
        self.assertEqual(_quantity_metric_name("在手数量", "100"),
                         _quantity_metric_name("在手数量", "100 件"))
        self.assertEqual(_quantity_metric_name("在手数量", "100 件"), "在手数量 100 件")

    def test_different_units_are_distinct(self):
        self.assertNotEqual(_quantity_metric_name("在手数量", "100 件"),
                            _quantity_metric_name("在手数量", "100 箱"))

    def test_100_and_100_pieces_share_one_entity(self):
        chunks = [
            ("第 1 行", "批次=B20261205001\n物料=MAT-FL-001\n在手数量=100"),
            ("第 2 行", "批次=B20261205002\n物料=MAT-EL-002\n在手数量=100 件"),
        ]
        _, projection = _project(chunks)
        indicators = _by_name(projection, "在手数量 100 件")
        self.assertEqual(len(indicators), 1)
        object_ids = {fact["objectId"] for fact in projection["facts"]
                      if fact["predicate"] == "在手数量"}
        self.assertEqual(object_ids, {indicators[0]["id"]})


class MultiSourceAndIdempotenceTest(unittest.TestCase):
    def test_same_relation_from_two_documents_is_preserved(self):
        chunks = [("第 1 行", "批次=B20261205001\n物料=MAT-FL-001")]
        _, first = _project(chunks, name="a.md", doc_id="a" * 32)
        _, second = _project(chunks, name="b.md", doc_id="b" * 32)
        first_facts = [fact for fact in first["facts"] if fact["predicate"] == "属于物料"]
        second_facts = [fact for fact in second["facts"] if fact["predicate"] == "属于物料"]
        self.assertEqual(len(first_facts), 1)
        self.assertEqual(len(second_facts), 1)
        self.assertNotEqual(first_facts[0]["id"], second_facts[0]["id"])

    def test_duplicate_rows_within_one_document_are_collapsed(self):
        chunks = [
            ("第 1 行", "批次=B20261205001\n物料=MAT-FL-001"),
            ("第 2 行", "批次=B20261205001\n物料=MAT-FL-001"),
        ]
        _, projection = _project(chunks)
        facts = [fact for fact in projection["facts"] if fact["predicate"] == "属于物料"]
        self.assertEqual(len(facts), 1)

    def test_extraction_is_deterministic_and_idempotent(self):
        chunks = extract_chunks(DOCX, (MATERIALS / DOCX).read_bytes())
        first = _project(chunks)[1]
        second = _project(chunks)[1]
        self.assertEqual({entity["id"] for entity in first["entities"]},
                         {entity["id"] for entity in second["entities"]})
        self.assertEqual({fact["id"] for fact in first["facts"]},
                         {fact["id"] for fact in second["facts"]})
        self.assertEqual(first["document"]["signature"], second["document"]["signature"])

    def test_version_is_records_v4(self):
        self.assertEqual(EXTRACTOR_VERSION, "records-v5")


if __name__ == "__main__":
    unittest.main()
