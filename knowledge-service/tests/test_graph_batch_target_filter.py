"""GraphRAG 单批次目标约束与引用去重定点测试。"""
import re
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks
from knowledge_graph import KnowledgeGraph
from models import pack_vector
from rag import answer_from_graph, answer_from_hybrid
from storage import Identity, KnowledgeStore
from test_graph import MemoryRepository
from test_graph_b3 import FakeEngine, sqlite_vector_row

QUESTION = ("请查询批次 B20261205001 的物料信息和冻结情况，包括对应物料、冻结原因、"
            "冻结数量及冻结记录编号，并结合入库与质检记录说明该批次的业务关联关系。")


class CiteAllModels:
    class _S:
        mode = "local"

    settings = _S()

    def answer(self, question, evidence, user):
        ids = [item["id"] for item in evidence]
        text = ("批次 B20261205001 的物料为 MAT-FL-001（不锈钢法兰连接盘），"
                "库位 A-04-01，冻结原因质检不合格，冻结数量 20 件，"
                "冻结记录 FZ202612050001，入库单 INBOUND20261205001。")
        text += "".join(f"[{item}]" for item in ids)
        return {"answer": text, "status": "answered", "citation_ids": ids}

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


class CommaCitationModels(CiteAllModels):
    def answer(self, question, evidence, user):
        ids = [item["id"] for item in evidence]
        text = ("批次 B20261205001 的物料为 MAT-FL-001（不锈钢法兰连接盘），"
                "库位 A-04-01，冻结原因质检不合格，冻结数量 20 件，"
                "冻结记录 FZ202612050001，入库单 INBOUND20261205001。")
        text += "".join(f"[{item}]" for item in ids)
        text += "[" + ", ".join(ids) + "]"
        return {"answer": text, "status": "answered", "citation_ids": ids}


class RecordingModels(CiteAllModels):
    def __init__(self):
        self.calls = []

    def answer(self, question, evidence, user):
        self.calls.append((question, evidence))
        return super().answer(question, evidence, user)


class BatchTargetFilterTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("alice", "write", ())
        self.repository = MemoryRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)

        self.docx = self.publish("a.docx", "a.docx", [
            ("表格2",
             "批次=B20261205001\n物料=MAT-FL-001\n库位=A-04-01\n"
             "在手数量=100 件\n可用数量=80 件\n冻结数量=20 件\n"
             "冻结原因=质检不合格\n冻结记录=FZ202612050001\n"
             "业务单据=INBOUND20261205001"),
            ("表格3 第4行", "批次=B20261205001\n业务单据=PDF-IN-2026-001\n状态=已冻结"),
        ])
        self.pdf = self.publish("b.pdf", "b.pdf", [
            ("第 2 页",
             "批次编号  │  B20261205001\n物料名称  │  不锈钢法兰连接盘\n"
             "物料编码  │  MAT-FL-001\n库位  │  A-04-01\n"
             "冻结记录编号  │  FZ202612050001"),
        ])
        self.other = self.publish("c.md", "c.md", [
            ("第 1 行", "批次=B20261205002\n物料=MAT-FL-001"),
            ("第 2 行", "批次=B20261205003\n物料=MAT-FL-001"),
        ])
        self.graph.sync_once()

    def publish(self, name, media_name, chunks):
        raw = "\n\n".join(text for _, text in chunks).encode("utf-8")
        document = self.store.submit(self.identity, None, "personal", name,
                                     "text/markdown", raw, None)
        job = self.store.claim(time.time())
        self.store.publish(job, "test-embedding",
                           [(location, text, pack_vector((1.0, 0.0)))
                            for location, text in chunks])
        return document

    def test_single_batch_query_does_not_traverse_other_batches(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        self.assertGreater(result["stats"]["paths"], 0)
        names = {item["subjectName"] for item in result["relations"]}
        names |= {item["objectName"] for item in result["relations"]}
        self.assertNotIn("B20261205002", names)
        self.assertNotIn("B20261205003", names)
        triples = {(item["subjectName"], item["predicate"], item["objectName"])
                   for item in result["relations"]}
        self.assertIn(("B20261205001", "属于物料", "MAT-FL-001"), triples)
        self.assertIn(("B20261205001", "存放于", "A-04-01"), triples)
        self.assertIn(("B20261205001", "冻结数量", "冻结数量 20 件"), triples)
        self.assertIn(("B20261205001", "冻结原因", "质检不合格"), triples)
        self.assertIn(("B20261205001", "冻结记录", "FZ202612050001"), triples)
        self.assertIn(("B20261205001", "业务单据", "PDF-IN-2026-001"), triples)

    def test_pdf_in_is_document_not_batch(self):
        result = self.graph.query(self.identity, "personal", None, "PDF-IN-2026-001", hops=2)
        self.assertTrue(result["entities"])
        self.assertEqual({item["kind"] for item in result["entities"]}, {"单据"})
        self.assertNotIn("B20261205001", {item["name"] for item in result["entities"]})

    def test_real_relations_from_docx_and_pdf_are_merged(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        document_ids = {source["documentId"] for source in result["sources"]}
        self.assertIn(self.docx["id"], document_ids)
        self.assertIn(self.pdf["id"], document_ids)

    def test_citations_dedupe_by_source_but_keep_distinct_sources(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        answer = answer_from_graph(self.store, CiteAllModels(), self.identity, QUESTION, result,
                                   contextualized_question=QUESTION)
        self.assertEqual(answer["status"], "answered")
        inline_ids = set(re.findall(r"\[(S[1-9][0-9]*)\]", answer["answer"]))
        self.assertTrue(inline_ids)
        citations = answer["citations"]
        self.assertTrue(inline_ids <= {item["id"] for item in citations})
        source_keys = {(item["documentId"], item["version"],
                        (item["sources"] or [{}])[0].get("id")) for item in citations}
        self.assertEqual(len(source_keys), len(citations))
        self.assertLess(len(citations), len(result["relations"]))
        self.assertTrue(any(len(item.get("relatedRelations") or []) > 1 for item in citations))
        all_source_docs = {source.get("documentId")
                           for item in citations for source in (item.get("sources") or [])}
        self.assertIn(self.docx["id"], all_source_docs)
        self.assertIn(self.pdf["id"], all_source_docs)

    def test_comma_citation_list_becomes_clickable_markers(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        answer = answer_from_graph(self.store, CommaCitationModels(), self.identity,
                                   QUESTION, result, contextualized_question=QUESTION)
        self.assertEqual(answer["status"], "answered")
        self.assertNotIn("[S1,", answer["answer"])
        inline_ids = set(re.findall(r"\[(S[1-9][0-9]*)\]", answer["answer"]))
        self.assertTrue(inline_ids)
        self.assertTrue(inline_ids <= {item["id"] for item in answer["citations"]})
        self.assertLess(len(answer["citations"]), len(result["relations"]))

    def test_hybrid_single_batch_keeps_other_batches_out_of_context(self):
        models = RecordingModels()
        target_row = sqlite_vector_row(
            document_id=self.docx["id"], file_name="a.docx",
            content="批次=B20261205001\n物料=MAT-FL-001\n冻结数量=20 件")
        adjacent_row = sqlite_vector_row(
            document_id=self.other["id"], file_name="c.md",
            content="批次=B20261205002\n物料=MAT-FL-001\n批次=B20261205003\n物料=MAT-FL-001")
        engine = FakeEngine(results=[target_row, adjacent_row], models=models)
        answer = answer_from_hybrid(self.store, engine, self.graph, self.identity,
                                    "personal", None, QUESTION, QUESTION)
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["retrievalDetails"]["graph"]["status"], "success")
        evidence_text = "\n".join(item["text"] for _, evidence in models.calls
                                  for item in evidence)
        for other in ("B20261205002", "B20261205003", "B20261205004"):
            self.assertNotIn(other, evidence_text)
        citation_docs = {item["documentId"] for item in answer["citations"]}
        self.assertNotIn(self.other["id"], citation_docs)
        self.assertTrue(answer["graphRefs"]["paths"])

    def test_multi_batch_question_still_allows_both_batches(self):
        question = "请对比批次 B20261205001 和 B20261205002 的物料与库位。"
        result = self.graph.query(self.identity, "personal", None, question, hops=2)
        names = {item["subjectName"] for item in result["relations"]}
        self.assertIn("B20261205001", names)
        self.assertIn("B20261205002", names)

    def test_graph_refs_follow_query_relations(self):
        result = self.graph.query(self.identity, "personal", None, QUESTION, hops=2)
        answer = answer_from_graph(self.store, CiteAllModels(), self.identity, QUESTION, result,
                                   contextualized_question=QUESTION)
        query_fact_ids = {item["factId"] for item in result["relations"]}
        ref_fact_ids = {fact_id for path in answer["graphRefs"]["paths"]
                        for fact_id in path.get("factIds") or []}
        self.assertTrue(ref_fact_ids)
        self.assertTrue(ref_fact_ids <= query_fact_ids)


if __name__ == "__main__":
    unittest.main()
