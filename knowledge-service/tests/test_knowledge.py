import io
import json
import socket
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from urllib import error, request
from urllib.parse import unquote

import uvicorn
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from documents import DocumentError, extract_chunks
from main import create_app
from models import Models, Settings, pack_vector, verified_response
from storage import Identity, KnowledgeStore


KEY = "test-private-knowledge-sidecar-key-123"


def settings(path, dify=False):
    return Settings(KEY, path, "http://127.0.0.1:1", "test-embedding", "test-chat",
                    "http://127.0.0.1:2/v1" if dify else "", "test-api-key" if dify else "", 5, 1024 * 1024)


def docx(contents):
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        archive.writestr("word/document.xml",
                         '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                         f'<w:body><w:p><w:r><w:t>{contents}</w:t></w:r></w:p></w:body></w:document>')
    return result.getvalue()


def pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=200)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    text = DecodedStreamObject()
    text.set_data(b"BT /F1 12 Tf 30 100 Td (Serial QS-42) Tj ET")
    page[NameObject("/Contents")] = text
    result = io.BytesIO()
    writer.write(result)
    return result.getvalue()


class FixtureModels:
    def __init__(self, configured):
        self.settings = configured
        self.updating = threading.Event()
        self.release = threading.Event()
        self.last_evidence = []

    def embed(self, texts):
        if any("等待发布" in text for text in texts):
            self.updating.set()
            if not self.release.wait(timeout=5):
                raise RuntimeError("Fixture timed out waiting to publish.")
        return [(1.0, 0.0) if "QS-42" in text else (0.0, 1.0) for text in texts]

    def answer(self, question, evidence, user):
        self.last_evidence = evidence
        return {"answer": "查到资料记录 [S1]", "status": "answered", "citation_ids": ["S1"]}


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        configured = settings(Path(self.root.name) / "rag.sqlite3")
        self.models = FixtureModels(configured)
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.addCleanup(self.listener.close)
        self.url = "http://127.0.0.1:" + str(self.listener.getsockname()[1])
        app = create_app(configured, self.models)
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False, ws="none"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.listener]}, daemon=True)
        self.thread.start()
        self.addCleanup(self.shutdown)
        self.wait_for(lambda: self.server.started)

    def shutdown(self):
        self.models.release.set()
        self.server.should_exit = True
        self.thread.join(5)

    @staticmethod
    def wait_for(operation):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            value = operation()
            if value:
                return value
            time.sleep(0.025)
        raise AssertionError("Expected condition was not reached")

    def api(self, method, path, data=None, content_type="application/json", user="alice", access="none", key=KEY):
        headers = {"X-Knowledge-Key": key, "X-Knowledge-User": user, "X-Knowledge-System-Access": access}
        if data is not None:
            headers["Content-Type"] = content_type
            if isinstance(data, dict):
                data = json.dumps(data).encode()
        req = request.Request(self.url + path, method=method, data=data, headers=headers)
        try:
            response = request.urlopen(req, timeout=10)
        except error.HTTPError as cause:
            response = cause
        with response:
            raw = response.read()
            value = json.loads(raw) if response.headers.get("Content-Type") == "application/json" else raw
            return response.status, value, response.headers

    def upload(self, filename, contents, library="personal", document_id=None, **kwargs):
        boundary = "welllog-fixture"
        form = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n'
        ).encode() + contents
        if document_id is None:
            form += f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="library"\r\n\r\n{library}'.encode()
        form += f"\r\n--{boundary}--\r\n".encode()
        return self.api("PUT" if document_id else "POST",
                        f"/documents/{document_id}" if document_id else "/documents",
                        form, f"multipart/form-data; boundary={boundary}", **kwargs)

    def document_status(self, document_id, wanted):
        documents = self.api("GET", "/documents")[1]
        return next((doc for doc in documents if doc["id"] == document_id and doc["status"] == wanted), None)

    def test_documents_index_replacement_citations_and_permissions(self):
        self.assertEqual(self.api("GET", "/documents", key="bad")[0], 401)
        self.assertEqual(self.api("GET", "/documents?library=system")[0], 403)
        self.assertEqual(self.upload("system.md", b"Policy", "system", access="read")[0], 403)
        code, system_doc, _ = self.upload("system.md", b"Policy", "system", user="admin", access="write")
        self.assertEqual(code, 202)
        self.assertEqual(self.api("GET", "/documents?library=system", user="bob", access="read")[1][0]["id"],
                         system_doc["id"])
        self.assertEqual(self.api("DELETE", f"/documents/{system_doc['id']}", user="bob", access="read")[0], 403)

        old = "# 备件\n备件 QS-42 的保质期为六个月。".encode()
        code, doc, _ = self.upload("备件手册.md", old)
        self.assertEqual(code, 202)
        doc_id = doc["id"]
        self.assertEqual(self.wait_for(lambda: self.document_status(doc_id, "ready"))["activeVersion"], 1)
        self.assertEqual(self.api("GET", "/documents", user="bob", access="write")[1], [
            document for document in self.api("GET", "/documents?library=system", user="bob", access="read")[1]
        ])
        self.assertEqual(self.api("GET", f"/documents/{doc_id}/download", user="bob", access="write")[0], 404)
        self.assertEqual(self.api("POST", "/chat", {"question": "QS-42", "library": "personal"}, user="bob")[1]["status"],
                         "insufficient_evidence")
        question = {"question": "QS-42 的保质期？", "library": "personal"}
        answer = self.api("POST", "/chat", question)[1]
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["citations"][0]["version"], 1)
        self.assertIn("备件", answer["citations"][0]["location"])
        self.assertEqual(len(self.models.last_evidence), 1)
        code, raw, headers = self.api("GET", f"/documents/{doc_id}/download?version=1")
        self.assertEqual((code, raw), (200, old))
        self.assertIn("备件手册.md", unquote(headers["Content-Disposition"]))

        code, update, _ = self.upload("备件手册.md", b"QS-42 " + "等待发布 新版保质期为九个月。".encode(), document_id=doc_id)
        self.assertEqual((code, update["latestVersion"], update["activeVersion"]), (202, 2, 1))
        self.assertTrue(self.models.updating.wait(5))
        self.assertEqual(self.api("POST", "/chat", question)[1]["citations"][0]["version"], 1)
        self.models.release.set()
        self.assertEqual(self.wait_for(lambda: self.document_status(doc_id, "ready"))["activeVersion"], 2)
        self.assertEqual(self.api("POST", "/chat", question)[1]["citations"][0]["version"], 2)
        self.assertEqual(self.api("GET", f"/documents/{doc_id}/download?version=1")[0], 404)

        self.assertEqual(self.upload("broken.pdf", b"%PDF-1.7\ncorrupt", document_id=doc_id)[0], 202)
        self.assertEqual(self.wait_for(lambda: self.document_status(doc_id, "failed"))["activeVersion"], 2)
        self.assertEqual(self.api("POST", "/chat", question)[1]["citations"][0]["version"], 2)
        self.assertEqual(self.api("POST", f"/documents/{doc_id}/retry")[0], 202)
        self.wait_for(lambda: self.document_status(doc_id, "failed"))
        self.assertEqual(self.api("DELETE", f"/documents/{doc_id}")[0], 204)
        self.assertEqual(self.api("GET", f"/documents/{doc_id}/download")[0], 404)
        self.assertEqual(self.api("POST", "/chat", question)[1]["status"], "insufficient_evidence")


class ParserAndWorkflowTest(unittest.TestCase):
    def test_four_file_types_and_empty_rejection(self):
        fixtures = [
            ("fixture.docx", docx("QS-42"), "第 1–1 段"),
            ("fixture.pdf", pdf(), "第 1 页"),
            ("fixture.txt", "QS-42 保质期".encode("gb18030"), "第 1 行"),
            ("fixture.md", "# 仓储规范\nQS-42".encode(), "仓储规范 · 第 1–2 行"),
        ]
        for filename, content, location in fixtures:
            with self.subTest(filename=filename):
                chunks = extract_chunks(filename, content)
                self.assertEqual(chunks[0][0], location)
                self.assertIn("QS-42", chunks[0][1])
        with self.assertRaises(DocumentError):
            extract_chunks("empty.txt", b"\n ")

    def test_stale_index_completion_cannot_publish_after_replace_or_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / "rag.sqlite3")
            store.initialize()
            identity = Identity("alice", "none")
            doc = store.submit(identity, None, "personal", "first.txt", "text/plain", b"old")
            first = store.claim(time.time())
            store.submit(identity, doc["id"], None, "next.txt", "text/plain", b"new")
            store.publish(first, "model", [("line 1", "stale", b"vector")])
            self.assertIsNone(store.list(identity, "all")[0]["activeVersion"])
            next_job = store.claim(time.time())
            store.delete(identity, doc["id"])
            store.publish(next_job, "model", [("line 1", "new", b"vector")])
            self.assertEqual(store.list(identity, "all"), [])

    def test_vector_sql_respects_ownership_model_and_dimensions(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KnowledgeStore(Path(folder) / "rag.sqlite3")
            store.initialize()
            alice = Identity("alice", "none")
            bob = Identity("bob", "none")
            for owner, name, model, vector in (
                (alice, "visible.txt", "current", (1.0, 0.0)),
                (alice, "other-dimension.txt", "current", (1.0,)),
                (alice, "old-model.txt", "old", (1.0, 0.0)),
                (bob, "private.txt", "current", (1.0, 0.0)),
            ):
                store.submit(owner, None, "personal", name, "text/plain", b"test")
                job = store.claim(time.time())
                store.publish(job, model, [("line 1", "test", pack_vector(vector))])
            visible = list(store.candidates(alice, "all", "current", pack_vector((1.0, 0.0))))
            self.assertEqual([(row["file_name"], row["distance"]) for row in visible], [("visible.txt", 0.0)])

    def test_local_model_status_uses_the_answer_and_verified_citations(self):
        client = Models(settings(Path("unused")))

        def request_model(url, body):
            self.assertTrue(url.endswith("/api/chat"))
            self.assertEqual(set(body["format"]["required"]), {"answer", "citation_ids"})
            return {"message": {"content": json.dumps({
                "status": "needs_clarification",
                "answer": "温度为 18 至 22 摄氏度。",
                "citation_ids": ["S1"],
            })}}

        client.post = request_model
        result = client.answer("Z-07 的温度要求是什么？", [{"id": "S1", "text": "18 至 22 摄氏度"}], "alice")
        self.assertEqual(verified_response(result, {"S1"}),
                         ("温度为 18 至 22 摄氏度。 [S1]", "answered", ["S1"]))
        self.assertEqual(verified_response(result, {"S2"})[1:], ("insufficient_evidence", []))

    def test_dify_contract_and_invalid_citations(self):
        client = Models(settings(Path("unused"), dify=True))
        captured = {}

        def request_workflow(url, body, key):
            captured.update(url=url, body=body, key=key)
            return {"data": {"status": "succeeded", "outputs": {
                "status": "answered", "answer": "需盘点 [S1]", "citation_ids_json": '["S1"]',
            }}}

        client.post = request_workflow
        result = client.answer("盘点流程", [{"id": "S1", "text": "台账"}], "alice")
        self.assertTrue(captured["url"].endswith("/v1/workflows/run"))
        self.assertEqual(captured["body"]["response_mode"], "blocking")
        self.assertEqual(captured["body"]["inputs"]["question"], "盘点流程")
        self.assertNotEqual(captured["body"]["user"], "alice")
        self.assertEqual(json.loads(captured["body"]["inputs"]["evidence_json"])[0]["id"], "S1")
        self.assertEqual(verified_response(result, {"S1"})[1:], ("answered", ["S1"]))
        forged = dict(result, answer="伪造 [S2]", citation_ids=["S2"])
        self.assertEqual(verified_response(forged, {"S1"})[1:], ("insufficient_evidence", []))


if __name__ == "__main__":
    unittest.main()
