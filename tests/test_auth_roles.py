"""Operator and admin write guards accept the local console or a role token."""
import tempfile
import unittest
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from anl4.api.security import admin_write, operator_write
from anl4.auth.store import UserStore


class RoleGuardTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        users = UserStore(Path(self.directory.name) / "users.json")
        app = FastAPI()

        @app.post("/write")
        def write(_=Depends(operator_write)):
            return {"ok": True}

        @app.post("/admin")
        def admin(_=Depends(admin_write)):
            return {"ok": True}

        app.state.users = users
        self.client = TestClient(app)
        self.operator = users.create("op", "operator")
        self.viewer = users.create("viewer", "viewer")
        self.partner = users.create("partner", "partner", "acme")
        self.admin = users.create("admin", "admin")

    def tearDown(self):
        self.directory.cleanup()

    def headers(self, created):
        return {"Authorization": f"Bearer {created['token']}"}

    def test_operator_write(self):
        self.assertEqual(self.client.post("/write", headers={"X-ANL4-Console": "1"}).status_code, 200)
        self.assertEqual(self.client.post("/write", headers=self.headers(self.operator)).status_code, 200)
        self.assertEqual(self.client.post("/write", headers=self.headers(self.admin)).status_code, 200)
        self.assertEqual(self.client.post("/write", headers=self.headers(self.viewer)).status_code, 403)
        self.assertEqual(self.client.post("/write", headers=self.headers(self.partner)).status_code, 403)
        self.assertEqual(self.client.post("/write").status_code, 403)

    def test_admin_write(self):
        self.assertEqual(self.client.post("/admin", headers={"X-ANL4-Console": "1"}).status_code, 200)
        self.assertEqual(self.client.post("/admin", headers=self.headers(self.admin)).status_code, 200)
        self.assertEqual(self.client.post("/admin", headers=self.headers(self.operator)).status_code, 403)
        self.assertEqual(self.client.post("/admin", headers=self.headers(self.viewer)).status_code, 403)


if __name__ == "__main__":
    unittest.main()