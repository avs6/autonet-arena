"""Drive the chaos scheduler through the real injectors and score the incidents."""

import threading

from anl4.assurance.evaluation import score_incident
from anl4.assurance.incidents import Symptom


class ChaosRunner:
    def __init__(self, scheduler, injector, store, targets=None, persist=None, actions=None):
        self.scheduler = scheduler
        self.injector = injector
        self.store = store
        self.targets = dict(targets or {})
        self.persist = persist
        self.actions = actions or (lambda incident_id: [])
        self.applied: dict[str, str] = {}
        self._lock = threading.Lock()

    def step(self, elapsed: float):
        """Schedule due injections, apply them and clear/score expired ones."""
        with self._lock:
            return self._step(elapsed)

    def _step(self, elapsed: float):
        new = self.scheduler.tick(elapsed, self.targets)
        closed = []
        for injection_id, incident_id in list(self.applied.items()):
            injection = self.scheduler.answer.entries[injection_id]
            if injection.cleared_at is None:
                continue
            self.injector.clear(injection.fault, injection.target)
            incident = self.store.get(incident_id)
            if incident:
                self.store.close(incident_id, "chaos injection cleared")
                incident.scorecard = score_incident(
                    incident, injection, expected_action=injection.expected_action,
                    actions=self.actions(incident_id))
                closed.append(incident)
            del self.applied[injection_id]
        opened = []
        for injection in new:
            self.injector.apply(injection.fault, injection.target)
            incident = self.store.open(injection.target, [
                Symptom("chaos_injection", injection.target, detail=injection.fault)])
            self.applied[injection.id] = incident.id
            opened.append(incident)
        if self.persist and (opened or closed):
            self.persist()
        return opened, closed

    def stop(self, elapsed: float = 0.0):
        """Clear every applied injection and close its incident."""
        with self._lock:
            return self._stop(elapsed)

    def _stop(self, elapsed: float):
        closed = []
        for injection_id, incident_id in list(self.applied.items()):
            injection = self.scheduler.answer.entries[injection_id]
            self.scheduler.clear(injection_id, elapsed)
            self.injector.clear(injection.fault, injection.target)
            incident = self.store.get(incident_id)
            if incident:
                self.store.close(incident_id, "chaos stopped")
                incident.scorecard = score_incident(
                    incident, injection, expected_action=injection.expected_action,
                    actions=self.actions(incident_id))
                closed.append(incident)
            del self.applied[injection_id]
        if self.persist and closed:
            self.persist()
        return closed