"""单批次 VectorRAG 证据补全与稳定性定点测试。"""
import tempfile
import time
import unittest
from pathlib import Path

from documents import extract_chunks, split_blocks
from models import Settings
from pypdf import PdfReader
from rag import KnowledgeEngine
from storage import Identity, KnowledgeStore
from test_graph_b3 import sqlite_vector_row

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
DOCX = "01_DOCX_库存批次与冻结记录_modified.docx"
PDF = "02_PDF_入库与质检业务记录_regen.pdf"
QUESTION = ("批次 B20261205001 关联的入库单有哪些？该批次的冻结数量、冻结原因、"
            "冻结记录和当前状态是什么？请标注来源。")
ANSWER = ("批次 B20261205001 关联入库单 INBOUND20261205001 和 PDF-IN-2026-001；"
          "冻结数量 20 件；冻结原因质检不合格；冻结记录 FZ202612050001；"
          "当前状态已冻结。")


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
        ids = [item["id"] for item in evidence]
        text = ANSWER + "".join(f"[{item}]" for item in ids)
        return {"answer": text, "status": "answered", "citation_ids": ids}


class PartialModels(Models):
    def answer(self, question, evidence, user="tester"):
        self.calls.append((question, evidence))
        ids = [item["id"] for item in evidence]
        text = ("批次 B20261205001 关联入库单 INBOUND20261205001；冻结数量 20 件；"
                "冻结原因质检不合格；冻结记录 FZ202612050001；当前状态已冻结。")
        text += "".join(f"[{item}]" for item in ids)
        return {"answer": text, "status": "answered", "citation_ids": ids}


class SingleBatchEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.identity = Identity("alice", "write", ())
        self.models = Models()
        self.engine = KnowledgeEngine(self.store, self.models)

        self.docx_id = self.publish(
            DOCX, "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            (MATERIALS / DOCX).read_bytes(),
            extract_chunks(DOCX, (MATERIALS / DOCX).read_bytes()))
        reader = PdfReader(str(MATERIALS / PDF))
        pdf_chunks = []
        for index, page in enumerate(reader.pages, 1):
            text = page.extract_text() or ""
            if text.strip():
                pdf_chunks.extend(split_blocks([(f"第 {index} 页", text)]))
        self.pdf_id = self.publish(PDF, "application/pdf",
                                   (MATERIALS / PDF).read_bytes(), pdf_chunks)

    def publish(self, name, media_type, raw, chunks):
        document = self.store.submit(self.identity, None, "personal", name,
                                     media_type, raw, None)
        job = self.store.claim(time.time())
        self.store.publish(job, "test-embedding",
                           [(location, text, __import__("models").pack_vector((1.0, 0.0)))
                            for location, text in chunks])
        return document["id"]

    def test_target_batch_chunks_are_completed_even_if_topk_misses_them(self):
        # 模拟向量检索只返回 DOCX 的一条 chunk，缺少 PDF 状态/入库单。
        docx_row = sqlite_vector_row(
            document_id=self.docx_id, file_name=DOCX,
            content="批次编号  │  B20261205001\n物料名称  │  不锈钢法兰连接盘")
        original_search = self.engine.search
        self.engine.search = lambda *args, **kwargs: [docx_row]
        try:
            result = self.engine.chat(self.identity, "personal", QUESTION, [], None, "vector")
        finally:
            self.engine.search = original_search

        self.assertEqual(result["status"], "answered", result.get("unknownFields"))
        self.assertEqual(len(self.models.calls), 1)
        batch_question = self.models.calls[0][0]
        self.assertIn("INBOUND20261205001", batch_question)
        self.assertIn("PDF-IN-2026-001", batch_question)
        evidence_text = "\n".join(item["text"] for item in self.models.calls[0][1])
        for token in ("INBOUND20261205001", "PDF-IN-2026-001", "已冻结",
                      "冻结数量", "20 件", "FZ202612050001"):
            self.assertIn(token, evidence_text)
        self.assertNotIn("B20261205002", evidence_text)
        self.assertNotIn("B20261205003", evidence_text)

    def test_both_inbound_documents_must_be_kept_separately(self):
        self.models = PartialModels()
        self.engine = KnowledgeEngine(self.store, self.models)
        result = self.engine.chat(self.identity, "personal", QUESTION, [], None, "vector")
        # 证据中有 INBOUND20261205001 和 PDF-IN-2026-001，回答只保留前者 -> 不足
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertGreaterEqual(len(self.models.calls), 1)

    def test_same_question_gets_deterministic_complete_evidence(self):
        result = self.engine.chat(self.identity, "personal", QUESTION, [], None, "vector")
        self.assertEqual(result["status"], "answered")
        evidence_text = "\n".join(item["text"] for item in self.models.calls[-1][1])
        self.assertIn("PDF-IN-2026-001", evidence_text)
        self.assertIn("已冻结", evidence_text)


if __name__ == "__main__":
    unittest.main()
