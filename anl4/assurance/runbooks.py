"""Runbook memory: curated and learned procedures per fault class."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Runbook:
    id: str
    title: str
    fault_class: str
    summary: str
    actions: list[dict] = field(default_factory=list)
    source: str = "curated"
    uses: int = 0
    created_at: str = field(default_factory=_now)
    last_used: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


CURATED = [
    Runbook("rb-gnb-down", "Restart an unavailable gNodeB",
            "gnb-down", "Stop the gNodeB, wait for NG Setup, then restart its UEs.",
            [{"action": "restart_gnb", "target_kind": "gnb"}]),
    Runbook("rb-n6-route", "Restore a lost N6 route",
            "n6-route-lost", "Re-add the edge route on the UPF and check reachability.",
            [{"action": "restore_route", "target_kind": "site"}]),
    Runbook("rb-upf-down", "Restart an unavailable UPF",
            "upf-down", "Restart the UPF, wait for PFCP, then restart the site UEs.",
            [{"action": "restart_nf", "target_kind": "network_function"}]),
    Runbook("rb-nf-down", "Restart an unavailable core function",
            "nrf-down", "Restart the network function and confirm it answers.",
            [{"action": "restart_nf", "target_kind": "network_function"}]),
]


class RunbookStore:
    """Runbooks persist per stack and are matched by fault class."""

    def __init__(self, directory: Path | str, stack: str = "anl4-inventory"):
        self.directory = Path(directory)
        self.stack = stack
        self.path = self.directory / f"{stack}.json"
        self.items: dict[str, Runbook] = {}
        self.load()

    def _seed(self):
        for runbook in CURATED:
            self.items[runbook.id] = Runbook(**runbook.as_dict())

    def load(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._seed()
            self.save()
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._seed()
            return
        for entry in data.get("runbooks", []):
            runbook = Runbook(**entry)
            self.items[runbook.id] = runbook
        if not self.items:
            self._seed()
            self.save()

    def save(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"runbooks": [runbook.as_dict() for runbook in self.items.values()]}
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        pending.replace(self.path)

    def list(self) -> list[dict]:
        return [runbook.as_dict() for runbook in
                sorted(self.items.values(), key=lambda item: (item.fault_class, -item.uses))]

    def get(self, runbook_id: str) -> Runbook | None:
        return self.items.get(runbook_id)

    def match(self, fault_class: str) -> list[dict]:
        """Exact fault matches first; learned books outrank curated ones at equal use."""
        matches = [runbook for runbook in self.items.values()
                   if runbook.fault_class == fault_class]
        matches.sort(key=lambda item: (item.source != "learned", -item.uses, item.title))
        return [runbook.as_dict() for runbook in matches]

    def create(self, title: str, fault_class: str, actions: list[dict],
               summary: str = "") -> Runbook:
        """Add a curated runbook. Refuses a duplicate fault/action pair."""
        if not actions:
            raise ValueError("A runbook needs at least one action")
        key = tuple(sorted((entry.get("action", ""), entry.get("target_kind", ""))
                           for entry in actions))
        for runbook in self.items.values():
            existing = tuple(sorted((entry.get("action", ""), entry.get("target_kind", ""))
                                    for entry in runbook.actions))
            if runbook.fault_class == fault_class and existing == key:
                return runbook
        runbook = Runbook(id=f"rb-{uuid4().hex[:10]}", title=title,
                          fault_class=fault_class, summary=summary,
                          actions=list(actions), source="curated")
        self.items[runbook.id] = runbook
        self.save()
        return runbook

    def learn(self, fault_class: str, actions: list[dict], *,
              title: str | None = None, summary: str = "") -> Runbook:
        """Create or reinforce a runbook from a successful incident."""
        key = tuple(sorted((entry.get("action", ""), entry.get("target_kind", ""))
                           for entry in actions))
        if not key:
            raise ValueError("A runbook needs at least one action")
        for runbook in self.items.values():
            existing = tuple(sorted((entry.get("action", ""), entry.get("target_kind", ""))
                                    for entry in runbook.actions))
            if runbook.fault_class == fault_class and existing == key:
                runbook.uses += 1
                runbook.last_used = _now()
                if summary and not runbook.summary:
                    runbook.summary = summary
                self.save()
                return runbook
        runbook = Runbook(
            id=f"rb-{uuid4().hex[:10]}",
            title=title or f"Learned: {fault_class}",
            fault_class=fault_class,
            summary=summary or "Learned from a successful incident.",
            actions=list(actions),
            source="learned",
            uses=1,
            last_used=_now())
        self.items[runbook.id] = runbook
        self.save()
        return runbook

    def mark_used(self, runbook_id: str):
        runbook = self.items.get(runbook_id)
        if runbook is None:
            return None
        runbook.uses += 1
        runbook.last_used = _now()
        self.save()
        return runbook