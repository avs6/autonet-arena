"""Persistent harness registry and adapter factory."""

from __future__ import annotations

import json
import os
from pathlib import Path

from anl4.harness.adapters.remote.adapter import RemoteAdapter
from anl4.harness.builtin import DeepAgentsV1Adapter
from anl4.harness.adapters.rules.adapter import RulesAdapter
from anl4.harness.conformance import run_conformance


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / ".anl4-runtime" / "harnesses.json"

DEFAULTS = {
    "rules": {
        "kind": "in-process", "description": "Deterministic rules baseline",
        "settings_schema": {}, "owner": None, "enabled": True,
    },
    "deepagents": {
        "kind": "in-process", "description": "Deep Agents with a rules fallback",
        "settings_schema": {
            "provider": {"type": "string"},
            "base_url": {"type": "string"},
            "model": {"type": "string"},
            "api_key": {"type": "secret"},
        },
        "owner": None, "enabled": True,
    },
}


class HarnessRegistry:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DEFAULT_PATH
        self.entries: dict[str, dict] = {}
        self.load()

    def load(self):
        saved = {}
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8")).get("harnesses", {})
        self.entries = {name: dict(entry) for name, entry in DEFAULTS.items()}
        self.entries.update(saved)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps({"harnesses": self.entries}, indent=2),
                           encoding="utf-8")
        pending.replace(self.path)

    def list(self, owner: str | None = None):
        return [{"name": name, **entry}
                for name, entry in sorted(self.entries.items())
                if owner is None or entry.get("owner") in (None, owner)]

    def get(self, name: str):
        entry = self.entries.get(name)
        return {"name": name, **entry} if entry else None

    def register(self, name: str, kind: str, *, endpoint: str | None = None,
                 api_key_env: str | None = None, description: str = "",
                 settings_schema: dict | None = None, owner: str | None = None):
        if kind not in {"in-process", "remote"}:
            raise ValueError("kind must be in-process or remote")
        if kind == "in-process" and name not in DEFAULTS:
            raise ValueError("in-process harnesses must be rules or deepagents")
        if kind == "remote" and not endpoint:
            raise ValueError("a remote harness needs an endpoint")
        if name in DEFAULTS:
            raise ValueError("built-in harnesses cannot be replaced")
        entry = {"kind": kind, "description": description,
                 "settings_schema": settings_schema or {}, "owner": owner,
                 "enabled": True}
        if kind == "remote":
            entry.update(endpoint=endpoint, api_key_env=api_key_env)
        self.entries[name] = entry
        self.save()
        return {"name": name, **entry}

    def remove(self, name: str) -> bool:
        if name in DEFAULTS:
            raise ValueError("built-in harnesses cannot be removed")
        removed = self.entries.pop(name, None) is not None
        if removed:
            self.save()
        return removed

    def adapter(self, name: str):
        entry = self.entries.get(name)
        if entry is None or not entry.get("enabled"):
            raise ValueError(f"Harness {name} is not registered or is disabled")
        if entry["kind"] == "in-process":
            if name == "rules":
                return RulesAdapter()
            if name == "deepagents":
                return DeepAgentsV1Adapter()
            raise ValueError(f"No in-process adapter for {name}")
        api_key = os.environ.get(entry["api_key_env"]) if entry.get("api_key_env") else None
        return RemoteAdapter(name, entry["endpoint"], api_key)

    def conformance(self, name: str) -> dict:
        return run_conformance(self.adapter(name))