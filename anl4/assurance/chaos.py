"""Seeded chaos scheduling and the hidden answer-key ledger.

The scheduler decides *when* and *what* to inject; the executor is responsible
for applying the real fault. The answer key is kept out of every harness and
tool surface and is used only for scoring.
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import random
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Injection:
    id: str
    fault: str
    target: str
    injected_at: str
    ttl_s: float
    clear_at: float
    cleared_at: str | None = None
    mechanism: str = ""
    expected_symptoms: list[str] = field(default_factory=list)
    seed: int | None = None
    expected_action: str | None = None


class AnswerKey:
    """Every injection, hidden from harnesses and tools. Scoring only."""

    def __init__(self):
        self.entries: dict[str, Injection] = {}

    def record(self, fault: str, target: str, *, at: float = 0.0, ttl_s: float = 60.0,
               mechanism: str = "", expected_symptoms=None, seed: int | None = None,
               expected_action: str | None = None) -> Injection:
        injection = Injection(
            id=uuid4().hex[:12], fault=fault, target=target, injected_at=_now(),
            ttl_s=ttl_s, clear_at=at + ttl_s, mechanism=mechanism,
            expected_symptoms=list(expected_symptoms or []), seed=seed,
            expected_action=expected_action)
        self.entries[injection.id] = injection
        return injection

    def clear(self, injection_id: str, at: float | None = None) -> Injection | None:
        injection = self.entries.get(injection_id)
        if injection is None or injection.cleared_at is not None:
            return injection
        injection.cleared_at = _now()
        if at is not None:
            injection.clear_at = at
        return injection

    def active(self) -> list[Injection]:
        return [entry for entry in self.entries.values() if entry.cleared_at is None]

    def all(self) -> list[Injection]:
        return list(self.entries.values())


DEFAULT_EXPECTED_ACTIONS = {
    "gnb-down": "restart_gnb",
    "n6-route-lost": "restore_route",
    "upf-down": "restart_nf",
    "nrf-down": "restart_nf",
    "udr-down": "restart_nf",
    "ausf-down": "restart_nf",
    "pcf-down": "restart_nf",
}


class ChaosScheduler:
    """Poisson arrivals with weights, a concurrency cap, blast radius and TTL.

    Time is a logical elapsed clock in seconds. `tick(elapsed, targets)` returns
    the injections that became due; clearing is automatic when a TTL expires.
    """

    def __init__(self, *, seed: int = 42, mean_interval_s: float = 30.0,
                 faults=("gnb-down", "upf-down", "fibre-cut"), max_concurrent: int = 2,
                 blast_radius_ues: int = 50, protected=(), ttl_s: float = 45.0,
                 weights: dict[str, float] | None = None,
                 expected_actions: dict[str, str] | None = None,
                 once: bool = False):
        self.rng = random.Random(seed)
        self.once = once
        self.expected_actions = dict(DEFAULT_EXPECTED_ACTIONS)
        self.expected_actions.update(expected_actions or {})
        self.mean_interval_s = mean_interval_s
        self.faults = list(faults)
        self.weights = {fault: (weights or {}).get(fault, 1.0) for fault in self.faults}
        self.max_concurrent = max_concurrent
        self.blast_radius_ues = blast_radius_ues
        self.protected = set(protected)
        self.ttl_s = ttl_s
        self.answer = AnswerKey()
        self.next_arrival = 0.0 if once else self.rng.expovariate(1 / mean_interval_s)

    def _eligible(self, targets: dict[str, int]) -> dict[str, int]:
        active = {entry.target for entry in self.answer.active()}
        return {target: ues for target, ues in targets.items()
                if target not in self.protected and target not in active
                and ues <= self.blast_radius_ues}

    def _pick_fault(self) -> str:
        names = list(self.weights)
        return self.rng.choices(names, weights=[self.weights[name] for name in names], k=1)[0]

    def _arrival(self) -> float:
        return self.rng.expovariate(1 / self.mean_interval_s)

    def tick(self, elapsed: float, targets: dict[str, int]) -> list[Injection]:
        for injection in self.answer.active():
            if injection.clear_at <= elapsed:
                self.answer.clear(injection.id, at=elapsed)
        added = []
        while self.next_arrival <= elapsed:
            eligible = self._eligible(targets)
            if not eligible or len(self.answer.active()) >= self.max_concurrent:
                if self.next_arrival <= elapsed:
                    self.next_arrival = elapsed + self._arrival()
                break
            target = self.rng.choice(list(eligible))
            fault = self._pick_fault()
            added.append(self.answer.record(
                fault, target, at=elapsed, ttl_s=self.ttl_s,
                seed=self.rng.randrange(2 ** 31),
                expected_action=self.expected_actions.get(fault)))
            if self.once:
                self.next_arrival = float("inf")
            else:
                self.next_arrival += self._arrival()
        return added

    def storm(self, elapsed: float, targets: dict[str, int], count: int = 3) -> list[Injection]:
        """A correlated burst that still respects concurrency and blast radius."""
        added = []
        for _ in range(count):
            eligible = self._eligible(targets)
            if not eligible or len(self.answer.active()) >= self.max_concurrent:
                break
            target = self.rng.choice(list(eligible))
            fault = self._pick_fault()
            added.append(self.answer.record(
                fault, target, at=elapsed, ttl_s=self.ttl_s,
                seed=self.rng.randrange(2 ** 31),
                expected_action=self.expected_actions.get(fault)))
        return added

    def clear(self, injection_id: str, elapsed: float | None = None):
        return self.answer.clear(injection_id, at=elapsed)

    def active(self) -> list[Injection]:
        return self.answer.active()