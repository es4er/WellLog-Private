"""Versioned graph strategies and recovery, with temporary SQLite and fake Neo4j."""
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from documents import extract_chunks
from graph_extract import extract_graph
from knowledge_graph import KnowledgeGraph
from main import create_app
from models import Settings, pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore, SCHEMA
from test_graph import MemoryRepository


class FailingManifestRepository(MemoryRepository):
    unavailable = False

    def manifest(self):
        if self.unavailable:
            raise ConnectionError("synthetic-private-connection-detail")
        return super().manifest()


class VersionStrategyTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "knowledge.sqlite3"
        self.store = KnowledgeStore(self.path)
        self.store.initialize()
        self.owner = Identity("alice", "none")
        self.repository = FailingManifestRepository()
        self.graph = KnowledgeGraph(self.store, self.repository)

    def submit(self, strategy, document_id=None, material="MAT-OLD-001"):
        raw = f"批次 B20261218001 对应物料 {material}。".encode()
        return self.store.submit(self.owner, document_id, "personal" if document_id is None else None,
                                 "material.md", "text/markdown", raw, build_strategy=strategy)

    def publish(self):
        job = self.store.claim(time.time())
        self.assertIsNotNone(job)
        chunks = extract_chunks(job["file_name"], job["original"])
        self.store.publish(job, "test", [(location, text, pack_vector((1.0, 0.0)))
                                          for location, text in chunks])

    def latest(self):
        return self.store.list(self.owner, "personal")[0]

    def test_pending_and_failed_vector_only_replacement_keep_active_graph(self):
        original = self.submit("rag_graph")
        key = original["id"]
        self.publish()
        self.graph.sync_once()
        signature = self.repository.manifest()[key]

        replacement = self.submit("rag", key, "MAT-NEW-002")
        self.assertEqual((replacement["buildStrategy"], replacement["graphStatus"]), ("rag", "disabled"))
        self.assertEqual((replacement["activeVersion"], replacement["latestVersion"]), (1, 2))
        self.assertEqual([(d["id"], d["version"]) for d in self.store.graph_manifest()], [(key, 1)])
        self.graph.sync_once()
        self.assertEqual(self.repository.manifest()[key], signature)

        job = self.store.claim(time.time())
        self.store.fail(job, "synthetic vector failure")
        self.graph.sync_once()
        self.assertEqual(self.latest()["status"], "failed")
        self.assertEqual(self.latest()["activeVersion"], 1)
        self.assertEqual(self.repository.manifest()[key], signature)
        visible = self.graph.view(self.owner, "personal", None, "", None, 100)
        self.assertTrue(any(node["label"] == "MAT-OLD-001" for node in visible["nodes"]))
        self.assertFalse(any(node["label"] == "MAT-NEW-002" for node in visible["nodes"]))
        self.assertEqual(self.graph.view(Identity("bob", "none"), "personal", None, "", None, 100)["nodes"], [])
        with self.assertRaises(KnowledgeError) as denied:
            self.graph.view(Identity("bob", "none"), "personal", None, "", key, 100)
        self.assertEqual(denied.exception.status, 404)

    def test_successful_vector_only_replacement_removes_old_graph_after_publish(self):
        key = self.submit("rag_graph")["id"]
        self.publish()
        self.graph.sync_once()
        self.assertIn(key, self.repository.projections)
        self.submit("rag", key, "MAT-NEW-002")
        self.graph.sync_once()
        self.assertIn(key, self.repository.projections)
        self.publish()
        self.assertEqual(self.store.graph_manifest(), [])
        self.graph.sync_once()
        self.assertNotIn(key, self.repository.projections)
        self.assertEqual((self.latest()["activeVersion"], self.latest()["buildStrategy"],
                          self.latest()["graphStatus"]), (2, "rag", "disabled"))

    def test_graph_replacement_does_not_project_vector_only_active_version(self):
        key = self.submit("rag")["id"]
        self.publish()
        self.graph.sync_once()
        self.submit("rag_graph", key, "MAT-NEW-002")
        self.assertEqual(self.latest()["buildStrategy"], "rag_graph")
        self.graph.sync_once()
        self.assertEqual(self.store.graph_manifest(), [])
        self.assertEqual(self.repository.projections, {})
        job = self.store.claim(time.time())
        self.store.fail(job, "synthetic vector failure")
        self.graph.sync_once()
        self.assertEqual(self.repository.projections, {})
        self.store.retry(self.owner, key)
        self.publish()
        self.graph.sync_once()
        self.assertEqual(self.repository.projections[key]["document"]["version"], 2)
        visible = self.graph.view(self.owner, "personal", None, "", None, 100)
        self.assertTrue(any(node["label"] == "MAT-NEW-002" for node in visible["nodes"]))
        self.assertFalse(any(node["label"] == "MAT-OLD-001" for node in visible["nodes"]))

    def test_manifest_connection_failure_records_retryable_status_and_recovers(self):
        key = self.submit("rag_graph")["id"]
        self.publish()
        self.repository.unavailable = True
        with self.assertRaises(ConnectionError):
            self.graph.sync_once()
        failed = self.latest()
        self.assertEqual(failed["graphStatus"], "failed")
        self.assertTrue(failed["graphError"])
        self.assertNotIn("synthetic-private", failed["graphError"])
        self.assertEqual(self.store.retry_graph(self.owner, key)["graphStatus"], "pending")
        self.repository.unavailable = False
        self.graph.sync_once()
        self.assertEqual(self.latest()["graphStatus"], "ready")
        self.assertIsNone(self.latest()["graphError"])
        self.assertIn(key, self.repository.projections)

    def _client(self, repository):
        configured = Settings("pr27-test-only-private-sidecar-key-123", self.path,
                              "http://127.0.0.1:1", "test", "test", "", "", 1, 1024 * 1024)
        # No lifespan worker should race a controlled connection-failure fixture.
        # The production factory and route are used, with no real network backend.
        app = create_app(configured, models=object(), graph_repository=repository)
        return TestClient(app), {"X-Knowledge-Key": configured.key, "X-Knowledge-User": "alice",
                                 "X-Knowledge-System-Access": "none"}

    def test_retry_api_reports_unavailable_graph_without_resetting_failed_state(self):
        key = self.submit("rag_graph")["id"]
        self.publish()
        self.store.update_graph_status(key, 1, "failed", "synthetic failure")
        client, headers = self._client(False)
        with patch("main.KnowledgeEngine.start"), patch("main.KnowledgeEngine.stop"), \
                patch("main.KnowledgeGraph.start"), patch("main.KnowledgeGraph.stop"), client:
            response = client.post(f"/documents/{key}/retry-graph", headers=headers)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.latest()["graphStatus"], "failed")

    def test_retry_api_connection_error_is_safe_and_remains_retryable(self):
        key = self.submit("rag_graph")["id"]
        self.publish()
        self.store.update_graph_status(key, 1, "failed", "synthetic failure")
        self.repository.unavailable = True
        client, headers = self._client(self.repository)
        with patch("main.KnowledgeEngine.start"), patch("main.KnowledgeEngine.stop"), \
                patch("main.KnowledgeGraph.start"), patch("main.KnowledgeGraph.stop"), client:
            response = client.post(f"/documents/{key}/retry-graph", headers=headers)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("synthetic-private", response.text)
            self.assertEqual(self.latest()["graphStatus"], "failed")
            self.repository.unavailable = False
            recovered = client.post(f"/documents/{key}/retry-graph", headers=headers)
            self.assertEqual(recovered.status_code, 202)
            self.assertEqual(self.latest()["graphStatus"], "ready")


class StrategyMigrationTest(unittest.TestCase):
    def make_legacy(self, path, before_pr27):
        schema = SCHEMA.replace(
            "    status TEXT NOT NULL CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),\n"
            "    build_strategy TEXT NOT NULL DEFAULT 'rag_graph',\n",
            "    status TEXT NOT NULL CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),\n")
        if before_pr27:
            schema = schema.replace("    build_strategy TEXT NOT NULL DEFAULT 'rag_graph',\n", "")
            schema = schema.replace("    graph_status TEXT NOT NULL DEFAULT 'pending',\n", "")
            schema = schema.replace("    graph_error TEXT,\n", "")
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(schema)
            connection.execute("""INSERT INTO documents(id,owner,library,role_code,latest_version,active_version)
                VALUES ('legacy','alice','personal','',?,1)""", (1 if before_pr27 else 2,))
            connection.execute("""INSERT INTO versions(document_id,version,file_name,media_type,original,status,updated_at)
                VALUES ('legacy',1,'original.txt','text/plain',?,'ready','2026-12-01')""", (b"original MAT-OLD-001",))
            connection.execute("INSERT INTO chunks VALUES ('legacy',1,0,'line1','MAT-OLD-001','test',?)",
                               (pack_vector((1.0, 0.0)),))
            if not before_pr27:
                connection.execute("UPDATE documents SET build_strategy='rag'")
                connection.execute("UPDATE versions SET graph_status='ready'")
                connection.execute("""INSERT INTO versions(document_id,version,file_name,media_type,original,status,graph_status,updated_at)
                    VALUES ('legacy',2,'new.txt','text/plain',?,'pending','disabled','2026-12-02')""", (b"new MAT-NEW-002",))
            connection.commit()

    def test_pre_pr27_database_migrates_without_losing_original_or_vectors(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite3"
            self.make_legacy(path, before_pr27=True)
            store = KnowledgeStore(path)
            store.initialize()
            store.initialize()  # Idempotent restart must not rewrite the strategy.
            owner = Identity("alice", "none")
            self.assertEqual(store.list(owner, "personal")[0]["buildStrategy"], "rag_graph")
            self.assertEqual(store.download(owner, "legacy", 1)["original"], b"original MAT-OLD-001")
            self.assertEqual(len(list(store.candidates(owner, "personal", "test", pack_vector((1.0, 0.0))))), 1)
            self.assertEqual([(d["id"], d["version"]) for d in store.graph_manifest()], [("legacy", 1)])

    def test_pr27_global_latest_strategy_does_not_overwrite_active_version_on_migration(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pr27.sqlite3"
            self.make_legacy(path, before_pr27=False)
            store = KnowledgeStore(path)
            store.initialize()
            owner = Identity("alice", "none")
            self.assertEqual(store.list(owner, "personal")[0]["buildStrategy"], "rag")
            self.assertEqual([(d["id"], d["version"]) for d in store.graph_manifest()], [("legacy", 1)])
            with store.connect() as connection:
                rows = connection.execute("SELECT version,build_strategy FROM versions ORDER BY version").fetchall()
                self.assertEqual([tuple(row) for row in rows], [(1, "rag_graph"), (2, "rag")])
            self.assertEqual(store.download(owner, "legacy", 1)["original"], b"original MAT-OLD-001")

    def test_matching_legacy_projection_becomes_ready_without_rebuilding(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite3"
            self.make_legacy(path, before_pr27=True)
            store = KnowledgeStore(path)
            store.initialize()
            owner = Identity("alice", "none")
            self.assertEqual(store.list(owner, "personal")[0]["graphStatus"], "pending")
            existing = MemoryRepository()
            manifest = store.graph_manifest()[0]
            existing.replace(extract_graph(manifest, store.graph_chunks("legacy", 1)))
            with patch.object(existing, "replace", side_effect=AssertionError("matching projection must not rebuild")):
                KnowledgeGraph(store, existing).sync_once()
            self.assertEqual(store.list(owner, "personal")[0]["graphStatus"], "ready")
            self.assertIsNone(store.list(owner, "personal")[0]["graphError"])


if __name__ == "__main__":
    unittest.main()
