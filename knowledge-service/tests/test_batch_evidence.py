"""批次级跨资料证据关联与诊断开关的离线回归测试。

不连接真实数据库 / Neo4j / Ollama；使用内存替身验证：
直接归属、图谱补充、批次隔离、逐批次逐字段、诊断开关默认关闭且不改变结果。
"""
import json
import os
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from models import (
    Models,
    Settings,
    _batch_field_report,
    answer_covers_question,
    extract_batch_ids,
    verified_response,
)
from rag import KnowledgeEngine, _batch_graph_evidence, evidence_debug


def ev(eid, text, batch_ids=None, **extra):
    item = {"id": eid, "text": text}
    if batch_ids is not None:
        item["batch_ids"] = batch_ids
    item.update(extra)
    return item


def covers(question, answer, evidence, references=None):
    refs = references if references is not None else [e["id"] for e in evidence]
    return answer_covers_question(question, answer, evidence, refs)


class BatchExtractionTest(unittest.TestCase):
    def test_single_and_multi_batch(self):
        self.assertEqual(extract_batch_ids("批次 B20260706009 的信息"), ["B20260706009"])
        self.assertEqual(
            extract_batch_ids("B20260706009 和 B20260717006 对比"),
            ["B20260706009", "B20260717006"],
        )
        self.assertEqual(extract_batch_ids("普通问题没有批次"), [])

    def test_duplicate_kept_once_in_order(self):
        self.assertEqual(
            extract_batch_ids("B20260717006 与 B20260706009 与 B20260717006"),
            ["B20260717006", "B20260706009"],
        )


class BatchIsolationTest(unittest.TestCase):
    QUESTION = "批次 B20260706009 和 B20260717006 的物料和库位是什么？"

    def test_two_batches_with_separate_evidence_covered(self):
        evidence = [
            ev("S1", "批次 B20260706009 物料 MAT-0001 库位 A-01-02", batch_ids=["B20260706009"]),
            ev("S2", "批次 B20260717006 物料 MAT-0002 库位 A-02-03", batch_ids=["B20260717006"]),
        ]
        answer = "B20260706009 物料 MAT-0001 库位 A-01-02，B20260717006 物料 MAT-0002 库位 A-02-03。[S1][S2]"
        covered, missing = covers(self.QUESTION, answer, evidence)
        self.assertTrue(covered, missing)

    def test_same_text_supports_both_batches(self):
        evidence = [
            ev("S1", "批次 B20260706009 和 B20260717006 物料 MAT-0001 库位 A-01-02",
               batch_ids=["B20260706009", "B20260717006"]),
        ]
        answer = "两个批次均物料 MAT-0001 库位 A-01-02。[S1]"
        covered, missing = covers(self.QUESTION, answer, evidence)
        self.assertTrue(covered, missing)

    def test_batch_a_evidence_cannot_support_batch_b(self):
        evidence = [
            ev("S1", "批次 B20260706009 物料 MAT-0001 库位 A-01-02", batch_ids=["B20260706009"]),
        ]
        answer = "B20260706009 物料 MAT-0001 库位 A-01-02。[S1]"
        covered, missing = covers(self.QUESTION, answer, evidence)
        self.assertFalse(covered)
        self.assertTrue(any("B20260717006" in item for item in missing), missing)

    def test_common_material_without_attribution_not_bound(self):
        # 只有相同物料/库位，但未标注任何批次归属 → 不能自动绑定。
        evidence = [
            ev("S1", "物料 MAT-0001 库位 A-01-02", batch_ids=[]),
        ]
        answer = "物料 MAT-0001 库位 A-01-02。[S1]"
        covered, missing = covers(self.QUESTION, answer, evidence)
        self.assertFalse(covered)
        self.assertTrue(any("批次覆盖不足" in item for item in missing), missing)

    def test_per_batch_field_gap_marked(self):
        evidence = [
            ev("S1", "批次 B20260706009 物料 MAT-0001 库位 A-01-02", batch_ids=["B20260706009"]),
            ev("S2", "批次 B20260717006 物料 MAT-0002", batch_ids=["B20260717006"]),  # 缺库位
        ]
        answer = "B20260706009 物料 MAT-0001 库位 A-01-02，B20260717006 物料 MAT-0002。[S1][S2]"
        covered, missing = covers(self.QUESTION, answer, evidence)
        self.assertFalse(covered)
        joined = " ".join(missing)
        self.assertIn("B20260717006", joined)
        self.assertIn("库位", joined)

    def test_no_annotation_keeps_legacy_field_behavior(self):
        # 无 batch_ids 注解（旧调用方/图谱证据）→ 保持原有字段覆盖，不额外判批次。
        evidence = [
            {"id": "S1", "text": "物料 MAT-0001 库位 A-01-02"},
        ]
        question = "批次 B20260706009 的物料和库位是什么？"
        covered, missing = covers(question, "物料 MAT-0001 库位 A-01-02。[S1]", evidence)
        self.assertTrue(covered, missing)

    def test_report_shape(self):
        evidence = [ev("S1", "批次 B20260706009 物料 MAT-0001", batch_ids=["B20260706009"])]
        report = _batch_field_report(self.QUESTION, evidence)
        self.assertIsNotNone(report)
        self.assertIn("B20260706009", report)
        self.assertEqual(report["B20260706009"]["evidenceIds"], ["S1"])
        self.assertTrue(report["B20260706009"]["fields"]["物料"])


def _relation(subject, predicate, obj, sources, fact_id="f1"):
    return {
        "factId": fact_id, "factIds": [fact_id],
        "subjectId": "e:" + subject, "subjectName": subject,
        "predicate": predicate, "objectId": "e:" + obj, "objectName": obj,
        "fromNode": "e:" + subject, "toNode": "e:" + obj,
        "sourceIds": [s["id"] for s in sources], "sources": sources,
    }


def _source(sid="c1", document_id="d1", version=1, excerpt="原文"):
    return {"id": sid, "documentId": document_id, "fileName": "rel.docx",
            "version": version, "location": "表格1 第2行", "excerpt": excerpt}


class FakeGraph:
    def __init__(self, result=None, repository=True, fail=False):
        self.repository = object() if repository else None
        self.result = result or {"relations": [], "paths": [], "ambiguous": []}
        self.fail = fail
        self.query_calls = []

    def query(self, identity, library, role_code, question, hops=1):
        self.query_calls.append(question)
        if self.fail:
            raise RuntimeError("graph down")
        return self.result


class BatchGraphEvidenceTest(unittest.TestCase):
    def test_only_subject_matching_relation_included(self):
        graph = FakeGraph({"relations": [
            _relation("B20260706009", "属于物料", "WATER-JOINT", [_source()], "f1"),
            _relation("B20260717006", "属于物料", "OTHER", [_source("c2", "d2")], "f2"),
        ], "paths": [], "ambiguous": []})
        extra, sources, meta = _batch_graph_evidence(
            graph, SimpleNamespace(user="alice"), "all", None, "q",
            ["B20260706009"], start_index=2)
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0]["id"], "S3")
        self.assertEqual(extra[0]["batch_ids"], ["B20260706009"])
        self.assertIn("WATER-JOINT", extra[0]["text"])
        self.assertIn("S3", sources)
        self.assertEqual(meta["matchedBatches"], ["B20260706009"])

    def test_relation_without_sources_excluded(self):
        graph = FakeGraph({"relations": [
            _relation("B20260706009", "属于物料", "WATER-JOINT", []),
        ], "paths": [], "ambiguous": []})
        extra, sources, _meta = _batch_graph_evidence(
            graph, SimpleNamespace(user="alice"), "all", None, "q", ["B20260706009"])
        self.assertEqual(extra, [])
        self.assertEqual(sources, {})

    def test_no_repository_skips(self):
        graph = FakeGraph(repository=False)
        extra, sources, meta = _batch_graph_evidence(
            graph, SimpleNamespace(user="alice"), "all", None, "q", ["B20260706009"])
        self.assertEqual((extra, sources), ([], {}))
        self.assertFalse(meta["used"])
        self.assertEqual(graph.query_calls, [])

    def test_graph_failure_skips(self):
        graph = FakeGraph(fail=True)
        extra, sources, meta = _batch_graph_evidence(
            graph, SimpleNamespace(user="alice"), "all", None, "q", ["B20260706009"])
        self.assertEqual((extra, sources), ([], {}))
        self.assertFalse(meta["used"])


class _FakeStore:
    def __init__(self, rows):
        self.rows = rows

    def has_candidates(self, identity, library, model, role_code=None):
        return bool(self.rows)

    def candidates(self, identity, library, model, query_vector, role_code=None):
        yield from self.rows

    def all_still_active(self, identity, versions):
        return True


class _FakeModels:
    def __init__(self):
        self.settings = SimpleNamespace(mode="local", embedding_model="test-embedding")
        self.answer_calls = []

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence})
        ids = [item["id"] for item in evidence]
        body = " ".join(str(item.get("text", "")) for item in evidence)
        return {"answer": body + " " + " ".join(f"[{i}]" for i in ids),
                "status": "answered", "citation_ids": ids}


def _row(content, document_id="d1", version=1, location="第 1 行", file_name="doc.md"):
    return {"document_id": document_id, "version": version, "location": location,
            "content": content, "file_name": file_name, "distance": 0.0}


class EngineChatBatchTest(unittest.TestCase):
    def make(self, rows, graph=None):
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        return engine, models

    def test_direct_batch_annotation(self):
        engine, models = self.make([_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02")])
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "批次 B20260706009 的物料和库位是什么？", [])
        self.assertEqual(result["status"], "answered")
        evidence = models.answer_calls[0]["evidence"]
        self.assertEqual(evidence[0]["batch_ids"], ["B20260706009"])

    def test_graph_relation_not_added_to_vector_evidence(self):
        engine, models = self.make([_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02")])
        graph = FakeGraph({"relations": [
            _relation("B20260706009", "属于物料", "MAT-0001", [_source(excerpt="批次 B20260706009 物料 MAT-0001 库位 A-01-02")]),
        ], "paths": [], "ambiguous": []})
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "批次 B20260706009 的物料和库位是什么？", [], graph=graph)
        self.assertEqual(result["status"], "answered")
        evidence = models.answer_calls[0]["evidence"]
        self.assertFalse([item for item in evidence if item.get("sourceType") == "graph"])
        self.assertEqual(graph.query_calls, [])
        self.assertEqual({c["sourceType"] for c in result["citations"]}, {"vector"})

    def test_plain_question_does_not_query_graph(self):
        engine, models = self.make([_row("库存 20 件")])
        graph = FakeGraph({"relations": [], "paths": [], "ambiguous": []})
        engine.chat(SimpleNamespace(user="alice"), "all", "库存有多少？", [], graph=graph)
        self.assertEqual(graph.query_calls, [])

    def test_batch_without_graph_still_works(self):
        engine, models = self.make([_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02")])
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "批次 B20260706009 的物料和库位是什么？", [], graph=None)
        self.assertEqual(result["status"], "answered")


class _HybridEngine:
    def __init__(self, rows, models):
        self._rows = rows
        self.models = models

    def search(self, identity, library, query, role_code=None):
        return [(0.9, row) for row in self._rows]


class HybridCompatTest(unittest.TestCase):
    """HybridRAG 组合行为回归（test_graph_b3 因缺少 httpx2 无法导入时的补充）。"""

    def test_answer_from_hybrid_returns_hybrid_contract(self):
        from rag import answer_from_hybrid

        models = _FakeModels()
        engine = _HybridEngine([_row("库存 20 件")], models)
        graph = FakeGraph({"relations": [
            _relation("B20260706009", "属于物料", "MAT-0001", [_source()]),
        ], "paths": [], "ambiguous": []})
        result = answer_from_hybrid(
            _FakeStore([]), engine, graph, SimpleNamespace(user="alice"),
            "all", None, "物料是什么", "物料是什么")
        self.assertEqual(result["retrievalMode"], "hybrid")
        self.assertEqual(result["status"], "answered")
        self.assertEqual({c["sourceType"] for c in result["citations"]}, {"vector", "graph"})


class DiagnosticToggleTest(unittest.TestCase):
    def test_debug_off_by_default(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VECTOR_RAG_DEBUG_EVIDENCE", None)
            with self.assertNoLogs("rag", level="WARNING"):
                evidence_debug("test", a=1)

    def test_debug_on_logs_summary(self):
        with patch.dict(os.environ, {"VECTOR_RAG_DEBUG_EVIDENCE": "1"}):
            with self.assertLogs("rag", level="WARNING") as captured:
                evidence_debug("test", a=1, b="x")
            self.assertIn("[evidence-debug]", captured.output[0])
            self.assertIn("a=1", captured.output[0])

    def test_debug_on_does_not_change_result(self):
        rows = [_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02")]
        question = "批次 B20260706009 的物料和库位是什么？"

        engine_off, models_off = EngineChatBatchTest().make(rows)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("VECTOR_RAG_DEBUG_EVIDENCE", None)
            off = engine_off.chat(SimpleNamespace(user="alice"), "all", question, [])

        engine_on, models_on = EngineChatBatchTest().make(rows)
        with patch.dict(os.environ, {"VECTOR_RAG_DEBUG_EVIDENCE": "1"}):
            on = engine_on.chat(SimpleNamespace(user="alice"), "all", question, [])

        self.assertEqual(off["status"], on["status"])
        self.assertEqual(off["answer"], on["answer"])
        self.assertEqual(off["citations"], on["citations"])


class ModelsAnswerContractTest(unittest.TestCase):
    def _settings(self, dify=False):
        return Settings("k" * 40, __import__("pathlib").Path("unused"),
                        "http://127.0.0.1:1", "emb", "chat",
                        "http://127.0.0.1:2/v1" if dify else "",
                        "dify-key" if dify else "", 5, 1024)

    def test_local_answer_returns_dict_and_appends_citation(self):
        client = Models(self._settings())
        client.post = lambda url, body: {"message": {"content": json.dumps(
            {"answer": "温度为 18 至 22 摄氏度。", "citation_ids": ["S1"]})}}
        result = client.answer("温度要求？", [{"id": "S1", "text": "18 至 22 摄氏度"}], "alice")
        self.assertIsInstance(result, dict)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citation_ids"], ["S1"])
        self.assertIn(" [S1]", result["answer"])

    def test_local_answer_empty_is_insufficient(self):
        client = Models(self._settings())
        client.post = lambda url, body: {"message": {"content": json.dumps(
            {"answer": "", "citation_ids": []})}}
        result = client.answer("未知问题？", [{"id": "S1", "text": "无关"}], "alice")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citation_ids"], [])

    def test_dify_answer_returns_dict(self):
        client = Models(self._settings(dify=True))
        captured = {}

        def post(url, body, token=""):
            captured["url"] = url
            captured["user"] = body["user"]
            return {"data": {"outputs": {"status": "answered", "answer": "需盘点 [S1]",
                                         "citation_ids_json": '["S1"]'}}}
        client.post = post
        result = client.answer("盘点流程", [{"id": "S1", "text": "台账"}], "alice")
        self.assertTrue(captured["url"].endswith("/v1/workflows/run"))
        self.assertNotEqual(captured["user"], "alice")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citation_ids"], ["S1"])

    def test_verified_response_rejects_foreign_citation(self):
        result = {"answer": "答案 [S2]", "status": "answered", "citation_ids": ["S2"]}
        answer, status, refs = verified_response(result, {"S1"})
        self.assertEqual(status, "insufficient_evidence")
        self.assertEqual(refs, [])


PERSONAL05 = (
    "批次=B20260706009\n"
    "物料=防水接头 WATER-JOINT\n"
    "库存记录编号=274\n"
    "库位=A-02-08\n"
    "在手数量=99\n"
    "可用数量=97\n"
    "冻结数量=2\n"
    "冻结原因=质检不合格\n"
    "冻结记录=FZ20260712203958828502"
)
PERSONAL06 = (
    "批次=B20260717006\n"
    "物料=法兰连接盘 M-LOG-FLANGE\n"
    "库位=A-04-01\n"
    "在手数量=100\n"
    "可用数量=100\n"
    "冻结数量=0\n"
    "流水编号=TXN20260717214742598120\n"
    "流水类型=INBOUND\n"
    "变更前=0\n"
    "变化=100\n"
    "变更后=100\n"
    "来源单据=INBOUND_ORDER\n"
    "来源编号=8"
)
IMPERATIVE = ("请查询批次 B20260706009 的完整业务信息，包括对应物料、库位、库存数量、"
              "库存状态、冻结原因，以及与该批次有关的业务单据。")


class InventoryFieldSemanticsTest(unittest.TestCase):
    def test_metrics_extracted_separately(self):
        from models import _field_values
        self.assertEqual(_field_values(PERSONAL05, "在手数量"), ["99"])
        self.assertEqual(_field_values(PERSONAL05, "可用数量"), ["97"])
        self.assertEqual(_field_values(PERSONAL05, "冻结数量"), ["2"])
        self.assertEqual(_field_values(PERSONAL05, "库存数量"), [])
        self.assertEqual(_field_values(PERSONAL05, "库位"), ["A-02-08"])
        self.assertEqual(_field_values(PERSONAL06, "在手数量"), ["100"])
        self.assertEqual(_field_values(PERSONAL06, "来源编号"), ["8"])
        self.assertEqual(_field_values(PERSONAL06, "流水编号"), ["TXN20260717214742598120"])

    def test_frozen_not_total_and_available_not_on_hand(self):
        from models import _field_supported
        self.assertFalse(_field_supported("库存数量", PERSONAL05, "库存数量为2件。"))
        self.assertFalse(_field_supported("库存数量", PERSONAL05, "库存数量为97件。"))
        self.assertTrue(_field_supported("库存数量", PERSONAL05, "在手99件、可用97件、冻结2件。"))
        self.assertFalse(_field_supported("在手数量", PERSONAL05, "可用97件。"))
        self.assertTrue(_field_supported("在手数量", PERSONAL05, "在手99件。"))

    def test_numeric_mismatch_fails(self):
        from models import _field_supported
        self.assertFalse(_field_supported("可用数量", PERSONAL05, "可用98件。"))
        self.assertTrue(_field_supported("可用数量", PERSONAL05, "可用97件。"))
        self.assertFalse(_field_supported("变更后", PERSONAL06, "变更后99。"))
        self.assertTrue(_field_supported("变更后", PERSONAL06, "变更后100。"))

    def test_no_total_definition_requires_breakdown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertNotEqual(_field_status("库存数量", PERSONAL05, "库存数量97。"), "supported")
        self.assertEqual(_field_status("库存数量", PERSONAL05, "在手99，可用97，冻结2。"), "supported")
        self.assertEqual(_field_status("库存数量", "无库存字段", "库存数量无法确认。"), FIELD_UNKNOWN)


class ImperativeVerificationTest(unittest.TestCase):
    def test_imperative_batch_not_bypassed(self):
        evidence = [{"id": "S1", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        covered, missing = answer_covers_question(
            IMPERATIVE, "物料防水接头，冻结原因质检不合格，库存数量为2件。[S1]",
            evidence, ["S1"])
        self.assertFalse(covered)
        joined = " ".join(missing)
        self.assertIn("库位", joined)
        self.assertIn("库存数量", joined)

    def test_imperative_full_answer_passes(self):
        evidence = [{"id": "S1", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        answer = ("物料防水接头 WATER-JOINT，库位 A-02-08，在手99、可用97、冻结2，"
                  "冻结原因质检不合格，库存状态无法确认，业务单据无法确认。[S1]")
        covered, missing = answer_covers_question(IMPERATIVE, answer, evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_interrogative_still_works(self):
        evidence = [{"id": "S1", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        covered, missing = answer_covers_question(
            "批次 B20260706009 对应什么物料和库位？",
            "物料防水接头，库位 A-02-08。[S1]", evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_list_fields_recognized(self):
        from models import _question_fields
        fields = _question_fields(IMPERATIVE)
        for expected in ("物料", "库位", "库存数量", "库存状态", "冻结原因", "业务单据"):
            self.assertIn(expected, fields)

    def test_multi_batch_per_batch_fields(self):
        evidence = [
            {"id": "S1", "text": PERSONAL05, "batch_ids": ["B20260706009"]},
            {"id": "S2", "text": PERSONAL06, "batch_ids": ["B20260717006"]},
        ]
        question = "请分别查询批次 B20260706009 和 B20260717006 的物料、库位、在手数量和冻结数量。"
        answer = ("B20260706009：物料防水接头，库位 A-02-08，在手99、冻结2；"
                  "B20260717006：物料法兰连接盘，库位 A-04-01，在手100、冻结0。[S1][S2]")
        covered, missing = answer_covers_question(question, answer, evidence, ["S1", "S2"])
        self.assertTrue(covered, missing)

    def test_plain_question_not_over_constrained(self):
        covered, missing = answer_covers_question(
            "这批货怎么样？", "资料正常。", [{"id": "S1", "text": "资料正常"}], ["S1"])
        self.assertTrue(covered, missing)


class BatchEvidenceIsolationTest(unittest.TestCase):
    def test_b_only_evidence_not_in_a_report(self):
        evidence = [{"id": "S2", "text": PERSONAL06, "batch_ids": ["B20260717006"]}]
        report = _batch_field_report(
            "请查询批次 B20260706009 和 B20260717006 的物料和库位。", evidence)
        self.assertEqual(report["B20260706009"]["evidenceIds"], [])
        self.assertFalse(report["B20260706009"]["fields"].get("物料", True))
        self.assertEqual(report["B20260717006"]["evidenceIds"], ["S2"])

    def test_unattributed_evidence_not_bound(self):
        evidence = [{"id": "S1", "text": PERSONAL05, "batch_ids": []}]
        report = _batch_field_report("请查询批次 B20260706009 的物料。", evidence)
        self.assertEqual(report["B20260706009"]["evidenceIds"], [])

    def test_shared_evidence_supports_both(self):
        shared = {"id": "S1", "text": PERSONAL05,
                  "batch_ids": ["B20260706009", "B20260717006"]}
        report = _batch_field_report(
            "请分别查询批次 B20260706009 和 B20260717006 的物料。", [shared])
        self.assertEqual(report["B20260706009"]["evidenceIds"], ["S1"])
        self.assertEqual(report["B20260717006"]["evidenceIds"], ["S1"])

    def test_citation_carries_batch_ids(self):
        models = _FakeModels()
        engine = KnowledgeEngine(
            _FakeStore([_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02")]), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "批次 B20260706009 的物料和库位是什么？", [])
        self.assertEqual(result["citations"][0]["batchIds"], ["B20260706009"])


def make_docx(rows):
    import io
    import zipfile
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
        archive.writestr("word/document.xml", "\n".join(parts))
    return buffer.getvalue()


class DocxHeaderPreservationTest(unittest.TestCase):
    def test_header_mapping_preserves_inventory_labels(self):
        from documents import _detect_table_headers
        mapping, clear = _detect_table_headers(
            ["批次", "物料", "库位", "在手", "可用", "冻结", "冻结原因", "库存记录编号"])
        self.assertTrue(clear)
        self.assertEqual(mapping[0], "批次")
        self.assertEqual(mapping[3], "在手数量")
        self.assertEqual(mapping[4], "可用数量")
        self.assertEqual(mapping[5], "冻结数量")
        self.assertEqual(mapping[6], "冻结原因")
        self.assertEqual(mapping[7], "库存记录编号")

    def test_longest_alias_wins(self):
        from documents import _detect_table_headers
        mapping, clear = _detect_table_headers(["库存状态", "冻结原因", "库存数量"])
        self.assertTrue(clear)
        self.assertEqual(mapping[0], "状态")
        self.assertEqual(mapping[1], "冻结原因")
        self.assertEqual(mapping[2], "库存数量")

    def test_docx_chunk_keeps_inventory_labels(self):
        from documents import extract_chunks
        raw = make_docx([
            ["批次", "物料", "库位", "在手", "可用", "冻结", "冻结原因"],
            ["B20260706009", "WATER-JOINT", "A-02-08", "99", "97", "2", "质检不合格"],
        ])
        text = "\n".join(content for _, content in extract_chunks("t.docx", raw))
        self.assertIn("在手数量=99", text)
        self.assertIn("可用数量=97", text)
        self.assertIn("冻结数量=2", text)
        self.assertIn("冻结原因=质检不合格", text)
        self.assertIn("库位=A-02-08", text)


FULL_QUERY_A = ("请查询批次 B20260706009 的完整业务关联信息，包括对应物料、库位、"
                "在手数量、可用数量、冻结数量、冻结原因，以及与该批次有关的业务单据。")


class PartialAnswerBusinessDocumentTest(unittest.TestCase):
    """A/B/C 区分：核心字段须有证据，业务单据无证据时允许明确“无法确认”。"""

    def setUp(self):
        self.evidence = [{"id": "S2", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]

    def _partial_answer(self):
        return ("物料防水接头 WATER-JOINT，库位 A-02-08，在手99、可用97、冻结2，"
                "冻结原因质检不合格；业务单据当前检索到的资料未提供可核实的关联单据，"
                "暂时无法确认。[S2]")

    def test_six_fields_with_unconfirmed_document_passes(self):
        covered, missing = answer_covers_question(
            FULL_QUERY_A, self._partial_answer(), self.evidence, ["S2"])
        self.assertTrue(covered, missing)

    def test_unconfirmed_document_treated_as_handled(self):
        from models import _field_status, FIELD_UNKNOWN, FIELD_UNSUPPORTED
        self.assertEqual(_field_status("业务单据", PERSONAL05, self._partial_answer()),
                         FIELD_UNKNOWN)
        # 证据没有单据时，凭空给出单据编号必须失败
        self.assertEqual(_field_status(
            "业务单据", PERSONAL05, "业务单据 INBOUND_ORDER/8。[S2]"), FIELD_UNSUPPORTED)

    def test_verified_response_does_not_downgrade_partial_answer(self):
        from models import verified_response
        result = {"answer": self._partial_answer(), "status": "answered",
                  "citation_ids": ["S2"]}
        answer, status, refs = verified_response(
            result, {"S2"}, question=FULL_QUERY_A, evidence=self.evidence,
            retry=lambda q, e: result)
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S2"])

    def test_business_document_of_b_answered(self):
        evidence = [{"id": "S2", "text": PERSONAL06, "batch_ids": ["B20260717006"]}]
        question = "请查询批次 B20260717006 的物料、库位、业务单据和来源编号。"
        answer = "物料法兰连接盘，库位 A-04-01，业务单据 INBOUND_ORDER，来源编号 8。[S2]"
        covered, missing = answer_covers_question(question, answer, evidence, ["S2"])
        self.assertTrue(covered, missing)

    def test_business_document_of_b_not_used_for_a(self):
        evidence = [
            {"id": "S1", "text": PERSONAL05, "batch_ids": ["B20260706009"]},
            {"id": "S2", "text": PERSONAL06, "batch_ids": ["B20260717006"]},
        ]
        answer = ("B20260706009：物料防水接头，库位 A-02-08，在手99、可用97、冻结2，"
                  "冻结原因质检不合格，业务单据 INBOUND_ORDER/8；"
                  "B20260717006：物料法兰连接盘，库位 A-04-01，业务单据 INBOUND_ORDER/8。[S1][S2]")
        covered, missing = answer_covers_question(FULL_QUERY_A, answer, evidence, ["S1", "S2"])
        self.assertFalse(covered)
        self.assertTrue(
            any("B20260706009" in item and "业务单据" in item for item in missing), missing)

    def test_missing_core_field_not_verified(self):
        from models import _field_supported
        without_available = PERSONAL05.replace("可用数量=97\n", "")
        self.assertFalse(_field_supported("可用数量", without_available, "可用97。"))
        self.assertFalse(_field_supported("可用数量", without_available, "可用数量无法确认。"))
        self.assertTrue(_field_supported("在手数量", without_available, "在手99。"))

    def test_other_batch_value_does_not_satisfy(self):
        from models import _field_supported
        self.assertFalse(_field_supported("在手数量", PERSONAL05, "在手100。"))
        self.assertFalse(_field_supported(
            "业务单据", PERSONAL05, "业务单据 INBOUND_ORDER，来源编号 8。"))


class BusinessDocumentBranchTest(unittest.TestCase):
    """业务单据分支：无证据→允许明确无法确认；有证据→必须给出；不得跨批次。"""

    def test_no_document_explicit_unconfirmed_passes(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status("业务单据", PERSONAL05, "业务单据无法确认。"),
                         FIELD_UNKNOWN)

    def test_no_document_omitted_is_not_handled(self):
        from models import _field_supported
        self.assertFalse(_field_supported(
            "业务单据", PERSONAL05, "物料防水接头，库位 A-02-08。"))

    def test_no_document_fabricated_fails(self):
        from models import _field_supported
        self.assertFalse(_field_supported(
            "业务单据", PERSONAL05, "业务单据 INBOUND_ORDER/8。"))

    def test_evidence_document_but_answer_unconfirmed_fails(self):
        from models import _field_supported
        self.assertFalse(_field_supported("业务单据", PERSONAL06, "业务单据无法确认。"))

    def test_filler_document_text_not_treated_as_document(self):
        from models import _field_status, FIELD_UNKNOWN, FIELD_UNSUPPORTED
        filler = PERSONAL05 + "\n业务单据=无"
        self.assertEqual(_field_status("业务单据", filler, "业务单据无法确认。"), FIELD_UNKNOWN)
        self.assertEqual(_field_status("业务单据", filler, "业务单据 INBOUND_ORDER/8。"),
                         FIELD_UNSUPPORTED)

    def test_b_document_not_used_for_a_in_field_check(self):
        from models import _field_supported
        self.assertFalse(_field_supported(
            "业务单据", PERSONAL05, "业务单据 INBOUND_ORDER，来源编号 8。"))
        self.assertTrue(_field_supported(
            "业务单据", PERSONAL06, "业务单据 INBOUND_ORDER，来源编号 8。"))

    def test_core_fields_pass_with_document_unconfirmed(self):
        evidence = [{"id": "S2", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        answer = ("物料防水接头 WATER-JOINT，库位 A-02-08，在手99、可用97、冻结2，"
                  "冻结原因质检不合格；业务单据无法确认。[S2]")
        covered, missing = answer_covers_question(FULL_QUERY_A, answer, evidence, ["S2"])
        self.assertTrue(covered, missing)

    def test_failure_diagnostics_logged_when_enabled(self):
        import os
        from unittest.mock import patch
        from models import _field_supported
        with patch.dict(os.environ, {"VECTOR_RAG_DEBUG_EVIDENCE": "1"}):
            with self.assertLogs("models", level="WARNING") as captured:
                _field_supported("业务单据", PERSONAL05, "业务单据 INBOUND_ORDER/8。")
        joined = "\n".join(captured.output)
        self.assertIn("field-fail", joined)
        self.assertIn("field=业务单据", joined)
        self.assertIn("branch=unsupported:no_document_but_asserts", joined)


class MultiBatchContextIsolationTest(unittest.TestCase):
    """多批次：每次模型调用只能拿到该批次自己的证据（验证实际传入的证据）。"""

    def test_multi_batch_contexts_are_isolated(self):
        rows = [
            _row("批次 B20260706009 物料 MAT-0001 库位 A-01-02 在手数量 99",
                 document_id="dA", file_name="p05.md"),
            _row("批次 B20260717006 物料 MAT-0002 库位 A-02-03 在手数量 100",
                 document_id="dB", file_name="p06.md"),
        ]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "请分别查询批次 B20260706009 和 B20260717006 的物料、库位和在手数量。", [])
        self.assertEqual(len(models.answer_calls), 2)
        seen = []
        for call in models.answer_calls:
            batches = {bid for item in call["evidence"]
                       for bid in (item.get("batch_ids") or [])}
            self.assertEqual(len(batches), 1, batches)  # 每次只含一个批次
            texts = " ".join(str(item.get("text", "")) for item in call["evidence"])
            seen.append((batches.pop(), texts))
        by_batch = dict(seen)
        self.assertIn("B20260706009", by_batch)
        self.assertIn("B20260717006", by_batch)
        self.assertIn("MAT-0001", by_batch["B20260706009"])
        self.assertNotIn("MAT-0002", by_batch["B20260706009"])
        self.assertIn("MAT-0002", by_batch["B20260717006"])
        self.assertNotIn("MAT-0001", by_batch["B20260717006"])
        self.assertEqual(result["status"], "answered")
        self.assertIn("B20260706009", result["answer"])
        self.assertIn("B20260717006", result["answer"])
        citation_batches = {tuple(c.get("batchIds") or []) for c in result["citations"]}
        self.assertIn(("B20260706009",), citation_batches)
        self.assertIn(("B20260717006",), citation_batches)

    def test_single_batch_uses_single_context(self):
        rows = [_row("批次 B20260706009 物料 MAT-0001 库位 A-01-02", document_id="dA")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all",
                             "请查询批次 B20260706009 的物料和库位。", [])
        self.assertEqual(len(models.answer_calls), 1)
        self.assertEqual(result["status"], "answered")

    def test_plain_question_compatible(self):
        rows = [_row("保质期 六个月", document_id="d1")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all", "QS-42 的保质期？", [])
        self.assertEqual(len(models.answer_calls), 1)
        self.assertEqual(result["status"], "answered")


class _IdentityRecordingStore(_FakeStore):
    def __init__(self, rows):
        super().__init__(rows)
        self.seen_identities = []

    def candidates(self, identity, library, model, query_vector, role_code=None):
        self.seen_identities.append(identity)
        yield from self.rows


class BatchFieldAndCitationTest(unittest.TestCase):
    def setUp(self):
        self.evidence = [
            {"id": "S1", "text": PERSONAL06, "batch_ids": ["B20260717006"]},
            {"id": "S2", "text": PERSONAL05, "batch_ids": ["B20260706009"]},
        ]

    def test_a_batch_uses_only_a_evidence(self):
        from models import answer_coverage
        q = "请查询批次 B20260706009 的物料、库位和冻结原因。"
        answer = "物料防水接头，库位 A-02-08，冻结原因质检不合格。[S2]"
        covered, missing, _unknown = answer_coverage(q, answer, self.evidence, ["S2"])
        self.assertTrue(covered, missing)

    def test_b_batch_cannot_use_a_freeze_reason(self):
        from models import answer_coverage
        q = "请查询批次 B20260717006 的物料和冻结原因。"
        # 个人06 没有冻结原因；回答却借用个人05 的“质检不合格”
        answer = "物料法兰连接盘，冻结原因质检不合格。[S2]"
        covered, missing, _unknown = answer_coverage(q, answer, self.evidence, ["S2"])
        self.assertFalse(covered)

    def test_a_cannot_use_b_business_document(self):
        from models import answer_coverage
        q = "请查询批次 B20260706009 的物料和业务单据。"
        answer = "物料防水接头，业务单据 INBOUND_ORDER/8。[S1]"
        covered, missing, _unknown = answer_coverage(q, answer, self.evidence, ["S1"])
        self.assertFalse(covered)

    def test_explicit_unknown_freeze_reason_allows_partial(self):
        from models import answer_coverage
        evidence = [{"id": "S1", "text": PERSONAL06, "batch_ids": ["B20260717006"]}]
        q = "请查询批次 B20260717006 的物料、库位和冻结原因。"
        answer = ("物料法兰连接盘，库位 A-04-01；"
                  "冻结原因当前检索到的资料未提供可核实的冻结原因，暂时无法确认。[S1]")
        covered, missing, unknown = answer_coverage(q, answer, evidence, ["S1"])
        self.assertTrue(covered, missing)
        self.assertTrue(any(item.get("field") == "冻结原因" for item in unknown), unknown)

    def test_fabricated_freeze_reason_rejected(self):
        from models import answer_coverage
        evidence = [{"id": "S1", "text": PERSONAL06, "batch_ids": ["B20260717006"]}]
        q = "请查询批次 B20260717006 的物料和冻结原因。"
        answer = "物料法兰连接盘，冻结原因质检不合格。[S1]"
        covered, missing, _unknown = answer_coverage(q, answer, evidence, ["S1"])
        self.assertFalse(covered)

    def test_fabricated_business_document_rejected(self):
        from models import answer_coverage
        evidence = [{"id": "S2", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        q = "请查询批次 B20260706009 的物料和业务单据。"
        answer = "物料防水接头，业务单据 INBOUND_ORDER/8。[S2]"
        covered, missing, _unknown = answer_coverage(q, answer, evidence, ["S2"])
        self.assertFalse(covered)

    def test_citation_exists_but_not_support_field(self):
        from models import answer_coverage
        q = "请查询批次 B20260706009 的物料和业务单据。"
        # S1 存在且被引用，但 S1 属于 B 批次，不支持 A 的业务单据
        answer = "物料防水接头，业务单据 INBOUND_ORDER/8。[S1]"
        covered, missing, _unknown = answer_coverage(q, answer, self.evidence, ["S1"])
        self.assertFalse(covered)

    def test_identity_flows_to_store_scope(self):
        rows = [_row("批次 B20260706009 物料 MAT-0001", document_id="dA")]
        models = _FakeModels()
        store = _IdentityRecordingStore(rows)
        engine = KnowledgeEngine(store, models)
        identity = SimpleNamespace(user="alice")
        engine.chat(identity, "all", "请查询批次 B20260706009 的物料。", [])
        self.assertTrue(store.seen_identities)
        self.assertIs(store.seen_identities[0], identity)


class _ScriptedModels(_FakeModels):
    """返回固定回答并记录真实收到的 evidence（用于单批次验证测试）。"""

    def __init__(self, answer_text):
        super().__init__()
        self.answer_text = answer_text

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence})
        ids = [item["id"] for item in evidence]
        body = self.answer_text + " " + " ".join(f"[{i}]" for i in ids)
        return {"answer": body, "status": "answered", "citation_ids": ids}


class SingleBatchIsolationTest(unittest.TestCase):
    def test_b_single_partial_answer_allows_unknown_freeze_reason(self):
        rows = [_row(PERSONAL06, document_id="dB", file_name="p06.md")]
        models = _ScriptedModels(
            "物料法兰连接盘 M-LOG-FLANGE，库位 A-04-01，在手100、可用100、冻结0；"
            "冻结原因当前检索资料未提供可核实的冻结原因，暂时无法确认。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260717006 的物料、库位、在手数量、可用数量、冻结数量、冻结原因。", [])
        self.assertEqual(len(models.answer_calls), 1)
        self.assertTrue(all("B20260717006" in str(item.get("text", ""))
                            for item in models.answer_calls[0]["evidence"]))
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "冻结原因" and u.get("batch") == "B20260717006"
                            for u in result["unknownFields"]), result["unknownFields"])

    def test_a_single_unknown_document_allowed(self):
        rows = [_row(PERSONAL05, document_id="dA")]
        models = _ScriptedModels(
            "物料防水接头（WATER-JOINT），库位 A-02-08，在手99、可用97、冻结2，"
            "冻结原因质检不合格；业务单据无具体业务单据信息，需进一步核实。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位、冻结原因和业务单据。", [])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "业务单据" for u in result["unknownFields"]),
                        result["unknownFields"])

    def test_single_batch_evidence_excludes_other_and_unattributed(self):
        rows = [
            _row("批次 B20260706009 物料 MAT-0001 库位 A-01-02", document_id="dA"),
            _row("批次 B20260717006 物料 MAT-0002 库位 A-02-03", document_id="dB"),
            _row("普通说明没有批次", document_id="dX"),
        ]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        engine.chat(SimpleNamespace(user="alice"), "all",
                    "请查询批次 B20260706009 的物料和库位。", [])
        self.assertEqual(len(models.answer_calls), 1)
        texts = " ".join(str(item.get("text", ""))
                         for item in models.answer_calls[0]["evidence"])
        self.assertIn("MAT-0001", texts)
        self.assertNotIn("MAT-0002", texts)
        self.assertNotIn("普通说明", texts)

    def test_single_batch_fabricated_document_rejected(self):
        rows = [_row(PERSONAL05, document_id="dA")]
        models = _ScriptedModels("物料防水接头，库位 A-02-08，业务单据 INBOUND_ORDER/8。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位和业务单据。", [])
        self.assertNotEqual(result["status"], "answered")

    def test_single_batch_wrong_numeric_rejected(self):
        rows = [_row(PERSONAL05, document_id="dA")]
        models = _ScriptedModels("物料防水接头，库位 A-02-08，在手98。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位和在手数量。", [])
        self.assertNotEqual(result["status"], "answered")

    def test_single_batch_cannot_borrow_other_batch_document(self):
        rows = [
            _row(PERSONAL05, document_id="dA"),
            _row(PERSONAL06, document_id="dB"),
        ]
        models = _ScriptedModels("物料防水接头，库位 A-02-08，业务单据 INBOUND_ORDER/8。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位和业务单据。", [])
        self.assertNotEqual(result["status"], "answered")


class BusinessDocumentUnknownAndMaterialTest(unittest.TestCase):
    """业务单据未知措辞与物料编码抽取（真实失败点的定点回归）。"""

    def test_a_document_no_specific_info_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status(
            "业务单据", PERSONAL05, "业务单据：无具体业务单据信息，需进一步核实。"),
            FIELD_UNKNOWN)

    def test_a_document_not_provided_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status(
            "业务单据", PERSONAL05, "当前资料未提供可核实的关联业务单据，暂时无法确认。"),
            FIELD_UNKNOWN)

    def test_a_document_fabricated_is_unsupported(self):
        from models import _field_status, FIELD_UNSUPPORTED
        self.assertEqual(_field_status(
            "业务单据", PERSONAL05, "业务单据 INBOUND_ORDER/8。"), FIELD_UNSUPPORTED)

    def test_a_core_fields_with_unknown_document_answered(self):
        evidence = [{"id": "S2", "text": PERSONAL05, "batch_ids": ["B20260706009"]}]
        answer = ("物料防水接头（WATER-JOINT），库位 A-02-08，在手99、可用97、冻结2，"
                  "冻结原因质检不合格；业务单据无具体业务单据信息，需进一步核实。[S2]")
        covered, missing = answer_covers_question(
            "请查询批次 B20260706009 的物料、库位、在手数量、可用数量、冻结数量、冻结原因和业务单据。",
            answer, evidence, ["S2"])
        self.assertTrue(covered, missing)

    def test_a_material_synonym_supported(self):
        from models import _field_status, FIELD_SUPPORTED
        self.assertEqual(_field_status("物料", PERSONAL05, "物料：防水接头（WATER-JOINT）。"),
                         FIELD_SUPPORTED)

    def test_b_material_supported(self):
        from models import _field_status, FIELD_SUPPORTED
        self.assertEqual(_field_status("物料", PERSONAL06, "物料：法兰连接盘（M-LOG-FLANGE）。"),
                         FIELD_SUPPORTED)

    def test_wrong_material_rejected(self):
        from models import _field_status, FIELD_UNSUPPORTED
        self.assertEqual(_field_status("物料", PERSONAL05, "物料：法兰连接盘（M-LOG-FLANGE）。"),
                         FIELD_UNSUPPORTED)
        self.assertEqual(_field_status("物料", PERSONAL06, "物料：防水接头（WATER-JOINT）。"),
                         FIELD_UNSUPPORTED)

    def test_material_connector_not_extracted(self):
        from models import _field_values
        values = _field_values("物料与批次对应关系\n物料：防水接头（WATER-JOINT）", "物料")
        self.assertIn("防水接头（WATER-JOINT）", values)
        self.assertNotIn("与", values)


TABLE_A = (
    "| 批次 | 物料 | 库位 | 在手 | 可用 | 冻结 | 冻结原因 | 冻结记录 |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
    "| B20260706009 | 防水接头（WATER-JOINT） | A-02-08 | 99 | 97 | 2 | 质检不合格 | FZ20260712203958828502 |"
)
TABLE_B = (
    "| 批次 | 物料 | 库位 | 在手 | 可用 | 冻结 | 来源单据 | 来源编号 |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
    "| B20260717006 | 法兰连接盘（M-LOG-FLANGE） | A-04-01 | 100 | 100 | 0 | INBOUND_ORDER | 8 |"
)


class EvidenceFactParserTest(unittest.TestCase):
    def test_column_table_extracts_fields(self):
        from models import _field_values
        self.assertEqual(_field_values(TABLE_A, "物料"), ["防水接头（WATER-JOINT）"])
        self.assertEqual(_field_values(TABLE_A, "库位"), ["A-02-08"])
        self.assertEqual(_field_values(TABLE_A, "在手数量"), ["99"])
        self.assertEqual(_field_values(TABLE_A, "冻结数量"), ["2"])
        self.assertEqual(_field_values(TABLE_A, "冻结原因"), ["质检不合格"])
        self.assertEqual(_field_values(TABLE_B, "业务单据"), ["INBOUND_ORDER"])
        self.assertEqual(_field_values(TABLE_B, "来源编号"), ["8"])

    def test_key_value_table_extracts_fields(self):
        from models import _field_values
        text = ("| 项目 | 内容 |\n| --- | --- |\n"
                "| 批次 | B20260706009 |\n| 物料 | 防水接头（WATER-JOINT） |\n| 库位 | A-02-08 |")
        self.assertEqual(_field_values(text, "物料"), ["防水接头（WATER-JOINT）"])
        self.assertEqual(_field_values(text, "库位"), ["A-02-08"])

    def test_heading_connector_not_value(self):
        from models import _field_values
        self.assertEqual(_field_values("## 物料与批次对应关系", "物料"), [])

    def test_table_material_supported(self):
        from models import _field_status, FIELD_SUPPORTED
        self.assertEqual(_field_status("物料", TABLE_A, "物料：防水接头（WATER-JOINT）。"),
                         FIELD_SUPPORTED)


class FrozenReasonUnknownTest(unittest.TestCase):
    def test_empty_reason_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status("冻结原因", PERSONAL06, "冻结原因为空。"), FIELD_UNKNOWN)

    def test_not_provided_reason_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status("冻结原因", PERSONAL06, "资料未提供冻结原因，暂时无法确认。"),
                         FIELD_UNKNOWN)

    def test_fabricated_reason_is_unsupported(self):
        from models import _field_status, FIELD_UNSUPPORTED
        self.assertEqual(_field_status("冻结原因", PERSONAL06, "冻结原因：质检不合格。"),
                         FIELD_UNSUPPORTED)

    def test_b_supported_fields(self):
        from models import _field_status, FIELD_SUPPORTED
        self.assertEqual(_field_status("物料", PERSONAL06, "物料：法兰连接盘（M-LOG-FLANGE）。"),
                         FIELD_SUPPORTED)
        self.assertEqual(_field_status("业务单据", PERSONAL06, "业务单据 INBOUND_ORDER，来源编号 8。"),
                         FIELD_SUPPORTED)
        self.assertEqual(_field_status("来源编号", PERSONAL06, "来源编号 8。"), FIELD_SUPPORTED)


class ModelPayloadNormalizationTest(unittest.TestCase):
    def _settings(self):
        return Settings("k" * 40, __import__("pathlib").Path("unused"),
                        "http://127.0.0.1:1", "emb", "chat", "", "", 5, 1024)

    def test_dict(self):
        from models import _normalize_model_payload
        self.assertEqual(_normalize_model_payload({"answer": "A", "citation_ids": ["S1"]}),
                         ("A", ["S1"]))

    def test_json_string(self):
        from models import _normalize_model_payload
        self.assertEqual(_normalize_model_payload('{"answer":"A","citation_ids":["S1"]}'),
                         ("A", ["S1"]))

    def test_list(self):
        from models import _normalize_model_payload
        self.assertEqual(_normalize_model_payload([{"answer": "A", "citation_ids": ["S1"]}]),
                         ("A", ["S1"]))

    def test_citation_string(self):
        from models import _normalize_model_payload
        self.assertEqual(_normalize_model_payload({"answer": "A", "citation_ids": "S1, S2"}),
                         ("A", ["S1", "S2"]))

    def test_invalid(self):
        from models import _normalize_model_payload
        self.assertIsNone(_normalize_model_payload("not json"))
        self.assertIsNone(_normalize_model_payload(None))
        self.assertIsNone(_normalize_model_payload([1, 2, 3]))

    def test_answer_local_handles_list_payload(self):
        client = Models(self._settings())
        client.post = lambda url, body: {"message": {"content": [
            {"answer": "温度为18度", "citation_ids": ["S1"]}]}}
        result = client.answer("q", [{"id": "S1", "text": "18"}], "alice")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citation_ids"], ["S1"])

    def test_answer_local_handles_bad_payload(self):
        client = Models(self._settings())
        client.post = lambda url, body: {"message": {"content": "not json"}}
        result = client.answer("q", [{"id": "S1", "text": "18"}], "alice")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citation_ids"], [])


class FinalBatchTableTest(unittest.TestCase):
    def test_a_single_table_answered(self):
        rows = [_row(TABLE_A, document_id="dA")]
        models = _ScriptedModels(
            "物料防水接头（WATER-JOINT），库位 A-02-08，在手99、可用97、冻结2，"
            "冻结原因质检不合格；业务单据无具体业务单据信息，需进一步核实。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位、在手数量、可用数量、冻结数量、冻结原因和业务单据。", [])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "业务单据" for u in result["unknownFields"]))

    def test_double_batch_table_both_answered(self):
        rows = [_row(TABLE_A, document_id="dA"), _row(TABLE_B, document_id="dB")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请分别查询批次 B20260706009 和 B20260717006 的物料、库位和在手数量。", [])
        self.assertEqual(len(models.answer_calls), 2)
        self.assertEqual(result["status"], "answered")
        for call in models.answer_calls:
            batches = {bid for item in call["evidence"] for bid in (item.get("batch_ids") or [])}
            self.assertEqual(len(batches), 1)


REAL_P05 = (
    "| 项目 | 本次记录 |\n"
    "| --- | --- |\n"
    "| 查询时点 | 2026-11-21 22:57:27.7339296+08:00 |\n"
    "| 库存记录编号 | 274 |\n"
    "| 物料与批次 | 防水接头（WATER-JOINT），批次 B20260706009 |\n"
    "| 库位 | A-02-08 |\n"
    "| 数量 | 在手 99，可用 97，冻结 2 |\n"
    "| 冻结记录与时间 | FZ20260712203958828502；2026-07-12T20:39:59 |\n"
    "| 冻结原因 | 质检不合格 |\n"
    "| 核对结果 | 冻结操作记录与库存对象一致；本次未执行解冻，保留系统当前冻结数量 |"
)
REAL_P06 = (
    "| 项目 | 本次记录 |\n"
    "| --- | --- |\n"
    "| 查询时点 | 2026-11-21 22:57:27.7339296+08:00 |\n"
    "| 物料 | 法兰连接盘（M-LOG-FLANGE） |\n"
    "| 批次 | B20260717006 |\n"
    "| 当前库位与库存 | A-04-01；在手 100，可用 100，冻结 0 |\n"
    "| 本次返回的该批次流水 | 1 笔 |\n"
    "| 流水编号与时间 | TXN20260717214742598120；2026-07-17T21:47:43 |\n"
    "| 流水变化 | INBOUND；变更前 0，变化 100，变更后 100 |\n"
    "| 来源单据 | INBOUND_ORDER，来源编号 8 |\n"
    "| 核对结论 | 本次返回的入库流水变更后数量与该库存记录当前在手数量一致 |"
)
QUERY_A = ("请查询批次 B20260706009 的物料、库位、在手数量、可用数量、冻结数量、"
           "冻结原因和业务单据。")
QUERY_B = ("请查询批次 B20260717006 的物料、库位、在手数量、可用数量、冻结数量、"
           "冻结原因和业务单据。")


class RealDocumentTableTest(unittest.TestCase):
    """用真实上传的两张 键值表 验证解析与端到端回答。"""

    def test_parse_a_fields(self):
        from models import _field_values
        self.assertEqual(_field_values(REAL_P05, "物料"), ["防水接头（WATER-JOINT）"])
        self.assertEqual(_field_values(REAL_P05, "库位"), ["A-02-08"])
        self.assertEqual(_field_values(REAL_P05, "在手数量"), ["99"])
        self.assertEqual(_field_values(REAL_P05, "可用数量"), ["97"])
        self.assertEqual(_field_values(REAL_P05, "冻结数量"), ["2"])
        self.assertEqual(_field_values(REAL_P05, "冻结原因"), ["质检不合格"])
        self.assertEqual(_field_values(REAL_P05, "冻结记录"), ["FZ20260712203958828502"])
        self.assertEqual(_field_values(REAL_P05, "业务单据"), [])

    def test_parse_b_fields(self):
        from models import _field_values
        self.assertEqual(_field_values(REAL_P06, "物料"), ["法兰连接盘（M-LOG-FLANGE）"])
        self.assertEqual(_field_values(REAL_P06, "库位"), ["A-04-01"])
        self.assertEqual(_field_values(REAL_P06, "在手数量"), ["100"])
        self.assertEqual(_field_values(REAL_P06, "可用数量"), ["100"])
        self.assertEqual(_field_values(REAL_P06, "冻结数量"), ["0"])
        self.assertEqual(_field_values(REAL_P06, "业务单据"), ["INBOUND_ORDER"])
        self.assertEqual(_field_values(REAL_P06, "来源编号"), ["8"])
        self.assertEqual(_field_values(REAL_P06, "流水编号"), ["TXN20260717214742598120"])
        self.assertEqual(_field_values(REAL_P06, "冻结原因"), [])

    def test_a_single_answered_with_unknown_document(self):
        rows = [_row(REAL_P05, document_id="dA")]
        models = _ScriptedModels(
            "物料防水接头（WATER-JOINT），库位 A-02-08，在手99、可用97、冻结2，"
            "冻结原因质检不合格；业务单据无具体业务单据信息，需进一步核实。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_A, [])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "业务单据" for u in result["unknownFields"]))
        self.assertEqual(len(models.answer_calls), 1)

    def test_b_single_answered_with_unknown_reason(self):
        rows = [_row(REAL_P06, document_id="dB")]
        models = _ScriptedModels(
            "物料法兰连接盘（M-LOG-FLANGE），库位 A-04-01，在手100、可用100、冻结0，"
            "业务单据 INBOUND_ORDER，来源编号 8；冻结原因为空。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_B, [])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "冻结原因" for u in result["unknownFields"]))
        self.assertEqual(len(models.answer_calls), 1)

    def test_double_batch_real_docs_both_answered(self):
        rows = [_row(REAL_P05, document_id="dA"), _row(REAL_P06, document_id="dB")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请分别查询批次 B20260706009 和 B20260717006 的物料、库位和在手数量。", [])
        self.assertEqual(len(models.answer_calls), 2)
        self.assertEqual(result["status"], "answered")
        for call in models.answer_calls:
            batches = {bid for item in call["evidence"] for bid in (item.get("batch_ids") or [])}
            self.assertEqual(len(batches), 1)

    def test_no_retry_when_first_answer_valid(self):
        evidence = [{"id": "S1", "text": REAL_P05, "batch_ids": ["B20260706009"]}]
        answer = ("物料防水接头（WATER-JOINT），库位 A-02-08，在手99、可用97、冻结2，"
                  "冻结原因质检不合格；业务单据无具体业务单据信息，需进一步核实。[S1]")
        result = {"answer": answer, "status": "answered", "citation_ids": ["S1"]}
        retried = []

        def retry(q, e):
            retried.append(1)
            raise AssertionError("retry must not be called for a valid first answer")

        validated, status, refs = verified_response(
            result, {"S1"}, question=QUERY_A, evidence=evidence, retry=retry)
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S1"])
        self.assertEqual(retried, [])


REAL_A_ANSWER = (
    "物料：防水接头（WATER-JOINT） - 库位：A-02-08 - 在手数量：99 - 可用数量：97 - "
    "冻结数量：2 - 冻结原因：质检不合格 - 业务单据：无 以上信息均来自文件 [S1]。 "
    "当前检索到的资料未提供可核实的其他批次信息，暂时无法确认。")
REAL_B_ANSWER = (
    "物料：法兰连接盘（M-LOG-FLANGE） - 库位：A-04-01 - 在手数量：100 - 可用数量：100 - "
    "冻结数量：0 - 冻结原因：无 - 业务单据：INBOUND_ORDER - 流水编号：TXN20260717214742598120 - "
    "流水变化：入库，变更前数量为0，变更后数量为100。 [S1]")


class RealModelAnswerTest(unittest.TestCase):
    """使用真实运行日志中的模型回答结构，验证三态与引用清理。"""

    def test_a_business_document_absent_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status("业务单据", REAL_P05, REAL_A_ANSWER), FIELD_UNKNOWN)

    def test_a_core_fields_supported(self):
        from models import _field_status, FIELD_SUPPORTED
        for field in ("物料", "库位", "在手数量", "可用数量", "冻结数量", "冻结原因"):
            self.assertEqual(_field_status(field, REAL_P05, REAL_A_ANSWER), FIELD_SUPPORTED, field)

    def test_a_answer_covers_with_unknown_document(self):
        evidence = [{"id": "S1", "text": REAL_P05, "batch_ids": ["B20260706009"]}]
        covered, missing = answer_covers_question(QUERY_A, REAL_A_ANSWER, evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_b_frozen_reason_absent_is_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        self.assertEqual(_field_status("冻结原因", REAL_P06, REAL_B_ANSWER), FIELD_UNKNOWN)

    def test_b_supported_fields(self):
        from models import _field_status, FIELD_SUPPORTED
        for field in ("物料", "库位", "在手数量", "可用数量", "冻结数量", "业务单据"):
            self.assertEqual(_field_status(field, REAL_P06, REAL_B_ANSWER), FIELD_SUPPORTED, field)

    def test_b_answer_covers_with_unknown_reason(self):
        evidence = [{"id": "S1", "text": REAL_P06, "batch_ids": ["B20260717006"]}]
        covered, missing = answer_covers_question(QUERY_B, REAL_B_ANSWER, evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_absent_does_not_leak_across_fields(self):
        from models import _field_status, FIELD_SUPPORTED
        # B 回答里冻结原因的“无”不能把业务单据判成 unknown
        self.assertEqual(_field_status("业务单据", REAL_P06, REAL_B_ANSWER), FIELD_SUPPORTED)

    def test_strip_spaced_semicolon_group(self):
        from models import _strip_answer_citations
        self.assertEqual(_strip_answer_citations("答案 [ S1; S3 ] [S1] [S3]"), "答案  [S1] [S3]")

    def test_strip_duplicate_single(self):
        from models import _strip_answer_citations
        self.assertEqual(_strip_answer_citations("答案 [S1] [S1]"), "答案 [S1]")

    def test_per_batch_question_removes_other_batch(self):
        rows = [_row(REAL_P05, document_id="dA"), _row(REAL_P06, document_id="dB")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        engine.chat(SimpleNamespace(user="alice"), "all",
                    "同时查询 B20260706009 和 B20260717006 的物料、库位、在手数量。", [])
        questions = [call["question"] for call in models.answer_calls]
        self.assertEqual(len(questions), 2)
        self.assertFalse(any("（其他批次）" in q for q in questions))
        self.assertFalse(any("B20260706009" in q and "B20260717006" in q for q in questions))


class _DupModels(_FakeModels):
    """按批次返回“重复两遍”的回答，用于验证按批次去重。"""

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence})
        ids = [item["id"] for item in evidence]
        marker = f"[{ids[0]}]" if ids else ""
        if "B20260706009" in question:
            body = "物料：防水接头（WATER-JOINT）；库位：A-02-08；在手数量：99。"
        elif "B20260717006" in question:
            body = "物料：法兰连接盘（M-LOG-FLANGE）；库位：A-04-01；在手数量：100。"
        else:
            body = "物料：未知。"
        line = body + marker
        return {"answer": line + "\n" + line, "status": "answered",
                "citation_ids": [ids[0]] if ids else []}


class MultiBatchDedupTest(unittest.TestCase):
    def test_dedupe_merges_duplicate_lines_and_citations(self):
        from rag import _dedupe_batch_answer
        answer = "物料：X。[S1]\n库位：Y。[S1]\n\n物料：X。[S2]\n库位：Y。[S2]"
        result = _dedupe_batch_answer(answer)
        self.assertEqual(result.count("物料：X。"), 1)
        self.assertEqual(result.count("库位：Y。"), 1)
        self.assertIn("[S1]", result)
        self.assertIn("[S2]", result)

    def test_double_batch_answer_has_no_duplicate(self):
        rows = [_row(REAL_P05, document_id="dA"), _row(REAL_P06, document_id="dB")]
        models = _DupModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "同时查询 B20260706009 和 B20260717006 的物料、库位、在手数量。请分别列出两个批次的结果", [])
        self.assertEqual(result["status"], "answered")
        self.assertIn("B20260706009", result["answer"])
        self.assertIn("B20260717006", result["answer"])
        self.assertEqual(result["answer"].count("防水接头（WATER-JOINT）"), 1)
        self.assertEqual(result["answer"].count("法兰连接盘（M-LOG-FLANGE）"), 1)
        self.assertEqual(len(result["citations"]), 2)

    def test_per_batch_question_drops_multi_batch_instruction(self):
        rows = [_row(REAL_P05, document_id="dA"), _row(REAL_P06, document_id="dB")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        engine.chat(
            SimpleNamespace(user="alice"), "all",
            "同时查询 B20260706009 和 B20260717006 的物料、库位、在手数量。请分别列出两个批次的结果", [])
        for call in models.answer_calls:
            q = call["question"]
            self.assertNotIn("两个批次", q)
            self.assertNotIn("分别列出", q)
            self.assertFalse("B20260706009" in q and "B20260717006" in q)

    def test_single_batch_answer_unchanged(self):
        rows = [_row(REAL_P05, document_id="dA")]
        models = _FakeModels()
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(
            SimpleNamespace(user="alice"), "all",
            "请查询批次 B20260706009 的物料、库位和在手数量。", [])
        self.assertEqual(result["status"], "answered")
        self.assertNotIn("【", result["answer"])


LATEST_A = ("物料：防水接头（WATER-JOINT）；库位：A-02-08；在手数量：99；可用数量：97；"
            "冻结数量：2；冻结原因：质检不合格；业务单据：无。[S1]")
LATEST_B = ("- **物料**：法兰连接盘（M-LOG-FLANGE）\n- **库位**：A-04-01\n- **在手数量**：100\n"
            "- **可用数量**：100\n- **冻结数量**：0\n"
            "- **冻结原因**：当前检索到的资料未提供可冻结数量的明确原因，暂时无法确认\n"
            "- **业务单据**：来源单据为 INBOUND_ORDER，来源编号为 8。[S1]")


class StructuredAnswerFormatTest(unittest.TestCase):
    FIELDS = ("物料", "库位", "在手数量", "可用数量", "冻结数量", "冻结原因", "业务单据")

    def _run_single(self, table, answer, query):
        models = _ScriptedModels(answer)
        engine = KnowledgeEngine(_FakeStore([_row(table, document_id="d1")]), models)
        return engine.chat(SimpleNamespace(user="alice"), "all", query, [])

    def test_a_single_horizontal_to_per_field(self):
        ans = self._run_single(REAL_P05, LATEST_A, QUERY_A)["answer"]
        self.assertIn("**批次 B20260706009**", ans)
        self.assertIn("- 物料：防水接头（WATER-JOINT）", ans)
        self.assertIn("- 库位：A-02-08", ans)
        self.assertIn("- 在手数量：99", ans)
        self.assertIn("- 业务单据：资料未提供，无法确认", ans)
        self.assertIn("[S1]", ans)
        for field in self.FIELDS:
            self.assertEqual(ans.count(f"- {field}："), 1, field)

    def test_b_single_list_stays_per_field(self):
        ans = self._run_single(REAL_P06, LATEST_B, QUERY_B)["answer"]
        self.assertIn("**批次 B20260717006**", ans)
        self.assertIn("- 物料：法兰连接盘（M-LOG-FLANGE）", ans)
        self.assertIn("- 业务单据：来源单据为 INBOUND_ORDER，来源编号为 8", ans)
        self.assertIn("暂时无法确认", ans)
        self.assertIn("[S1]", ans)
        for field in self.FIELDS:
            self.assertEqual(ans.count(f"- {field}："), 1, field)

    def test_double_batch_unified_format(self):
        rows = [_row(REAL_P05, document_id="dA"), _row(REAL_P06, document_id="dB")]

        class _PerBatch(_FakeModels):
            def answer(self, question, evidence, user):
                self.answer_calls.append({"question": question, "evidence": evidence})
                ids = [item["id"] for item in evidence]
                body = ("物料：防水接头（WATER-JOINT）；库位：A-02-08；在手数量：99。"
                        if "B20260706009" in question else
                        "物料：法兰连接盘（M-LOG-FLANGE）；库位：A-04-01；在手数量：100。")
                marker = f"[{ids[0]}]" if ids else ""
                return {"answer": body + marker, "status": "answered",
                        "citation_ids": [ids[0]] if ids else []}

        engine = KnowledgeEngine(_FakeStore(rows), _PerBatch())
        ans = engine.chat(SimpleNamespace(user="alice"), "all",
                          "同时查询 B20260706009 和 B20260717006 的物料、库位、在手数量。", [])["answer"]
        self.assertIn("**批次 B20260706009**", ans)
        self.assertIn("**批次 B20260717006**", ans)
        self.assertIn("- 物料：防水接头（WATER-JOINT）", ans)
        self.assertIn("- 物料：法兰连接盘（M-LOG-FLANGE）", ans)
        self.assertEqual(ans.count("- 物料："), 2)
        self.assertEqual(ans.count("- 库位："), 2)
        self.assertEqual(ans.count("- 在手数量："), 2)

    def test_non_batch_answer_unchanged(self):
        models = _ScriptedModels("保质期是六个月。")
        engine = KnowledgeEngine(_FakeStore([_row("保质期 六个月", document_id="d1")]), models)
        ans = engine.chat(SimpleNamespace(user="alice"), "all", "QS-42 的保质期？", [])["answer"]
        self.assertNotIn("**批次", ans)
        self.assertIn("保质期是六个月", ans)


class BusinessDocumentRobustnessTest(unittest.TestCase):
    """A 单批次只有业务单据无证据：各种措辞/省略应为 unknown，编造具体单据才 unsupported。"""

    def test_absent_phrasings_are_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        for answer in ("业务单据：不涉及。", "业务单据：无相关记录。", "业务单据：未提及。",
                       "业务单据：无。", "物料：防水接头。"):
            self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNKNOWN, answer)

    def test_dash_separated_answer_unknown(self):
        from models import _field_status, FIELD_UNKNOWN
        answer = ("物料：防水接头（WATER-JOINT） - 库位：A-02-08 - 在手数量：99 - "
                  "可用数量：97 - 冻结数量：2 - 冻结原因：质检不合格 - "
                  "业务单据：无 以上信息均来自文件 [S1]。")
        self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNKNOWN)

    def test_fabricated_document_unsupported(self):
        from models import _field_status, FIELD_UNSUPPORTED
        self.assertEqual(_field_status("业务单据", REAL_P05, "业务单据：INBOUND_ORDER/8。"),
                         FIELD_UNSUPPORTED)

    def test_a_single_dash_answer_answered(self):
        rows = [_row(REAL_P05, document_id="dA")]
        models = _ScriptedModels(
            "物料：防水接头（WATER-JOINT） - 库位：A-02-08 - 在手数量：99 - 可用数量：97 - "
            "冻结数量：2 - 冻结原因：质检不合格 - 业务单据：无。")
        engine = KnowledgeEngine(_FakeStore(rows), models)
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_A, [])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any(u.get("field") == "业务单据" for u in result["unknownFields"]))

    def test_location_strips_batch_reference(self):
        from rag import _extract_answer_fields
        values = _extract_answer_fields(
            "物料：防水接头（WATER-JOINT）；库位：A-02-08，批次 B20260706009；在手数量：99",
            ["物料", "库位", "在手数量"])
        self.assertEqual(values["库位"], "A-02-08")

    def test_document_value_strips_source_disclaimer(self):
        from rag import _extract_answer_fields
        values = _extract_answer_fields(
            "物料：防水接头（WATER-JOINT） - 库位：A-02-08 - 业务单据：无 以上信息均来自文件 [S1]。",
            ["物料", "库位", "业务单据"])
        self.assertEqual(values["业务单据"], "无")

    def test_a_real_answer_rendered_cleanly(self):
        rows = [_row(REAL_P05, document_id="dA")]
        engine = KnowledgeEngine(_FakeStore(rows), _ScriptedModels(REAL_A_ANSWER))
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_A, [])
        self.assertEqual(result["status"], "answered")
        self.assertIn("- 业务单据：资料未提供，无法确认", result["answer"])
        self.assertNotIn("以上信息均来自文件", result["answer"])


class CitationAndDocumentSemanticsTest(unittest.TestCase):
    """真实失败点：业务单据语义归属 + 引用声明混入批次号/文件名。"""

    def test_frozen_operation_is_not_a_document(self):
        from models import _field_status, FIELD_UNKNOWN
        answer = "业务单据：未执行解冻操作，系统保持当前的冻结数量。"
        self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNKNOWN)

    def test_filename_and_batch_are_not_a_document(self):
        from models import _field_status, FIELD_UNKNOWN
        answer = "业务单据：缺少 [批次 B20260706009] 个人05_冻结库存原因核查记录.md"
        self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNKNOWN)

    def test_record_code_filename_is_not_a_document(self):
        from models import _field_status, FIELD_UNKNOWN
        answer = "业务单据：FZ20260712203958828502.md"
        self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNKNOWN)

    def test_fabricated_real_document_is_unsupported(self):
        from models import _field_status, FIELD_UNSUPPORTED
        for answer in ("业务单据：INBOUND_ORDER，来源编号 8。",
                       "业务单据：入库单 IN-2026-001"):
            self.assertEqual(_field_status("业务单据", REAL_P05, answer), FIELD_UNSUPPORTED, answer)

    def test_real_document_supported_for_b(self):
        from models import _field_status, FIELD_SUPPORTED
        answer = "业务单据：INBOUND_ORDER，来源编号 8。"
        self.assertEqual(_field_status("业务单据", REAL_P06, answer), FIELD_SUPPORTED)

    def test_declared_citation_drops_batch_and_file(self):
        from models import _normalize_model_payload
        answer, ids = _normalize_model_payload(
            {"answer": "物料防水接头 [S1]", "citation_ids": ["S1", "B20260706009", "个人05_记录.md"]})
        self.assertEqual(ids, ["S1"])

    def test_validated_answer_accepts_polluted_declared(self):
        from models import _validated_answer
        result = {"answer": "物料防水接头 [S1]", "status": "answered",
                  "citation_ids": ["S1", "B20260706009"]}
        validated, status, refs = _validated_answer(result, {"S1"})
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S1"])
        self.assertEqual(validated, "物料防水接头 [S1]")

    def test_validated_answer_still_rejects_invalid_s_id(self):
        from models import _validated_answer
        result = {"answer": "物料防水接头 [S1]", "status": "answered", "citation_ids": ["S2"]}
        self.assertIsNone(_validated_answer(result, {"S1"}))

    def test_batch_only_declaration_uses_inline_refs(self):
        from models import _validated_answer
        result = {"answer": "物料防水接头 [S1]", "status": "answered",
                  "citation_ids": ["B20260706009"]}
        validated, status, refs = _validated_answer(result, {"S1"})
        self.assertEqual(status, "answered")
        self.assertEqual(refs, ["S1"])

    def test_empty_declaration_with_inline_still_rejected(self):
        from models import _validated_answer
        result = {"answer": "物料防水接头 [S1]", "status": "answered", "citation_ids": []}
        self.assertIsNone(_validated_answer(result, {"S1"}))

    def test_a_frozen_operation_renders_unknown_document(self):
        class _Models(_FakeModels):
            def answer(self, question, evidence, user):
                self.answer_calls.append({"question": question, "evidence": evidence})
                ids = [item["id"] for item in evidence]
                body = ("物料：防水接头（WATER-JOINT）；库位：A-02-08；在手数量：99；"
                        "可用数量：97；冻结数量：2；冻结原因：质检不合格；"
                        "业务单据：未执行解冻操作，系统保持当前的冻结数量。")
                return {"answer": f"{body} [{ids[0]}]", "status": "answered",
                        "citation_ids": [ids[0], "B20260706009"]}

        engine = KnowledgeEngine(_FakeStore([_row(REAL_P05, document_id="dA")]), _Models())
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_A, [])
        self.assertEqual(result["status"], "answered")
        self.assertIn("- 业务单据：资料未提供，无法确认", result["answer"])
        self.assertNotIn("未执行解冻操作", result["answer"])
        self.assertEqual([c["id"] for c in result["citations"]], ["S1"])
        self.assertTrue(any(u.get("field") == "业务单据" for u in result["unknownFields"]))

    def test_b_real_document_kept_through_engine(self):
        class _Models(_FakeModels):
            def answer(self, question, evidence, user):
                self.answer_calls.append({"question": question, "evidence": evidence})
                ids = [item["id"] for item in evidence]
                body = ("物料：法兰连接盘（M-LOG-FLANGE）；库位：A-04-01；在手数量：100；"
                        "可用数量：100；冻结数量：0；冻结原因：无；"
                        "业务单据：INBOUND_ORDER，来源编号 8。")
                return {"answer": f"{body} [{ids[0]}]", "status": "answered",
                        "citation_ids": [ids[0]]}

        engine = KnowledgeEngine(_FakeStore([_row(REAL_P06, document_id="dB")]), _Models())
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_B, [])
        self.assertEqual(result["status"], "answered")
        self.assertIn("- 业务单据：INBOUND_ORDER，来源编号 8", result["answer"])
        self.assertNotIn("资料未提供", result["answer"])

    def test_missing_core_field_still_rejected(self):
        class _Models(_FakeModels):
            def answer(self, question, evidence, user):
                self.answer_calls.append({"question": question, "evidence": evidence})
                ids = [item["id"] for item in evidence]
                return {"answer": f"物料：防水接头（WATER-JOINT）。 [{ids[0]}]",
                        "status": "answered", "citation_ids": [ids[0]]}

        engine = KnowledgeEngine(_FakeStore([_row(REAL_P05, document_id="dA")]), _Models())
        result = engine.chat(SimpleNamespace(user="alice"), "all", QUERY_A, [])
        self.assertEqual(result["status"], "insufficient_evidence")


class FrozenRecordCoverageTest(unittest.TestCase):
    """GraphRAG 冻结记录编号：别名必须回退到规范字段并通过覆盖校验。"""

    QUESTION = "批次 B20260706009 的冻结记录编号是什么？"

    def test_alias_value_resolves_to_canonical(self):
        from models import _field_values
        self.assertEqual(_field_values(REAL_P05, "冻结记录编号"),
                         ["FZ20260712203958828502"])
        # 原有规范字段行为不变。
        self.assertEqual(_field_values(REAL_P05, "冻结记录"),
                         ["FZ20260712203958828502"])

    def test_answer_coverage_accepts_frozen_record_number(self):
        evidence = [{"id": "S1", "text": REAL_P05, "batch_ids": ["B20260706009"]}]
        answer = "批次 B20260706009 的冻结记录编号是 FZ20260712203958828502。[S1]"
        covered, missing = answer_covers_question(self.QUESTION, answer, evidence, ["S1"])
        self.assertTrue(covered, missing)

    def test_graph_answer_returns_frozen_record_number(self):
        from rag import answer_from_graph

        class _Models:
            def __init__(self):
                self.settings = SimpleNamespace(mode="local")
                self.calls = []

            def answer(self, question, evidence, user):
                self.calls.append({"question": question, "evidence": evidence})
                ids = [item["id"] for item in evidence]
                return {"answer": (f"批次 B20260706009 的冻结记录编号是 "
                                   f"FZ20260712203958828502。[{ids[0]}]"),
                        "status": "answered", "citation_ids": ids}

        graph_result = {
            "relations": [
                _relation("B20260706009", "冻结记录", "FZ20260712203958828502",
                          [_source("c1", "dA", excerpt=REAL_P05)], "f-frozen"),
            ],
            "paths": [], "ambiguous": [],
        }
        models = _Models()
        result = answer_from_graph(
            _FakeStore([]), models, SimpleNamespace(user="alice"),
            self.QUESTION, graph_result, self.QUESTION)
        self.assertEqual(result["status"], "answered")
        self.assertIn("FZ20260712203958828502", result["answer"])
        self.assertEqual(len(models.calls), 1)


def _dual_batch_question():
    return "请分别查询批次 B20260706009 和 B20260717006 的物料、库位和在手数量。"


class _BatchScriptedModels(_FakeModels):
    """按批次问题返回正确或对调答案，并记录实际收到的证据。"""

    def __init__(self, swap=False):
        super().__init__()
        self.swap = swap

    def answer(self, question, evidence, user):
        self.answer_calls.append({"question": question, "evidence": evidence})
        ids = [item["id"] for item in evidence]
        correct = {
            "B20260706009": "物料：防水接头（WATER-JOINT）；库位：A-02-08；在手数量：99。",
            "B20260717006": "物料：法兰连接盘（M-LOG-FLANGE）；库位：A-04-01；在手数量：100。",
        }
        if "B20260706009" in question:
            key = "B20260717006" if self.swap else "B20260706009"
        elif "B20260717006" in question:
            key = "B20260706009" if self.swap else "B20260717006"
        else:
            key = None
        body = correct[key] if key else "未知。"
        return {"answer": body + " " + " ".join(f"[{i}]" for i in ids),
                "status": "answered", "citation_ids": ids}


class HybridMultiBatchTest(unittest.TestCase):
    """HybridRAG 双批次逐批次证据、校验与图谱过滤。"""

    def _rows(self):
        return [_row(REAL_P05, document_id="dA", file_name="p05.md"),
                _row(REAL_P06, document_id="dB", file_name="p06.md")]

    def _answer(self, graph=None, rows=None, models=None):
        from rag import answer_from_hybrid
        models = models or _BatchScriptedModels()
        engine = _HybridEngine(rows if rows is not None else self._rows(), models)
        question = _dual_batch_question()
        result = answer_from_hybrid(
            _FakeStore([]), engine, graph, SimpleNamespace(user="alice"),
            "all", None, question, question)
        return result, models

    def test_dual_batch_correct_answer_accepted(self):
        result, models = self._answer()
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.answer_calls), 2)
        for call in models.answer_calls:
            batches = {bid for item in call["evidence"]
                       for bid in (item.get("batch_ids") or [])}
            self.assertEqual(len(batches), 1, call["question"])
        self.assertTrue(any(c.get("batchIds") == ["B20260706009"]
                            for c in result["citations"]))
        self.assertTrue(any(c.get("batchIds") == ["B20260717006"]
                            for c in result["citations"]))
        self.assertIn("防水接头", result["answer"])
        self.assertIn("法兰连接盘", result["answer"])

    def test_dual_batch_swapped_values_rejected(self):
        result, _models = self._answer(models=_BatchScriptedModels(swap=True))
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_dual_batch_without_graph_uses_vector_evidence(self):
        result, models = self._answer(graph=None)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["retrievalStatus"], "partial")
        for call in models.answer_calls:
            for item in call["evidence"]:
                self.assertTrue(item["title"].startswith("[批次 "), item["title"])
                self.assertTrue(item["batch_ids"])

    def test_dual_batch_graph_records_filtered_by_batch(self):
        graph = FakeGraph({"relations": [
            _relation("B20260706009", "属于物料", "WATER-JOINT",
                      [_source("c1", "d1", excerpt=REAL_P05)], "f1"),
            _relation("B20260717006", "属于物料", "M-LOG-FLANGE",
                      [_source("c2", "d2", excerpt=REAL_P06)], "f2"),
            _relation("B20260708012", "冻结数量", "冻结数量 0",
                      [_source("c3", "d3", excerpt="批次 B20260708012 冻结数量 0")], "f3"),
        ], "paths": [], "ambiguous": []})
        result, models = self._answer(graph=graph)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.answer_calls), 2)
        for call in models.answer_calls:
            joined = "\n".join(item["title"] + item["text"] for item in call["evidence"])
            self.assertNotIn("B20260708012", joined)
            self.assertTrue(call["evidence"][0]["title"].startswith("[批次 "))

    def test_single_batch_keeps_single_call_without_batch_titles(self):
        question = "批次 B20260706009 的物料和库位是什么？"
        from rag import answer_from_hybrid
        models = _BatchScriptedModels()
        engine = _HybridEngine([_row(REAL_P05, document_id="dA", file_name="p05.md")],
                               models)
        result = answer_from_hybrid(
            _FakeStore([]), engine, None, SimpleNamespace(user="alice"),
            "all", None, question, question)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.answer_calls), 1)
        self.assertFalse(any("batch_ids" in item
                             for item in models.answer_calls[0]["evidence"]))

    def test_plain_question_stays_single_call(self):
        question = "库存有多少？"
        from rag import answer_from_hybrid
        models = _FakeModels()
        engine = _HybridEngine([_row("库存 20 件")], models)
        result = answer_from_hybrid(
            _FakeStore([]), engine, None, SimpleNamespace(user="alice"),
            "all", None, question, question)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(models.answer_calls), 1)
        self.assertFalse(any("batch_ids" in item
                             for item in models.answer_calls[0]["evidence"]))


if __name__ == "__main__":
    unittest.main()
