"""Runtime state for incidents, chaos, actions and autonomy."""

from __future__ import annotations

import json
import time
from pathlib import Path

import yaml

from anl4.assurance.chaos import ChaosScheduler
from anl4.assurance.executor import (
    ActionCatalog, ActionSpec, AuditLog, AutonomyPolicy, Executor,
)
from anl4.assurance.incidents import IncidentStore, Symptom
from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import InventoryDocument
from anl4.domain.profile import load_profile
from anl4.orchestrator.managed_core import ManagedCore, ng_setup_ready


ROOT = Path(__file__).resolve().parents[2]
DESIGNS = ROOT / ".anl4-runtime" / "deployments"


class AssuranceState:
    def __init__(self, stack: str = "anl4-inventory", profile: str = "laptop",
                 document: InventoryDocument | None = None, design=None):
        self.stack = stack
        self.profile = profile
        self._document = document
        self._design = design
        self.store = IncidentStore()
        self.audit = AuditLog()
        self.policy = AutonomyPolicy(default_level=3)
        self.catalog = ActionCatalog()
        self._register_actions()
        self.executor = Executor(self.catalog, self.audit, revision=lambda: 0)
        self.scheduler = ChaosScheduler()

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
        return self.store.observe(symptoms, self.document())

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

        self.catalog.register(ActionSpec(
            name="restart_nf", target_kind="network_function", certified=False,
            preconditions=[lambda params: "target missing" if not params.get("target") else True,
                           managed_ready],
            apply=restart_nf, verify=verify_nf, rollback=lambda params: None))