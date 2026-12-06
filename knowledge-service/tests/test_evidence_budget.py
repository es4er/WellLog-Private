"""证据预算回归测试：GraphRAG 总预算与 HybridRAG 单条压缩。

不调用真实模型、数据库或 HTTP 服务；仅验证 evidence 组装与预算约束。
"""
import unittest
from types import SimpleNamespace

from rag import (
    GRAPH_EVIDENCE_BUDGET,
    HYBRID_EVIDENCE_BUDGET,
    _hybrid_model_evidence,
    _hybrid_response,
    answer_from_graph,
    graph_records_from_query,
    rrf_fuse,
    vector_records_from_search,
)
from storage import Identity


class FakeModels:
    def __init__(self):
        self.settings = SimpleNamespace(mode="local")
        self.last_evidence = []

    def answer(self, question, evidence, user):
        self.last_evidence = evidence
        ids = [item["id"] for item in evidence]
        return {"answer": "答案 " + " ".join(f"[{sid}]" for sid in ids),
                "status": "answered", "citation_ids": ids}


class FakeStore:
    def all_still_active(self, identity, versions):
        return True


def _relation(index, source_count=4, excerpt_size=800):
    sources = [{
        "id": f"s{index}-{j}", "documentId": f"d{index}-{j}",
        "fileName": f"f{index}-{j}.md", "version": 1,
        "location": f"loc{j}", "excerpt": "原文" * (excerpt_size // 2),
    } for j in range(source_count)]
    return {
        "factId": f"fact{index}", "factIds": [f"fact{index}"],
        "subjectId": "e:subject", "subjectName": f"主体{index}",
        "predicate": "关联", "objectId": "e:object", "objectName": f"客体{index}",
        "fromNode": "e:subject", "toNode": "e:object",
        "sourceIds": [src["id"] for src in sources], "sources": sources,
    }


def _graph_result(relations):
    return {"status": "ready", "relations": relations, "paths": [],
            "sources": [], "ambiguous": [], "entities": []}


def _evidence_cost(evidence):
    return sum(len(item["title"]) + len(item["locator"]) + len(item["text"])
               for item in evidence)


class GraphBudgetTest(unittest.TestCase):
    def setUp(self):
        self.models = FakeModels()
        self.identity = Identity("tester", "read", ("INVENTORY",))

    def run_answer(self, relations):
        return answer_from_graph(FakeStore(), self.models, self.identity,
                                 "物料是什么？", _graph_result(relations))

    def test_normal_evidence_fully_preserved(self):
        result = self.run_answer([_relation(1, source_count=2, excerpt_size=40)])
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["citations"]), 1)
        self.assertEqual(len(result["citations"][0]["sources"]), 2)
        self.assertLessEqual(_evidence_cost(self.models.last_evidence), GRAPH_EVIDENCE_BUDGET)

    def test_many_relations_share_budget(self):
        relations = [_relation(i) for i in range(1, 17)]
        result = self.run_answer(relations)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["citations"]), 16)
        self.assertLessEqual(_evidence_cost(self.models.last_evidence), GRAPH_EVIDENCE_BUDGET)
        # 每条关系至少保留一个真实来源。
        for citation in result["citations"]:
            self.assertGreaterEqual(len(citation["sources"]), 1)
            self.assertTrue(citation["sources"][0]["documentId"])

    def test_relation_with_many_sources_is_not_dropped(self):
        result = self.run_answer([_relation(1, source_count=8)])
        self.assertEqual(result["status"], "answered")
        self.assertEqual(len(result["citations"]), 1)
        citation = result["citations"][0]
        self.assertEqual(len(citation["sources"]), 4)
        self.assertTrue(any("省略" in item["text"] for item in self.models.last_evidence))
        self.assertLessEqual(_evidence_cost(self.models.last_evidence), GRAPH_EVIDENCE_BUDGET)

    def test_truncated_excerpt_marks_omission(self):
        result = self.run_answer([_relation(1, source_count=1, excerpt_size=2000)])
        self.assertEqual(result["status"], "answered")
        self.assertTrue(any("…" in item["text"] for item in self.models.last_evidence))

    def test_invalid_relation_is_excluded(self):
        invalid = _relation(1)
        invalid["sources"] = []
        invalid["sourceIds"] = []
        result = self.run_answer([invalid])
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citations"], [])


class HybridBudgetTest(unittest.TestCase):
    def test_vector_and_graph_evidence_both_kept(self):
        vector = vector_records_from_search([
            (0.9, {"document_id": "d1", "version": 1, "location": "L1",
                   "content": "库存 20 件", "file_name": "a.md", "distance": 0.1}),
        ])
        graph = graph_records_from_query(_graph_result([_relation(1, source_count=1, excerpt_size=40)]))
        fused = rrf_fuse(vector, graph)
        evidence, rows, omitted = _hybrid_model_evidence(fused)
        self.assertEqual(len(evidence), 2)
        self.assertEqual({rows[sid]["record"]["sourceType"] for sid in rows}, {"vector", "graph"})
        self.assertLessEqual(_evidence_cost(evidence), HYBRID_EVIDENCE_BUDGET)
        self.assertEqual(omitted, 0)

    def test_large_graph_record_is_compressed_not_dropped(self):
        graph = graph_records_from_query(_graph_result([_relation(1, source_count=8)]))
        evidence, rows, omitted = _hybrid_model_evidence(graph)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(omitted, 0)
        self.assertLessEqual(_evidence_cost(evidence), HYBRID_EVIDENCE_BUDGET)
        record = rows["S1"]["record"]
        self.assertEqual(len(record["sources"]), 4)
        self.assertEqual(len(record["allSources"]), 8)
        self.assertTrue(any("省略" in item["text"] for item in evidence))

    def test_multi_source_identities_are_preserved(self):
        graph = graph_records_from_query(_graph_result([_relation(1, source_count=4)]))
        evidence, rows, _omitted = _hybrid_model_evidence(graph)
        self.assertEqual(len(rows["S1"]["record"]["sources"]), 4)
        self.assertEqual(len({src["id"] for src in rows["S1"]["record"]["sources"]}), 4)
        self.assertTrue(all(f"[来源{i} " in evidence[0]["text"] for i in range(1, 5)))

    def test_rrf_order_semantics_unchanged(self):
        vector = vector_records_from_search([
            (0.9, {"document_id": "d1", "version": 1, "location": "L1",
                   "content": "内容一", "file_name": "a.md", "distance": 0.1}),
            (0.8, {"document_id": "d2", "version": 1, "location": "L2",
                   "content": "内容二", "file_name": "b.md", "distance": 0.2}),
        ])
        graph = graph_records_from_query(_graph_result([_relation(1, source_count=1, excerpt_size=40)]))
        fused = rrf_fuse(vector, graph)
        self.assertEqual(fused[0]["sourceType"], "graph")
        self.assertEqual(len(fused), 3)
        # 去重键仍含 sourceType，Vector 与 Graph 不会合并。
        self.assertEqual(len({(r["sourceType"], r["dedupKey"]) for r in fused}), 3)

    def test_rows_only_contain_evidence_in_context(self):
        graph = graph_records_from_query(_graph_result([_relation(i) for i in range(1, 9)]))
        evidence, rows, _omitted = _hybrid_model_evidence(graph)
        self.assertEqual(set(rows), {item["id"] for item in evidence})
        self.assertLessEqual(_evidence_cost(evidence), HYBRID_EVIDENCE_BUDGET)

    def test_retrieval_status_semantics_unchanged(self):
        details = {"vector": {"status": "success"}, "graph": {"status": "no_evidence"}}
        response = _hybrid_response("answered", "local", details=details,
                                    retrieval_status="complete")
        self.assertEqual(response["retrievalStatus"], "complete")
        self.assertEqual(response["retrievalDetails"], details)
        self.assertEqual(response["status"], "answered")


if __name__ == "__main__":
    unittest.main()
