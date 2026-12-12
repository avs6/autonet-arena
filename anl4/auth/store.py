"""Minimal bearer-token users and roles for the partner portal."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / ".anl4-runtime" / "users.json"
ROLES = {"admin", "operator", "partner", "viewer"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class UserStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DEFAULT_PATH
        self.users: dict[str, dict] = {}
        self.load()

    def load(self):
        if self.path.exists():
            self.users = json.loads(self.path.read_text(encoding="utf-8")).get("users", {})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps({"users": self.users}, indent=2), encoding="utf-8")
        pending.replace(self.path)

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def create(self, name: str, role: str, partner_id: str | None = None) -> dict:
        if role not in ROLES:
            raise ValueError("role must be admin, operator or partner")
        if name in self.users:
            raise ValueError("user already exists")
        token = secrets.token_urlsafe(32)
        self.users[name] = {
            "name": name, "role": role, "partner_id": partner_id,
            "token_sha256": self._hash(token), "created_at": _now(),
        }
        self.save()
        return {"name": name, "role": role, "partner_id": partner_id, "token": token}

    def authenticate(self, token: str) -> dict | None:
        digest = self._hash(token)
        for user in self.users.values():
            if secrets.compare_digest(user["token_sha256"], digest):
                return {key: value for key, value in user.items()
                        if key != "token_sha256"}
        return None

    def list(self) -> list[dict]:
        return [{key: value for key, value in user.items() if key != "token_sha256"}
                for user in self.users.values()]