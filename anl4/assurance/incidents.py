from __future__ import annotations

"""Symptom correlation and a multi-incident store.

The correlator groups concurrent symptoms by their lowest common dependency in
the inventory graph, so one fibre cut becomes one incident at the C-RAN rather
than one incident per UE. Finding the root cause is still the harness's job.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Symptom:
    type: str
    entity_id: str
    first_seen: str = field(default_factory=_now)
    count: int = 1
    detail: str = ""


@dataclass
class Incident:
    id: str
    scope: str
    scope_ids: list[str]
    status: str = "open"
    opened_at: str = field(default_factory=_now)
    symptoms: list[Symptom] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)
    findings: list[str] = field(default_factory=list)
    proposals: list[str] = field(default_factory=list)
    autonomy: int = 3
    closed_at: str | None = None
    resolution: str | None = None
    scorecard: dict = field(default_factory=dict)


def dependency_graph(document) -> dict[str, str | None]:
    """Parent map for the correlation walk. Missing parents are roots."""
    parents: dict[str, str | None] = {}
    for entity in document.entities:
        parent = None
        if entity.kind == "cell_site":
            parent = entity.cran_site_id
        elif entity.kind == "gnb":
            parent = entity.cell_site_id
        elif entity.kind == "cell":
            parent = entity.gnb_id
        elif entity.kind == "cran_site":
            parent = entity.core_site_id
        elif entity.kind == "core_site":
            parent = entity.region_id
        elif entity.kind in {"network_function", "edge_app"}:
            parent = entity.site_id
        elif entity.kind in {"ue", "ue_block"}:
            parent = entity.gnb_id
        parents[entity.id] = parent
    return parents


def chain(entity_id: str, parents: dict[str, str | None]) -> list[str]:
    """Ancestors from the entity to the root (inclusive)."""
    result, current, seen = [], entity_id, set()
    while current and current not in seen:
        result.append(current)
        seen.add(current)
        current = parents.get(current)
    return result


def common_ancestor(entity_ids, parents: dict[str, str | None]) -> str | None:
    chains = [chain(entity_id, parents) for entity_id in entity_ids]
    if not chains:
        return None
    common = set(chains[0])
    for entries in chains[1:]:
        common &= set(entries)
    if not common:
        return None
    depth = {}
    for entity_id in common:
        depth[entity_id] = len(chain(entity_id, parents))
    return max(common, key=lambda entity_id: depth[entity_id])


def group_symptoms(symptoms: list[Symptom], parents: dict[str, str | None]) -> list[dict]:
    """Connected components that share a dependency, then their LCA."""
    if not symptoms:
        return []
    adjacency = {index: set() for index in range(len(symptoms))}
    for left in range(len(symptoms)):
        for right in range(left + 1, len(symptoms)):
            if common_ancestor([symptoms[left].entity_id, symptoms[right].entity_id], parents):
                adjacency[left].add(right)
                adjacency[right].add(left)
    seen, groups = set(), []
    for start in range(len(symptoms)):
        if start in seen:
            continue
        stack, component = [start], []
        seen.add(start)
        while stack:
            index = stack.pop()
            component.append(symptoms[index])
            for neighbour in adjacency[index]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    stack.append(neighbour)
        entity_ids = [symptom.entity_id for symptom in component]
        scope = common_ancestor(entity_ids, parents) or entity_ids[0]
        groups.append({"scope": scope, "symptoms": component})
    return groups


class IncidentStore:
    def __init__(self):
        self.incidents: dict[str, Incident] = {}

    def list(self) -> list[Incident]:
        return sorted(self.incidents.values(), key=lambda incident: incident.opened_at, reverse=True)

    def get(self, incident_id: str) -> Incident | None:
        return self.incidents.get(incident_id)

    def open(self, scope: str, symptoms: list[Symptom]) -> Incident:
        scope_ids = sorted({symptom.entity_id for symptom in symptoms})
        incident = Incident(
            id=uuid4().hex[:12], scope=scope, scope_ids=scope_ids,
            symptoms=list(symptoms),
            timeline=[{"at": _now(), "event": "incident opened", "scope": scope,
                       "symptoms": len(symptoms)}])
        self.incidents[incident.id] = incident
        return incident

    def observe(self, symptoms: list[Symptom], document, window_s: float | None = 60.0):
        """Create or merge incidents for a batch of symptoms. Returns touched incidents."""
        parents = dependency_graph(document)
        touched = []
        for group in group_symptoms(symptoms, parents):
            existing = next((incident for incident in self.incidents.values()
                             if incident.status == "open" and incident.scope == group["scope"]), None)
            if existing is None:
                touched.append(self.open(group["scope"], group["symptoms"]))
                continue
            for symptom in group["symptoms"]:
                match = next((item for item in existing.symptoms
                              if item.type == symptom.type and item.entity_id == symptom.entity_id), None)
                if match:
                    match.count += symptom.count
                else:
                    existing.symptoms.append(symptom)
            existing.scope_ids = sorted({item.entity_id for item in existing.symptoms})
            existing.timeline.append({"at": _now(), "event": "symptoms merged",
                                      "symptoms": len(existing.symptoms)})
            touched.append(existing)
        return touched

    def close(self, incident_id: str, resolution: str | None = None) -> Incident | None:
        incident = self.incidents.get(incident_id)
        if incident is None:
            return None
        incident.status = "closed"
        incident.closed_at = _now()
        incident.resolution = resolution
        incident.timeline.append({"at": incident.closed_at, "event": "incident closed",
                                  "resolution": resolution})
        return incident