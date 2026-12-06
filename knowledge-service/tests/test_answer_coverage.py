"""多子问题回答完整性与受控重答的单元测试。

不调用真实模型、数据库或检索服务；只验证回答层的覆盖检查、重答和引用校验。
"""
import unittest

from models import (
    INCOMPLETE,
    RETRY_NOTE,
    answer_covers_question,
    question_subquestions,
    verified_response,
)


QUESTION = "批次 B20260706009 对应什么物料和库位？冻结原因是什么？"
ALLOWED = {"S1", "S2"}


class FakeModels:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self.index = 0
        self.settings = None

    def answer(self, question, evidence, user="tester"):
        self.calls.append({"question": question, "evidence": evidence})
        result = self.results[min(self.index, len(self.results) - 1)]
        self.index += 1
        return result


def evidence():
    return [
        {"id": "S1", "title": "[图谱关系] B20260706009 冻结原因 质检不合格",
         "text": "B20260706009 --冻结原因--> 质检不合格"},
        {"id": "S2", "title": "[文档片段] 个人05",
         "text": "物料 WATER-JOINT，库位 A-02-08，冻结原因：质检不合格"},
    ]


def result(answer, ids):
    return {"answer": answer, "status": "answered", "citation_ids": ids}


class AnswerCoverageTest(unittest.TestCase):
    def test_multi_subquestion_sentence_split(self):
        clauses = question_subquestions(QUESTION)
        self.assertEqual(len(clauses), 2)
        self.assertIn("物料", clauses[0])
        self.assertIn("冻结原因", clauses[1])

    def test_contextualized_prefix_is_not_a_subquestion(self):
        question = "围绕图谱对象（物料）：B20260706009\n对应什么物料？"
        self.assertEqual(len(question_subquestions(question)), 1)

    def test_complete_answer_passes_without_retry(self):
        models = FakeModels([result("物料 WATER-JOINT，库位 A-02-08，冻结原因质检不合格。[S1][S2]", ["S1", "S2"])])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED,
            question=QUESTION, evidence=evidence(), retry=models.answer)
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S1", "S2"])
        self.assertEqual(len(models.calls), 0)

    def test_incomplete_answer_triggers_one_retry_and_reuses_evidence(self):
        ev = evidence()
        models = FakeModels([
            result("物料 WATER-JOINT，库位 A-02-08。[S2]", ["S2"]),
            result("物料 WATER-JOINT，库位 A-02-08，冻结原因质检不合格。[S1][S2]", ["S1", "S2"]),
        ])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED, question=QUESTION, evidence=ev, retry=models.answer)
        self.assertEqual(status, "answered")
        self.assertEqual(len(models.calls), 1)
        self.assertIn(RETRY_NOTE, models.calls[0]["question"])
        self.assertIs(models.calls[0]["evidence"], ev)

    def test_retry_still_incomplete_returns_explicit_insufficient(self):
        models = FakeModels([
            result("物料 WATER-JOINT，库位 A-02-08。[S2]", ["S2"]),
            result("仍然是物料和库位。[S2]", ["S2"]),
        ])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED, question=QUESTION, evidence=evidence(), retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(answer, INCOMPLETE)
        self.assertEqual(refs, [])
        self.assertEqual(len(models.calls), 1)

    def test_single_question_does_not_trigger_retry(self):
        models = FakeModels([result("物料是防水接头。[S2]", ["S2"])])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED, question="这批货对应什么物料？", evidence=evidence(), retry=models.answer)
        self.assertEqual(status, "answered")
        self.assertEqual(len(models.calls), 0)

    def test_missing_evidence_is_not_guessed(self):
        models = FakeModels([{"answer": "", "status": "insufficient_evidence", "citation_ids": []}])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED, question=QUESTION, evidence=evidence(), retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(len(models.calls), 0)

    def test_invalid_citation_still_rejected(self):
        models = FakeModels([result("物料 WATER-JOINT。[S9]", ["S9"])])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED, question=QUESTION, evidence=evidence(), retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(refs, [])
        self.assertEqual(len(models.calls), 0)

    def test_value_from_related_evidence_counts_as_covered(self):
        ev = [
            {"id": "S1", "text": "冻结原因 | 质检不合格"},
            {"id": "S2", "text": "物料 WATER-JOINT，库位 A-02-08"},
        ]
        covered, missing = answer_covers_question(
            QUESTION, "物料 WATER-JOINT，库位 A-02-08，质检不合格。[S1][S2]", ev, ["S1", "S2"])
        self.assertTrue(covered, missing)

    def test_legacy_two_argument_verified_response_unchanged(self):
        first = result("物料 WATER-JOINT。[S2]", ["S2"])
        answer, status, refs = verified_response(first, ALLOWED)
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S2"])


class ParallelFieldCoverageTest(unittest.TestCase):
    """同一子句内并列字段必须逐项检查，不能用 any() 放过部分回答。"""

    QUESTION = "批次对应什么物料和库位？冻结原因是什么？"

    def setUp(self):
        self.evidence = [
            {"id": "S1", "text": "冻结原因 --> 质检不合格"},
            {"id": "S2", "text": "物料 WATER-JOINT，库位 A-02-08，冻结原因：质检不合格"},
        ]
        self.refs = ["S1", "S2"]

    def covers(self, answer):
        return answer_covers_question(self.QUESTION, answer, self.evidence, self.refs)

    def test_material_and_location_both_answered_is_complete(self):
        covered, missing = self.covers(
            "物料 WATER-JOINT，库位 A-02-08，冻结原因质检不合格。[S1][S2]")
        self.assertTrue(covered, missing)

    def test_only_material_answered_is_incomplete(self):
        covered, missing = self.covers(
            "物料 WATER-JOINT，冻结原因质检不合格。[S1][S2]")
        self.assertFalse(covered)
        self.assertTrue(any("库位" in item for item in missing))

    def test_only_location_answered_is_incomplete(self):
        covered, missing = self.covers(
            "库位 A-02-08，冻结原因质检不合格。[S1][S2]")
        self.assertFalse(covered)
        self.assertTrue(any("物料" in item for item in missing))

    def test_three_fields_only_two_answered_is_incomplete(self):
        question = "批次对应什么物料和库位？冻结原因和处理措施是什么？"
        evidence = [
            {"id": "S1", "text": "物料 WATER-JOINT，库位 A-02-08"},
            {"id": "S2", "text": "冻结原因 质检不合格，处理措施 已隔离"},
            {"id": "S3", "text": "批次 B20260706009"},
        ]
        answer = "物料 WATER-JOINT，库位 A-02-08，冻结原因质检不合格。[S1][S2]"
        covered, missing = answer_covers_question(question, answer, evidence, ["S1", "S2"])
        self.assertFalse(covered)
        self.assertTrue(any("处理措施" in item for item in missing))

    def test_reason_and_action_only_one_answered_is_incomplete(self):
        question = "冻结原因和处理措施是什么？"
        evidence = [{"id": "S1", "text": "冻结原因 质检不合格，处理措施 已隔离"}]
        covered, missing = answer_covers_question(
            question, "冻结原因是质检不合格。[S1]", evidence, ["S1"])
        self.assertFalse(covered)
        self.assertTrue(any("处理措施" in item for item in missing))

    def test_evidence_synonym_counts_as_covered(self):
        evidence = [{"id": "S1", "text": "物料 WATER-JOINT（防水接头），库位 A-02-08"}]
        covered, missing = answer_covers_question(
            "批次对应什么物料和库位？", "物料是防水接头，库位 A-02-08。[S1]",
            evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_unrelated_keyword_does_not_count_as_covered(self):
        covered, missing = self.covers(
            "物料 WATER-JOINT，备注已填写，冻结原因质检不合格。[S1][S2]")
        self.assertFalse(covered)
        self.assertTrue(any("库位" in item for item in missing))

    def test_insufficient_answer_does_not_fabricate_fields(self):
        models = FakeModels([{"answer": "", "status": "insufficient_evidence", "citation_ids": []}])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED,
            question=self.QUESTION, evidence=self.evidence, retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(refs, [])
        self.assertEqual(len(models.calls), 0)

    def test_retry_is_limited_and_citation_check_still_applies(self):
        models = FakeModels([
            result("物料 WATER-JOINT。[S1]", ["S1"]),
            result("物料 WATER-JOINT，库位 A-02-08，冻结原因质检不合格。[S3]", ["S3"]),
        ])
        first = models.answer("x", [], "tester")
        models.calls.clear()
        answer, status, refs = verified_response(
            first, ALLOWED,
            question=self.QUESTION, evidence=self.evidence, retry=models.answer)
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(answer, INCOMPLETE)
        self.assertEqual(len(models.calls), 1)
        self.assertIn("遗漏的问题点", models.calls[0]["question"])


if __name__ == "__main__":
    unittest.main()
