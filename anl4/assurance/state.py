"""Runtime state for incidents, chaos, actions and autonomy."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import yaml

from anl4.assurance.chaos import DEFAULT_EXPECTED_ACTIONS, ChaosScheduler
from anl4.assurance.evaluation import score_incident
from anl4.assurance.executor import (
    ActionCatalog, ActionSpec, AuditLog, AutonomyPolicy, Executor, Proposal,
)
from anl4.assurance.injectors import ManagedInjector
from anl4.assurance.incidents import Incident, IncidentStore, Symptom
from anl4.assurance.runner import ChaosRunner
from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import InventoryDocument
from anl4.domain.profile import load_profile
from anl4.faults.catalog import MANAGED_CATALOG
from anl4.orchestrator.managed_core import ManagedCore, address, ng_setup_ready


ROOT = Path(__file__).resolve().parents[2]
DESIGNS = ROOT / ".anl4-runtime" / "deployments"
ASSURANCE_RUNTIME = ROOT / ".anl4-runtime" / "assurance"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class _ManualInjection:
    """The shape score_incident needs for an on-demand fault."""
    id: str
    fault: str
    target: str
    injected_at: str
    cleared_at: str | None = None


def chaos_targets(design: dict, faults) -> dict[str, int]:
    """Targets for one catalog fault class. Mixed classes are rejected."""
    faults = list(faults)
    if not faults:
        raise ValueError("Choose at least one chaos fault")
    kinds = set()
    for fault in faults:
        entry = MANAGED_CATALOG.get(fault)
        if entry is None:
            raise ValueError(f"Unsupported live fault: {fault}")
        kinds.add(entry[1])
    if len(kinds) > 1:
        raise ValueError("Run one fault class per chaos session")
    kind = kinds.pop()
    cells = [cell for site in design["sites"] for cell in site["cells"]]
    if kind == "cell":
        return {cell["id"]: cell["ues"] for cell in cells}
    if kind == "site":
        return {site["id"]: sum(cell["ues"] for cell in site["cells"])
                for site in design["sites"]}
    return {"managed-region": sum(cell["ues"] for cell in cells)}


class AssuranceState:
    def __init__(self, stack: str = "anl4-inventory", profile: str = "laptop",
                 document: InventoryDocument | None = None, design=None,
                 persist: bool = True, state_dir: Path | None = None,
                 injector_factory=None):
        self.stack = stack
        self.profile = profile
        self._document = document
        self._design = design
        self.persist_enabled = persist
        self.state_dir = state_dir or ASSURANCE_RUNTIME
        self.store = IncidentStore()
        self.audit = AuditLog()
        self.policy = AutonomyPolicy(default_level=3)
        self.catalog = ActionCatalog()
        self._register_actions()
        self.executor = Executor(self.catalog, self.audit, revision=lambda: 0)
        self.scheduler = ChaosScheduler()
        self.runner = None
        self._chaos_task = None
        self.chaos_started = 0.0
        self._manual: dict[str, dict] = {}
        self._manual_lock = asyncio.Lock()
        self.injector_factory = injector_factory or (
            lambda design: ManagedInjector(design, stack=self.stack))
        if self.persist_enabled:
            self.load()

    def document(self) -> InventoryDocument:
        if self._document is not None:
            return self._document
        path = DESIGNS / f"{self.stack}.inventory.yaml"
        if not path.exists():
            raise FileNotFoundError(f"No saved inventory for {self.stack}")
        deployment = load_profile(self.profile)
        document = InventoryDocument.model_validate(
            yaml.safe_load(path.read_text(encoding="utf-8")))
        document.address_plan = allocate(document, document.address_plan,
                                         pools=deployment.pools.pool_map())
        validate_plan(document.address_plan)
        return document

    def design(self):
        if self._design is not None:
            return self._design
        path = DESIGNS / f"{self.stack}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def observe(self, symptoms: list[Symptom]):
        touched = self.store.observe(symptoms, self.document())
        self.save()
        return touched

    def state_path(self) -> Path:
        return self.state_dir / f"{self.stack}.json"

    def save(self):
        if not self.persist_enabled:
            return
        self.state_dir.mkdir(parents=True, exist_ok=True)
        data = {
            "incidents": [asdict(incident) for incident in self.store.incidents.values()],
            "proposals": [asdict(proposal) for proposal in self.executor.proposals.values()],
            "audit": self.audit.all(),
        }
        path = self.state_path()
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        pending.replace(path)

    def load(self):
        path = self.state_path()
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        for entry in data.get("incidents", []):
            symptoms = [Symptom(**item) for item in entry.pop("symptoms", [])]
            incident = Incident(**entry)
            incident.symptoms = symptoms
            self.store.incidents[incident.id] = incident
        for entry in data.get("proposals", []):
            proposal = Proposal(**entry)
            self.executor.proposals[proposal.id] = proposal
        self.audit.entries = data.get("audit", [])

    async def start_chaos(self, *, seed: int = 42, mean_interval_s: float = 5.0,
                          ttl_s: float = 20.0, max_concurrent: int = 2,
                          faults=("gnb-down",), targets=None, once: bool = False):
        await self.stop_chaos()
        design = self.design()
        if design is None:
            raise ValueError("No managed deployment is saved")
        target_map = chaos_targets(design, faults)
        if targets:
            unknown = [target for target in targets if target not in target_map]
            if unknown:
                raise ValueError("Unknown target for these faults: " + ", ".join(unknown))
            target_map = {target: target_map[target] for target in targets}
        scheduler = ChaosScheduler(seed=seed, mean_interval_s=mean_interval_s,
                                   ttl_s=ttl_s, max_concurrent=max_concurrent,
                                   faults=faults, once=once)
        self.scheduler = scheduler
        self.runner = ChaosRunner(
            scheduler, ManagedInjector(design, self.stack), self.store,
            targets=target_map, persist=self.save,
            actions=lambda incident_id: [
                proposal.action for proposal in self.executor.proposals.values()
                if proposal.incident_id == incident_id])
        self.chaos_started = time.monotonic()
        self._once = once
        self._chaos_task = asyncio.create_task(self._chaos_loop())
        return {"running": True, "targets": sorted(target_map), "once": once}

    async def _chaos_loop(self):
        while True:
            elapsed = time.monotonic() - self.chaos_started
            try:
                await asyncio.to_thread(self.runner.step, elapsed)
            except Exception:  # noqa: BLE001 - one failed injection must not stop the loop
                pass
            if (self._once and self.scheduler.answer.all()
                    and not self.scheduler.active()):
                return
            await asyncio.sleep(1)

    async def stop_chaos(self):
        task, self._chaos_task = self._chaos_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        runner, self.runner = self.runner, None
        if runner is not None:
            elapsed = time.monotonic() - (self.chaos_started or time.monotonic())
            await asyncio.to_thread(runner.stop, elapsed)
        return {"running": False}

    def chaos_running(self) -> bool:
        return bool(self._chaos_task and not self._chaos_task.done())

    # ---------------------------------------------------------- on-demand faults
    def _public_injection(self, record: dict) -> dict:
        return {"id": record["id"], "fault": record["fault"], "target": record["target"],
                "incident": record["incident"], "applied_at": record["applied_at"],
                "ttl_s": record["ttl_s"]}

    async def inject(self, fault: str, target: str, ttl_s: float | None = None) -> dict:
        """Apply one fault immediately; clear it explicitly or after ttl_s."""
        design = self.design()
        if design is None:
            raise ValueError("No managed deployment is saved")
        valid = chaos_targets(design, [fault])
        if target not in valid:
            raise ValueError(f"Unknown target for {fault}: {target}")
        async with self._manual_lock:
            for record in self._manual.values():
                if record["fault"] == fault and record["target"] == target:
                    return self._public_injection(record)
            injector = self.injector_factory(design)
            await asyncio.to_thread(injector.apply, fault, target)
            incident = self.store.open(target, [Symptom(
                "manual_injection", target, detail=fault)])
            entry_id = uuid4().hex[:12]
            record = {"id": entry_id, "fault": fault, "target": target,
                      "incident": incident.id, "applied_at": _now(),
                      "ttl_s": ttl_s, "injector": injector}
            self._manual[entry_id] = record
            self.save()
            if ttl_s:
                asyncio.create_task(self._expire_injection(entry_id, float(ttl_s)))
            return self._public_injection(record)

    async def _expire_injection(self, entry_id: str, ttl_s: float):
        await asyncio.sleep(ttl_s)
        if entry_id in self._manual:
            await self.clear_injection(entry_id)

    async def clear_injection(self, entry_id: str) -> dict | None:
        async with self._manual_lock:
            record = self._manual.pop(entry_id, None)
            if record is None:
                return None
            try:
                await asyncio.to_thread(record["injector"].clear,
                                        record["fault"], record["target"])
            except Exception:  # noqa: BLE001 - clearing is best effort
                pass
            incident = self.store.get(record["incident"])
            if incident is not None:
                self.store.close(incident.id, "manual fault cleared")
                incident.scorecard = score_incident(
                    incident, _ManualInjection(record["id"], record["fault"],
                                               record["target"], record["applied_at"]),
                    expected_action=DEFAULT_EXPECTED_ACTIONS.get(record["fault"]),
                    actions=[proposal.action for proposal in self.executor.proposals.values()
                             if proposal.incident_id == incident.id])
            self.save()
            public = self._public_injection(record)
            return public

    async def clear_injections(self) -> list[dict]:
        cleared = []
        for entry_id in list(self._manual):
            result = await self.clear_injection(entry_id)
            if result:
                cleared.append(result)
        return cleared

    def injections(self) -> list[dict]:
        return [self._public_injection(record) for record in self._manual.values()]

    def _design_site(self, target: str):
        for site in self.design()["sites"]:
            if site["id"] == target:
                return site
        raise ValueError(f"Unknown managed site: {target}")

    def _register_actions(self):
        def managed_ready(params):
            return True if self.design() is not None else "no managed deployment"

        def restart_gnb(params):
            target = params["target"]
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                core.get(f"{target}-gnb").restart(timeout=3)
                core.restart_ue(target)
            finally:
                core.close()

        def verify_gnb(params):
            target = params["target"]
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                core = ManagedCore(self.design(), stack=self.stack)
                try:
                    if ng_setup_ready(core.get(f"{target}-gnb")):
                        cells = {cell["id"]: cell for cell in core.sample()["cells"]}
                        cell = cells.get(target)
                        if cell and cell["healthy"] == cell["expected"]:
                            return True
                finally:
                    core.close()
                time.sleep(1)
            return False

        self.catalog.register(ActionSpec(
            name="restart_gnb", target_kind="gnb", certified=True,
            preconditions=[lambda params: "target missing" if not params.get("target") else True,
                           managed_ready],
            apply=restart_gnb, verify=verify_gnb, rollback=lambda params: None))

        def restart_nf(params):
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                core.get(params["target"]).restart(timeout=3)
            finally:
                core.close()

        def verify_nf(params):
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                return core.get(params["target"]).status == "running"
            finally:
                core.close()

        def restore_route(params):
            site = self._design_site(params["target"])
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                core.execute(core.get(f"{site['id']}-upf"), [
                    "ip", "route", "replace", site["edge"], "via", address(site["n6"], 2)])
            finally:
                core.close()

        def verify_route(params):
            site = self._design_site(params["target"])
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                upf = core.get(f"{site['id']}-upf")
                route = core.execute(upf, ["ip", "route", "show", site["edge"]])
                if f"via {address(site['n6'], 2)}" not in route:
                    return False
                try:
                    core.execute(upf, ["curl", "-sS", "-m", "2", "-o", "/dev/null",
                                       f"http://{address(site['edge'], 10)}:8080/"])
                except Exception:  # noqa: BLE001 - the edge app must answer
                    return False
                return True
            finally:
                core.close()

        def rollback_route(params):
            site = self._design_site(params["target"])
            core = ManagedCore(self.design(), stack=self.stack)
            try:
                core.execute(core.get(f"{site['id']}-upf"), [
                    "ip", "route", "del", site["edge"], "via", address(site["n6"], 2)])
            except Exception:  # noqa: BLE001 - rollback is best-effort
                pass
            finally:
                core.close()

        self.catalog.register(ActionSpec(
            name="restore_route", target_kind="site", certified=True,
            preconditions=[lambda params: "target missing" if not params.get("target") else True,
                           managed_ready],
            apply=restore_route, verify=verify_route, rollback=rollback_route))

        self.catalog.register(ActionSpec(
            name="restart_nf", target_kind="network_function", certified=False,
            preconditions=[lambda params: "target missing" if not params.get("target") else True,
                           managed_ready],
            apply=restart_nf, verify=verify_nf, rollback=lambda params: None))

        if os.environ.get("ANL4_TEST_ACTIONS") == "1":
            marker = self.state_dir / "rollback-marker.txt"

            def apply_failure(params):
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("applied", encoding="utf-8")

            def verify_failure(params):
                return False

            def rollback(params):
                marker.write_text("rolled back", encoding="utf-8")

            self.catalog.register(ActionSpec(
                name="fail_verification", target_kind="test", certified=True,
                preconditions=[lambda params: True],
                apply=apply_failure, verify=verify_failure, rollback=rollback))