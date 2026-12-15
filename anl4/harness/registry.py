"""Which harnesses exist: the two built-ins plus remote ones registered over the API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from anl4.config import CONFIG
from anl4.harness.contract.v1 import HarnessResult, IncidentEnvelope
from anl4.harness.llm import LlmHarness
from anl4.harness.rules import RulesHarness

BUILTINS = {
    "rules": {"kind": "builtin", "description": "Fixed troubleshooting procedure over the tools (baseline)"},
    "llm": {"kind": "builtin", "description": "Tool-calling LLM using the model in Settings"},
}


class RemoteHarness:
    """A harness running elsewhere. It receives the envelope (with a tool endpoint and token)
    and returns a HarnessResult, optionally with events."""

    def __init__(self, name: str, endpoint: str, api_key: str | None = None, timeout: float = 180):
        self.name, self.endpoint, self.api_key, self.timeout = name, endpoint, api_key, timeout

    def investigate(self, envelope: IncidentEnvelope, client, emit) -> HarnessResult:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            response = httpx.post(self.endpoint, json=envelope.model_dump(mode="json"), headers=headers,
                                  timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except Exception as error:  # noqa: BLE001 - a remote failure is a failed run
            return HarnessResult(status="failed", summary=f"Remote harness unavailable: {error}")
        for event in payload.get("events", []):
            emit(event.get("type", "log"), event.get("data", event))
        try:
            return HarnessResult.model_validate(payload.get("result", payload))
        except Exception as error:  # noqa: BLE001
            return HarnessResult(status="failed", summary=f"Remote result violates the contract: {error}")


class HarnessRegistry:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or CONFIG.runtime_dir / "harnesses.json")
        self.remote: dict[str, dict] = (json.loads(self.path.read_text(encoding="utf-8"))
                                        if self.path.exists() else {})

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.remote, indent=2), encoding="utf-8")

    def list(self) -> list[dict]:
        rows = [{"name": name, **meta} for name, meta in BUILTINS.items()]
        rows += [{"name": name, "kind": "remote", "description": meta.get("description", ""),
                  "endpoint": meta["endpoint"]} for name, meta in self.remote.items()]
        return rows

    def names(self) -> list[str]:
        return [row["name"] for row in self.list()]

    def register(self, name: str, endpoint: str, description: str = "", api_key: str | None = None) -> dict:
        if name in BUILTINS:
            raise ValueError("That name is reserved")
        self.remote[name] = {"endpoint": endpoint, "description": description, "api_key": api_key}
        self._save()
        return {"name": name, "kind": "remote", "endpoint": endpoint, "description": description}

    def remove(self, name: str) -> bool:
        removed = self.remote.pop(name, None) is not None
        self._save()
        return removed

    def adapter(self, name: str):
        if name == "rules":
            return RulesHarness()
        if name == "llm":
            return LlmHarness()
        meta = self.remote.get(name)
        if meta is None:
            raise KeyError(name)
        return RemoteHarness(name, meta["endpoint"], meta.get("api_key"))
