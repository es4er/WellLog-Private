"""B6 PMC/WAREHOUSE 双用户资料与图谱授权隔离测试。"""
import tempfile
import time
import unittest
from pathlib import Path

from models import pack_vector
from storage import Identity, KnowledgeError, KnowledgeStore


class PmcWarehouseIsolationTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = KnowledgeStore(Path(self.folder.name) / "knowledge.sqlite3")
        self.store.initialize()
        self.pmc = Identity("pmc", "read", ("PMC",))
        self.warehouse = Identity("warehouse", "read", ("WAREHOUSE",))
        self.admin = Identity("admin", "write", ("ADMIN",))

        self.pmc_personal = self.submit(self.pmc, "pmc-note.txt", "personal", "PMC 私有资料")
        self.wh_personal = self.submit(self.warehouse, "wh-note.txt", "personal", "仓库私有资料")
        self.pmc_role = self.submit(self.admin, "pmc-rule.md", "role", "PMC 岗位资料", "PMC")
        self.wh_role = self.submit(self.admin, "wh-rule.md", "role", "仓库岗位资料", "WAREHOUSE")
        self.public = self.submit(self.admin, "public.md", "system", "公共资料")

    def submit(self, identity, name, library, content, role_code=None):
        document = self.store.submit(identity, None, library, name, "text/plain",
                                     content.encode(), role_code)
        job = self.store.claim(time.time())
        self.store.publish(job, "test-embedding",
                           [("第 1 行", content, pack_vector((1.0, 0.0)))])
        return document["id"]

    def ids(self, rows):
        return {row["id"] for row in rows}

    def test_pmc_personal_access_and_upload(self):
        self.assertIn(self.pmc_personal, self.ids(self.store.list(self.pmc, "personal")))
        self.assertNotIn(self.wh_personal, self.ids(self.store.list(self.pmc, "personal")))

    def test_pmc_all_scope_contains_own_personal_and_pmc_role_only(self):
        rows = self.ids(self.store.list(self.pmc, "all", "PMC"))
        self.assertIn(self.pmc_personal, rows)
        self.assertIn(self.pmc_role, rows)
        self.assertIn(self.public, rows)
        self.assertNotIn(self.wh_personal, rows)
        self.assertNotIn(self.wh_role, rows)

    def test_warehouse_all_scope_unchanged(self):
        rows = self.ids(self.store.list(self.warehouse, "all", "WAREHOUSE"))
        self.assertIn(self.wh_personal, rows)
        self.assertIn(self.wh_role, rows)
        self.assertIn(self.public, rows)
        self.assertNotIn(self.pmc_personal, rows)
        self.assertNotIn(self.pmc_role, rows)

    def test_pmc_forged_warehouse_role_code_does_not_grant_role_data(self):
        # library=all 下伪造/不匹配的 roleCode 不 403，也不能看到 WAREHOUSE 岗位资料。
        rows = self.ids(self.store.list(self.pmc, "all", "WAREHOUSE"))
        self.assertNotIn(self.wh_role, rows)
        self.assertNotIn(self.wh_personal, rows)
        self.assertIn(self.pmc_personal, rows)

    def test_role_library_still_rejects_unauthorized_role_code(self):
        with self.assertRaises(KnowledgeError) as denied:
            self.store.list(self.pmc, "role", "WAREHOUSE")
        self.assertEqual(denied.exception.status, 403)
        with self.assertRaises(KnowledgeError) as denied2:
            self.store.list(self.warehouse, "role", "PMC")
        self.assertEqual(denied2.exception.status, 403)

    def test_graph_manifest_uses_same_isolation(self):
        pmc_docs = {row["id"] for row in self.store.graph_manifest(self.pmc, "all", "PMC")}
        wh_docs = {row["id"] for row in self.store.graph_manifest(self.warehouse, "all", "WAREHOUSE")}
        self.assertIn(self.pmc_personal, pmc_docs)
        self.assertIn(self.pmc_role, pmc_docs)
        self.assertNotIn(self.wh_personal, pmc_docs)
        self.assertNotIn(self.wh_role, pmc_docs)
        self.assertIn(self.wh_personal, wh_docs)
        self.assertIn(self.wh_role, wh_docs)
        self.assertNotIn(self.pmc_personal, wh_docs)
        self.assertNotIn(self.pmc_role, wh_docs)

    def test_empty_roles_identity_can_still_read_own_personal(self):
        # 即使上游 roles 头缺失，library=all 也不能 403 到无法读取个人资料。
        identity = Identity("pmc", "read", ())
        rows = self.ids(self.store.list(identity, "all", "PMC"))
        self.assertIn(self.pmc_personal, rows)
        self.assertNotIn(self.wh_role, rows)
        self.assertNotIn(self.pmc_role, rows)


if __name__ == "__main__":
    unittest.main()
