"""Inject and clear faults, run chaos and scenarios, and keep the answer key.

The engine's only output is the answer key (`Run.injections`). It never writes to the
incident store or the signal store. Harness tools have no access to it.
"""

from __future__ import annotations

import json
import random
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import yaml

from anl4.config import CONFIG, ROOT
from anl4.faults.catalog import CATALOG
from anl4.faults.mechanisms import MECHANISMS, valid_targets


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Injection:
    id: str
    run_id: str
    fault: str
    target: str
    injected_at: str
    ttl_s: float
    expires: float
    cleared_at: str | None = None
    cleared_by: str | None = None
    error: str | None = None

    @property
    def active(self) -> bool:
        return self.cleared_at is None and self.error is None


@dataclass
class Run:
    id: str
    kind: str  # manual | chaos | scenario
    started_at: str
    params: dict = field(default_factory=dict)
    ended_at: str | None = None
    injections: list[Injection] = field(default_factory=list)

    @property
    def open(self) -> bool:
        return self.ended_at is None


def run_from(data: dict) -> Run:
    data = dict(data)
    data["injections"] = [Injection(**item) for item in data.get("injections", [])]
    return Run(**data)


def repaired_by(topology, injections: list[Injection], fix_target: str, action: str) -> list[str]:
    """Injections a verified `action` on `fix_target` repairs: the fault must accept that action as
    its fix, and sit on the same entity or one beneath it (a link fix on a C-RAN repairs link
    impairments on its gNodeBs, not a lost route on its UPF). Never on an entity above it."""
    def at_or_below(entity_id: str) -> bool:
        while entity_id:
            if entity_id == fix_target:
                return True
            entity = next((e for e in topology.entities if e.id == entity_id), None)
            entity_id = entity.parent if entity else None
        return False
    return [injection.id for injection in injections if injection.active and at_or_below(injection.target)
            and action in CATALOG[injection.fault].accepted_actions]


def plan_chaos(seed: int, duration_s: float, mean_interval_s: float, faults: list[str],
               targets: dict[str, list[str]], ttl_s: float) -> list[dict]:
    """A seeded Poisson schedule: [{at_s, fault, target, ttl_s}]. Pure and deterministic.

    One fault per target at a time: an arrival whose window overlaps an earlier one on the
    same target is skipped.
    """
    rng = random.Random(seed)
    schedule, busy, at = [], {}, rng.expovariate(1 / mean_interval_s)
    while at < duration_s:
        fault = rng.choice(sorted(faults))
        options = targets.get(fault) or []
        if options:
            target = rng.choice(sorted(options))
            if busy.get(target, -1) <= at:
                schedule.append({"at_s": round(at, 1), "fault": fault, "target": target, "ttl_s": ttl_s})
                busy[target] = at + ttl_s + 15
        at += rng.expovariate(1 / mean_interval_s)
    return schedule


class FaultEngine:
    def __init__(self, lab_factory, topology_provider, root: Path | None = None, on_change=lambda: None):
        self.lab_factory = lab_factory
        self.topology = topology_provider
        self.root = Path(root or CONFIG.runtime_dir / "runs")
        self.root.mkdir(parents=True, exist_ok=True)
        self.on_change = on_change
        self.lock = threading.RLock()
        self.runs: dict[str, Run] = {}
        for path in self.root.glob("*.json"):
            run = run_from(json.loads(path.read_text(encoding="utf-8")))
            self.runs[run.id] = run
        self._stop = threading.Event()
        self._program: threading.Thread | None = None
        self._reaper = threading.Thread(target=self._reap, daemon=True)
        self._reaper.start()

    # ---- persistence -------------------------------------------------------------------
    def _save(self, run: Run):
        (self.root / f"{run.id}.json").write_text(json.dumps(asdict(run)), encoding="utf-8")
        self.on_change()

    def list_runs(self) -> list[Run]:
        return sorted(self.runs.values(), key=lambda run: run.started_at, reverse=True)

    def open_run(self, kind: str | None = None) -> Run | None:
        return next((run for run in self.list_runs() if run.open and (kind is None or run.kind == kind)), None)

    def start_run(self, kind: str, params: dict | None = None) -> Run:
        with self.lock:
            for run in self.runs.values():
                if run.open:
                    self.end_run(run.id)
            run = Run(id=f"run-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid4().hex[:4]}", kind=kind,
                      started_at=now_iso(), params=params or {})
            self.runs[run.id] = run
            self._save(run)
            return run

    def end_run(self, run_id: str) -> Run:
        with self.lock:
            run = self.runs[run_id]
            if run.kind != "manual":
                self._stop.set()
            for injection in run.injections:
                if injection.active:
                    self.clear(injection.id, by="run-end")
            run.ended_at = run.ended_at or now_iso()
            self._save(run)
            return run

    # ---- inject and clear --------------------------------------------------------------
    def active(self) -> list[Injection]:
        return [item for run in self.runs.values() for item in run.injections if item.active]

    def find(self, injection_id: str) -> Injection | None:
        return next((item for run in self.runs.values() for item in run.injections if item.id == injection_id), None)

    def inject(self, fault: str, target: str, ttl_s: float = 300, run: Run | None = None) -> Injection:
        if fault not in CATALOG:
            raise ValueError(f"Unknown fault {fault}")
        topology = self.topology()
        if topology is None:
            raise ValueError("No topology is deployed")
        if target not in valid_targets(topology, fault):
            raise ValueError(f"{target} is not a valid target for {fault}")
        if any(item.target == target for item in self.active()):
            raise ValueError(f"{target} already has an active fault")
        with self.lock:
            run = run or self.open_run() or self.start_run("manual")
            injection = Injection(id=f"inj-{uuid4().hex[:8]}", run_id=run.id, fault=fault, target=target,
                                  injected_at=now_iso(), ttl_s=ttl_s, expires=time.time() + ttl_s)
            run.injections.append(injection)
        try:
            with self.lab_factory() as lab:
                MECHANISMS[fault].apply(lab, topology, target)
        except Exception as error:  # noqa: BLE001 - a failed apply is recorded, then undone
            injection.error = f"{type(error).__name__}: {error}"
            try:
                with self.lab_factory() as lab:
                    MECHANISMS[fault].clear(lab, topology, target)
            except Exception:  # noqa: BLE001
                pass
        self._save(run)
        if injection.error:
            raise RuntimeError(injection.error)
        return injection

    def clear(self, injection_id: str, by: str = "operator") -> Injection | None:
        injection = self.find(injection_id)
        if injection is None or not injection.active:
            return injection
        topology = self.topology()
        with self.lab_factory() as lab:
            MECHANISMS[injection.fault].clear(lab, topology, injection.target)
        injection.cleared_at, injection.cleared_by = now_iso(), by
        self._save(self.runs[injection.run_id])
        return injection

    def clear_all(self) -> int:
        cleared = 0
        for injection in self.active():
            self.clear(injection.id)
            cleared += 1
        return cleared

    def repaired(self, fix_target: str, action: str) -> list[str]:
        """A verified fix on `fix_target` repaired the active faults on it or below it.

        Clears them now (the mechanism's clear is idempotent) instead of leaving them
        "active" until their TTL, so the console stops showing a fault that is gone.
        """
        topology = self.topology()
        if topology is None:
            return []
        cleared = []
        for injection_id in repaired_by(topology, self.active(), fix_target, action):
            try:
                self.clear(injection_id, by=f"fixed:{action}")
                cleared.append(injection_id)
            except Exception as error:  # noqa: BLE001 - recorded on the injection
                found = self.find(injection_id)
                if found:
                    found.error = f"clear after fix failed: {error}"
        return cleared

    def _reap(self):
        while True:
            time.sleep(1)
            for injection in self.active():
                if time.time() >= injection.expires:
                    try:
                        self.clear(injection.id, by="ttl")
                    except Exception as error:  # noqa: BLE001
                        injection.error = f"clear failed: {error}"

    # ---- programs: chaos and scenarios -------------------------------------------------
    def program_running(self) -> bool:
        return bool(self._program and self._program.is_alive())

    def start_chaos(self, seed: int = 42, duration_s: float = 600, mean_interval_s: float = 90,
                    faults: list[str] | None = None, ttl_s: float = 120) -> Run:
        topology = self.topology()
        if topology is None:
            raise ValueError("No topology is deployed")
        faults = faults or list(CATALOG)
        targets = {fault: valid_targets(topology, fault) for fault in faults}
        schedule = plan_chaos(seed, duration_s, mean_interval_s, faults, targets, ttl_s)
        run = self.start_run("chaos", {"seed": seed, "duration_s": duration_s,
                                       "mean_interval_s": mean_interval_s, "faults": faults, "ttl_s": ttl_s,
                                       "planned": len(schedule)})
        self._launch(run, schedule, duration_s)
        return run

    def start_scenario(self, name: str) -> Run:
        path = ROOT / "scenarios" / f"{name}.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        schedule = [{"ttl_s": data.get("ttl_s", 180), **step} for step in data.get("steps", [])]
        duration = data.get("duration_s") or max((step["at_s"] + step["ttl_s"] for step in schedule), default=0)
        run = self.start_run("scenario", {"scenario": name, "description": data.get("description", ""),
                                          "duration_s": duration})
        self._launch(run, schedule, duration)
        return run

    def _launch(self, run: Run, schedule: list[dict], duration_s: float):
        self._stop = threading.Event()
        stop = self._stop

        def program():
            started = time.monotonic()
            for step in schedule:
                while time.monotonic() - started < step["at_s"]:
                    if stop.wait(0.5):
                        return
                try:
                    target = step.get("target", 0)
                    if isinstance(target, int):  # an index into the fault's valid targets
                        targets = valid_targets(self.topology(), step["fault"])
                        target = targets[target % len(targets)]
                    self.inject(step["fault"], target, step["ttl_s"], run=run)
                except Exception as error:  # noqa: BLE001 - a skipped step is recorded on the run
                    run.params.setdefault("skipped", []).append({**step, "reason": str(error)})
                    self._save(run)
            while time.monotonic() - started < duration_s and not stop.wait(1):
                pass
            while any(item.active for item in run.injections) and not stop.wait(1):
                pass
            if run.open:
                self.end_run(run.id)

        self._program = threading.Thread(target=program, daemon=True)
        self._program.start()

    def stop_program(self) -> Run | None:
        run = next((item for item in self.list_runs() if item.open and item.kind != "manual"), None)
        if run:
            self.end_run(run.id)
        return run
