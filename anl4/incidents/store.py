"""Incidents: one model, one store. Only the correlator opens incidents."""

from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from anl4.config import CONFIG


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Symptom:
    type: str
    entity_id: str
    first_seen: str
    last_seen: str
    detail: str = ""
    count: int = 1
    active: bool = True
    # Set by a person through TMF642 as {user, system, at}. Only the alarm view reads them: an incident
    # resolves from `active`, which only telemetry changes.
    ack: dict | None = None
    cleared: dict | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.type, self.entity_id


@dataclass
class Incident:
    id: str
    scope: str
    opened_at: str
    updated_at: str
    status: str = "open"  # open | resolved | closed
    resolved_at: str | None = None
    closed_at: str | None = None
    symptoms: list[Symptom] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    finding: dict | None = None
    diagnosed_at: str | None = None
    proposals: list[str] = field(default_factory=list)
    topology_rev: int = 0

    def event(self, kind: str, **data):
        self.timeline.append({"at": now_iso(), "kind": kind, **data})
        self.updated_at = now_iso()

    def entities(self) -> list[str]:
        return sorted({symptom.entity_id for symptom in self.symptoms})

    def envelope_symptoms(self) -> list[dict]:
        """Symptoms as a harness may see them: type, entity and timing only."""
        return [{"type": s.type, "entity_id": s.entity_id, "first_seen": s.first_seen,
                 "count": s.count, "active": s.active, "detail": s.detail} for s in self.symptoms]


def incident_from(data: dict) -> Incident:
    data = dict(data)
    data["symptoms"] = [Symptom(**symptom) for symptom in data.get("symptoms", [])]
    return Incident(**data)


class IncidentStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path or CONFIG.runtime_dir / "incidents.json")
        self.incidents: dict[str, Incident] = {}
        self.lock = threading.RLock()
        if self.path.exists():
            for item in json.loads(self.path.read_text(encoding="utf-8")):
                incident = incident_from(item)
                self.incidents[incident.id] = incident

    def new(self, scope: str, rev: int) -> Incident:
        at = now_iso()
        incident = Incident(id=f"inc-{uuid4().hex[:8]}", scope=scope, opened_at=at, updated_at=at,
                            topology_rev=rev)
        self.incidents[incident.id] = incident
        return incident

    def get(self, incident_id: str) -> Incident | None:
        return self.incidents.get(incident_id)

    def list(self) -> list[Incident]:
        return sorted(self.incidents.values(), key=lambda incident: incident.opened_at, reverse=True)

    def open(self) -> list[Incident]:
        return [incident for incident in self.incidents.values() if incident.status == "open"]

    def close(self, incident_id: str, resolution: str = "") -> Incident | None:
        incident = self.get(incident_id)
        if incident and incident.status != "closed":
            incident.status = "closed"
            incident.closed_at = now_iso()
            incident.event("closed", resolution=resolution)
            self.save()
        return incident

    def save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            pending = self.path.with_suffix(".tmp")
            items = [asdict(incident) for incident in self.list()[:500]]
            pending.write_text(json.dumps(items), encoding="utf-8")
            pending.replace(self.path)

    def summary(self, incident: Incident) -> dict:
        data = asdict(incident)
        data.pop("timeline")
        return data
