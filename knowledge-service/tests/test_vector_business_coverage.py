"""VectorRAG 业务问题字段覆盖修复的定点测试。"""
import unittest
from pathlib import Path

from documents import extract_chunks
from models import answer_coverage, verified_response

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")

CASE1_Q = "生产工单 WO20261205002 为什么没有足额领料？实际领用了多少，还缺多少？"
CASE1_A = ("生产工单 WO20261205002 使用物料 MAT-BOLT-012（高强度六角螺栓），"
           "需求数量 80 件，实际领料 75 件，尚缺 5 件，原因是库存可用数量不足。")
CASE2_Q = "批次 B20261205001 为什么被冻结？冻结了多少数量，对应什么物料？"
CASE2_A = ("批次 B20261205001 对应物料 MAT-FL-001（不锈钢法兰连接盘），"
           "因质检不合格被冻结，冻结数量 20 件，冻结记录 FZ202612050001。")


def _text(name):
    raw = (MATERIALS / name).read_bytes()
    return "\n".join(text for _, text in extract_chunks(name, raw))


class FakeModels:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def answer(self, question, evidence, user="tester"):
        self.calls.append((question, evidence))
        return self.result


class BusinessCoverageTest(unittest.TestCase):
    def test_case1_correct_answer_is_not_rejected(self):
        evidence = [{"id": "S1", "text": _text("03A_TXT_生产领料记录_UTF16_LE.txt")}]
        result = {"answer": CASE1_A + "[S1]", "status": "answered", "citation_ids": ["S1"]}
        models = FakeModels(result)
        answer, status, refs = verified_response(
            result, {"S1"}, question=CASE1_Q, evidence=evidence, retry=models.answer)
        self.assertEqual(status, "answered", answer)
        self.assertEqual(refs, ["S1"])
        self.assertEqual(models.calls, [])

    def test_case2_correct_answer_is_not_rejected(self):
        evidence = [{"id": "S1",
                     "text": _text("01_DOCX_库存批次与冻结记录_modified.docx")}]
        result = {"answer": CASE2_A + "[S1]", "status": "answered", "citation_ids": ["S1"]}
        models = FakeModels(result)
        answer, status, refs = verified_response(
            result, {"S1"}, question=CASE2_Q, evidence=evidence, retry=models.answer)
        self.assertEqual(status, "answered", answer)
        self.assertEqual(refs, ["S1"])
        self.assertEqual(models.calls, [])

    def test_case1_incomplete_evidence_is_rejected(self):
        # 只给记录1（实际发料12件），缺少记录2的75件/尚缺5件。
        partial = ("记录编号：PICK20261205001\n生产工单编号：WO20261205001\n"
                   "领料单编号：ISSUE20261205001\n物料编码：MAT-MOTOR-011\n"
                   "需求数量：12 件\n实际发料数量：12 件\n发料库位：D-03-02")
        evidence = [{"id": "S1", "text": partial}]
        result = {"answer": CASE1_A + "[S1]", "status": "answered", "citation_ids": ["S1"]}
        models = FakeModels(result)
        _answer, status, refs = verified_response(
            result, {"S1"}, question=CASE1_Q, evidence=evidence, retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(refs, [])
        self.assertEqual(len(models.calls), 1)

    def test_case2_incomplete_evidence_is_rejected(self):
        partial = "批次=B20261205002\n物料=MAT-EL-002\n冻结数量=0 件"
        evidence = [{"id": "S1", "text": partial}]
        result = {"answer": CASE2_A + "[S1]", "status": "answered", "citation_ids": ["S1"]}
        models = FakeModels(result)
        _answer, status, refs = verified_response(
            result, {"S1"}, question=CASE2_Q, evidence=evidence, retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(refs, [])
        self.assertEqual(len(models.calls), 1)

    def test_question_requirements_ignore_sentence_fragments(self):
        from models import _question_requirements
        fields = [field for _clause, items in _question_requirements(CASE1_Q)
                  for field in items]
        self.assertNotIn("生产工单", fields)
        self.assertNotIn("没有足额领料", fields)
        self.assertIn("实际发料数量", fields)
        self.assertIn("缺料数量", fields)
        fields2 = [field for _clause, items in _question_requirements(CASE2_Q)
                   for field in items]
        self.assertNotIn("被冻结", fields2)
        self.assertIn("冻结数量", fields2)
        self.assertIn("物料", fields2)

    def test_comma_citation_list_is_accepted_and_expanded(self):
        evidence = [{"id": "S1", "text": _text("03A_TXT_生产领料记录_UTF16_LE.txt")}]
        result = {"answer": CASE1_A + "[S1]", "status": "answered",
                  "citation_ids": ["S1"]}
        # 用逗号列表替代单个标记，模拟真实模型输出
        result["answer"] = CASE1_A.replace("[S1]", "") + "[S1, S2]"
        result["citation_ids"] = ["S1", "S2"]
        evidence.append({"id": "S2", "text": _text("03A_TXT_生产领料记录_UTF16_LE.txt")})
        models = FakeModels(result)
        answer, status, refs = verified_response(
            result, {"S1", "S2"}, question=CASE1_Q, evidence=evidence, retry=models.answer)
        self.assertEqual(status, "answered", answer)
        self.assertEqual(refs, ["S1", "S2"])
        self.assertIn("[S1] [S2]", answer)
        self.assertNotIn("[S1,", answer)

    def test_answer_and_cited_evidence_stay_consistent(self):
        evidence = [{"id": "S1", "text": _text("03A_TXT_生产领料记录_UTF16_LE.txt")}]
        covered, missing, unknown = answer_coverage(
            CASE1_Q, CASE1_A, evidence, ["S1"])
        self.assertTrue(covered, missing)
        self.assertEqual(missing, [])
        self.assertEqual(unknown, [])


if __name__ == "__main__":
    unittest.main()
