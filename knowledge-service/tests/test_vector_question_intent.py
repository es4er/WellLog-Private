"""普通生产领料查询不能被库存/批次证据污染。"""
import unittest

from documents import extract_chunks
from pathlib import Path
from types import SimpleNamespace
from rag import KnowledgeEngine
from test_graph_b3 import sqlite_vector_row

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
TXT = "03A_TXT_生产领料记录_UTF16_LE.txt"
QUESTION = ("请查询生产领料记录中与工单相关的领料信息，列出工单编号、领料单编号、"
            "物料编码、物料名称、领料库位和领料数量")
ANSWER = ("生产领料记录中有三条工单：\n"
          "- WO20261205001：ISSUE20261205001，MAT-MOTOR-011，三相异步电动机，D-03-02，12 件。\n"
          "- WO20261205002：ISSUE20261205002，MAT-BOLT-012，高强度六角螺栓，D-03-05，75 件。\n"
          "- WO20261205003：ISSUE20261205003，MAT-SEAL-013，耐油密封圈，D-04-01，30 件。")
INVENTORY = ("批次 B20261205001 物料 MAT-FL-001 库位 A-04-01 "
             "在手数量 100 件 可用数量 80 件 冻结数量 20 件 冻结原因 质检不合格")


class Models:
    class _S:
        mode = "local"
        embedding_model = "test-embedding"

    settings = _S()

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]

    def answer(self, question, evidence, user="tester"):
        self.calls.append((question, evidence))
        return {"answer": ANSWER + "[S1]", "status": "answered", "citation_ids": ["S1"]}


class Store:
    def all_still_active(self, identity, versions):
        return True


class ScriptedModels(Models):
    def __init__(self, answers):
        super().__init__()
        self.answers = list(answers)

    def answer(self, question, evidence, user="tester"):
        self.calls.append((question, evidence))
        return {"answer": self.answers[min(len(self.calls) - 1, len(self.answers) - 1)] + "[S1]",
                "status": "answered", "citation_ids": ["S1"]}


class ProductionIntentTest(unittest.TestCase):
    def test_production_question_filters_inventory_evidence(self):
        raw = (MATERIALS / TXT).read_bytes()
        txt_text = "\n".join(text for _, text in extract_chunks(TXT, raw))
        txt_row = sqlite_vector_row(document_id="d" * 32, file_name=TXT,
                                    content=txt_text)
        inventory_row = sqlite_vector_row(document_id="e" * 32,
                                          file_name="inventory.docx",
                                          content=INVENTORY)
        models = Models()
        engine = KnowledgeEngine(Store(), models)
        engine.search = lambda *args, **kwargs: [txt_row, inventory_row]

        result = engine.chat(SimpleNamespace(user="alice"), "personal", QUESTION, [], None, "vector")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.calls), 1)
        evidence_text = "\n".join(item["text"] for item in models.calls[0][1])
        self.assertIn("WO20261205003", evidence_text)
        self.assertIn("逐条列出", models.calls[0][0])
        for order in ("WO20261205001", "WO20261205002", "WO20261205003"):
            self.assertIn(order, models.calls[0][0])
        self.assertNotIn("B20261205001", evidence_text)
        self.assertNotIn("在手数量", evidence_text)
        self.assertNotIn("冻结原因", evidence_text)
        self.assertNotIn("批次", evidence_text)

    def test_partial_first_answer_is_retried_for_all_work_orders(self):
        raw = (MATERIALS / TXT).read_bytes()
        txt_text = "\n".join(text for _, text in extract_chunks(TXT, raw))
        txt_row = sqlite_vector_row(document_id="d" * 32, file_name=TXT,
                                    content=txt_text)
        only_third = ("WO20261205003：ISSUE20261205003，MAT-SEAL-013，"
                      "耐油密封圈，D-04-01，30 件。")
        models = ScriptedModels([only_third, ANSWER])
        engine = KnowledgeEngine(Store(), models)
        engine.search = lambda *args, **kwargs: [txt_row]
        result = engine.chat(SimpleNamespace(user="alice"), "personal",
                             QUESTION, [], None, "vector")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.calls), 2)
        for order in ("WO20261205001", "WO20261205002", "WO20261205003"):
            self.assertIn(order, result["answer"])

    def test_batch_question_keeps_batch_evidence(self):
        raw = (MATERIALS / TXT).read_bytes()
        txt_text = "\n".join(text for _, text in extract_chunks(TXT, raw))
        txt_row = sqlite_vector_row(document_id="d" * 32, file_name=TXT,
                                    content=txt_text)
        models = Models()
        engine = KnowledgeEngine(Store(), models)
        engine.search = lambda *args, **kwargs: [txt_row]
        question = "批次 B20261205001 的冻结数量是多少？"
        result = engine.chat(SimpleNamespace(user="alice"), "personal", question, [], None, "vector")
        # 没有批次证据时不能把生产文本当批次证据。
        self.assertEqual(result["status"], "insufficient_evidence")


if __name__ == "__main__":
    unittest.main()
