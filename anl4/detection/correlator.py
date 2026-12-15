"""Group firing detectors into incidents by topology.

A new symptom joins an open incident when its entity is inside the incident's scope, or
when it appears within GROUP_WINDOW_S of the incident opening and the two meet below the
region (same C-RAN), or either touches the core. The incident scope is the lowest common
ancestor of all its symptom entities. An incident resolves once none of its symptoms has
fired for RESOLVE_AFTER_S. The correlator never assigns a fault class.
"""

from __future__ import annotations

from datetime import datetime, timezone

from anl4.incidents.store import Incident, IncidentStore, Symptom, now_iso
from anl4.topology.models import Topology

GROUP_WINDOW_S = 20
RESOLVE_AFTER_S = 8


def _age(iso: str) -> float:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(iso)).total_seconds()


class Correlator:
    def __init__(self, store: IncidentStore, on_open=lambda incident: None,
                 on_resolve=lambda incident: None, on_symptom=lambda incident, symptom, state: None):
        self.store = store
        self.on_symptom = on_symptom  # state: new | returned | cleared
        self.on_open = on_open
        self.on_resolve = on_resolve

    def _touches_core(self, topology: Topology, entity_id: str) -> bool:
        chain = topology.ancestors(entity_id)
        return "core" in chain or entity_id == "region"

    def _joins(self, topology: Topology, incident: Incident, entity_id: str) -> bool:
        if not topology.has(incident.scope):
            return False
        if incident.scope in topology.ancestors(entity_id):
            return True
        if _age(incident.opened_at) > GROUP_WINDOW_S:
            return False
        if self._touches_core(topology, entity_id) or any(
                self._touches_core(topology, symptom.entity_id) for symptom in incident.symptoms):
            return True
        return topology.lca([incident.scope, entity_id]) != "region"

    def update(self, topology: Topology, firing: dict[tuple[str, str], str]) -> list[Incident]:
        """Apply one evaluation. Returns incidents that changed."""
        changed: dict[str, Incident] = {}
        at = now_iso()
        with self.store.lock:
            open_incidents = self.store.open()
            active_index = {symptom.key: incident for incident in open_incidents
                            for symptom in incident.symptoms}
            for (detector, entity_id), detail in sorted(firing.items(), key=lambda item: item[0][1]):
                if not topology.has(entity_id):
                    continue
                incident = active_index.get((detector, entity_id))
                if incident:
                    symptom = next(s for s in incident.symptoms if s.key == (detector, entity_id))
                    returned = not symptom.active
                    if returned:
                        symptom.active = True
                        symptom.ack = symptom.cleared = None  # it came back, so it needs a fresh look
                        incident.event("symptom", type=detector, entity_id=entity_id, detail=detail, state="returned")
                    symptom.last_seen, symptom.detail = at, detail
                    symptom.count += 1
                    if returned:
                        self.on_symptom(incident, symptom, "returned")
                    changed[incident.id] = incident
                    continue
                candidates = [item for item in open_incidents if self._joins(topology, item, entity_id)]
                if candidates:
                    incident = min(candidates, key=lambda item: item.opened_at)
                else:
                    incident = self.store.new(entity_id, topology.rev)
                    incident.event("opened", scope=entity_id)
                    open_incidents.append(incident)
                symptom = Symptom(detector, entity_id, at, at, detail)
                incident.symptoms.append(symptom)
                active_index[symptom.key] = incident
                incident.event("symptom", type=detector, entity_id=entity_id, detail=detail, state="new")
                scope = topology.lca(incident.entities())
                if scope != incident.scope:
                    incident.event("scope", previous=incident.scope, scope=scope)
                    incident.scope = scope
                changed[incident.id] = incident
                self.on_symptom(incident, symptom, "new")
                if len(incident.symptoms) == 1:
                    self.on_open(incident)
            for incident in open_incidents:
                for symptom in incident.symptoms:
                    if symptom.active and symptom.key not in firing:
                        symptom.active = False
                        incident.event("symptom", type=symptom.type, entity_id=symptom.entity_id, state="cleared")
                        self.on_symptom(incident, symptom, "cleared")
                        changed[incident.id] = incident
                if all(not symptom.active and _age(symptom.last_seen) >= RESOLVE_AFTER_S
                       for symptom in incident.symptoms):
                    incident.status = "resolved"
                    incident.resolved_at = at
                    incident.event("resolved")
                    changed[incident.id] = incident
                    self.on_resolve(incident)
            if changed:
                self.store.save()
        return list(changed.values())
