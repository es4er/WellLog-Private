import codecs
import tempfile
import time
import unittest
from pathlib import Path

from documents import DocumentError, _decode_text, extract_chunks
from models import Settings
from rag import KnowledgeEngine
from storage import Identity, KnowledgeStore

MATERIALS = (Path(__file__).resolve().parent.parent / "materials"
             / "inventory-reference-20261121" / "formats")
LE_FILE = "03A_TXT_生产领料记录_UTF16_LE.txt"
BE_FILE = "03B_TXT_生产领料记录_UTF16_BE.txt"
BUSINESS_IDS = (
    "TXT-PROD-2026-001",
    "PICK20261205001", "WO20261205001", "ISSUE20261205001", "MAT-MOTOR-011",
    "MAT-BOLT-012", "MAT-SEAL-013", "D-03-02", "D-04-01",
)


def _settings(path):
    return Settings("test-key", path, "http://127.0.0.1:1", "test-embedding",
                    "test-chat", "", "", 5, 1024 * 1024)


class FixtureModels:
    """不依赖 Ollama 的确定性向量模型，保证索引入口可离线验证。"""

    def __init__(self, configured):
        self.settings = configured

    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


class TxtDecodeTest(unittest.TestCase):
    def test_real_utf16_le_and_be_keep_business_content(self):
        for name in (LE_FILE, BE_FILE):
            with self.subTest(name=name):
                raw = (MATERIALS / name).read_bytes()
                chunks = extract_chunks(name, raw)
                self.assertEqual(len(chunks), 2)
                self.assertEqual(chunks[0][0], "第 1–30 行")
                self.assertEqual(chunks[1][0], "第 31–45 行")
                body = "\n".join(text for _, text in chunks)
                for token in BUSINESS_IDS:
                    self.assertIn(token, body)
                self.assertNotIn("\ufeff", body)
                self.assertNotIn("\x00", body)

    def test_utf16_bom_decoded_explicitly_by_endianness(self):
        text = "批次 B20261205001 物料 MAT-FL-001"
        for encoding, bom in (("utf-16-le", codecs.BOM_UTF16_LE),
                              ("utf-16-be", codecs.BOM_UTF16_BE)):
            with self.subTest(encoding=encoding):
                self.assertEqual(_decode_text(bom + text.encode(encoding)), text)

    def test_bomless_utf16_is_detected(self):
        text = "WellLog 生产领料记录\n批次 B20261205001\n物料 MAT-SEAL-013\n"
        for encoding in ("utf-16-le", "utf-16-be"):
            with self.subTest(encoding=encoding):
                raw = text.encode(encoding)
                self.assertEqual(_decode_text(raw), text)

    def test_utf8_bom_and_plain_regression(self):
        text = "中文资料 QS-42\n批次 B20261205001"
        self.assertEqual(_decode_text(codecs.BOM_UTF8 + text.encode("utf-8")), text)
        self.assertEqual(_decode_text(text.encode("utf-8")), text)

    def test_gb18030_regression(self):
        text = "生产领料记录 MAT-SEAL-013"
        self.assertEqual(_decode_text(text.encode("gb18030")), text)

    def test_invalid_encoding_still_fails(self):
        with self.assertRaises(DocumentError):
            extract_chunks("bad.txt", b"\x81\x00\xff")


class TxtIndexEntryTest(unittest.TestCase):
    """覆盖实际索引入口 KnowledgeEngine.index -> documents.extract_chunks。"""

    def test_utf16_files_index_to_ready_with_chunks(self):
        with tempfile.TemporaryDirectory() as folder:
            configured = _settings(Path(folder) / "rag.sqlite3")
            store = KnowledgeStore(configured.db_path)
            store.initialize()
            engine = KnowledgeEngine(store, FixtureModels(configured))
            identity = Identity("alice", "write", ())

            for name in (LE_FILE, BE_FILE):
                with self.subTest(name=name):
                    raw = (MATERIALS / name).read_bytes()
                    document = store.submit(identity, None, "personal", name,
                                            "text/plain", raw)
                    job = store.claim(time.time())
                    self.assertIsNotNone(job)
                    self.assertEqual(job["document_id"], document["id"])

                    engine.index(job)

                    current = next(item for item in store.list(identity, "personal")
                                   if item["id"] == document["id"])
                    self.assertEqual(current["status"], "ready")
                    self.assertIsNone(current["error"])

                    rows = store.graph_chunks(document["id"], current["activeVersion"])
                    self.assertEqual(len(rows), 2)
                    joined = "\n".join(row["content"] for row in rows)
                    for token in BUSINESS_IDS:
                        self.assertIn(token, joined)


if __name__ == "__main__":
    unittest.main()
