"""Run ledger for harness investigations and A/B replays."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PATH = ROOT / ".anl4-runtime" / "harness-runs.json"


class RunStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DEFAULT_PATH
        self.runs: list[dict] = []
        self.load()

    def load(self):
        if self.path.exists():
            self.runs = json.loads(self.path.read_text(encoding="utf-8")).get("runs", [])

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps({"runs": self.runs}, indent=2, default=str),
                           encoding="utf-8")
        pending.replace(self.path)

    def record(self, *, harness: str, incident_id: str, status: str,
               partner_id: str | None = None, latency_ms: int = 0,
               findings: list | None = None, proposals: list | None = None,
               summary: str = "", error: str | None = None) -> dict:
        run = {
            "id": uuid4().hex[:12],
            "harness": harness,
            "incident_id": incident_id,
            "status": status,
            "partner_id": partner_id,
            "latency_ms": latency_ms,
            "findings": findings or [],
            "proposals": proposals or [],
            "summary": summary,
            "error": error,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.runs.append(run)
        self.save()
        return run

    def list(self, partner_id: str | None = None, limit: int = 100) -> list[dict]:
        runs = self.runs if partner_id is None else [
            run for run in self.runs if run.get("partner_id") == partner_id]
        return list(reversed(runs))[:limit]