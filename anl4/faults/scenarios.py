"""Run reversible incidents on the isolated managed core and score service impact."""

import random
import time
from datetime import datetime, timezone
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from anl4.domain.models import Slug
from anl4.faults.catalog import MANAGED_CATALOG as OPERATIONS
from anl4.faults.advanced import ADVANCED, run_advanced
from anl4.orchestrator.managed_core import LABEL, ROOT, STACK, address, ng_setup_ready, wait_until


DIRECTORY = ROOT / "scenarios" / "faults"


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fault: str
    target: Slug | Literal["random"]
    delay_s: int = Field(default=0, ge=0, le=20)

    @field_validator("fault")
    @classmethod
    def known_fault(cls, value):
        if value not in OPERATIONS:
            raise ValueError("Unknown managed fault")
        return value


class FaultScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Slug
    title: str = Field(min_length=1, max_length=100)
    group: str = Field(min_length=1, max_length=40)
    faults: list[Step] = Field(min_length=1, max_length=4)
    hold_s: int = Field(default=12, ge=10, le=35)
    expected: Literal["targeted-ue-probe-loss", "protocol-or-resource-signal"] = "targeted-ue-probe-loss"
    scoring: Literal["impact-and-recovery", "evidence-and-recovery"] = "impact-and-recovery"


def read_library():
    scenarios = {}
    for path in sorted(DIRECTORY.glob("*.yaml")):
        for row in yaml.safe_load(path.read_bytes()):
            scenario = FaultScenario.model_validate(row)
            if scenario.id in scenarios:
                raise ValueError(f"Duplicate scenario ID: {scenario.id}")
            scenarios[scenario.id] = scenario
    return scenarios


def resolve(scenario, design, seed, scope=None):
    rng = random.Random(seed)
    sites = {site["id"]: site for site in design["sites"]}
    cells = {cell["id"]: (site, cell) for site in sites.values() for cell in site["cells"]}
    result = []
    for step in scenario.faults:
        kind = OPERATIONS[step.fault][1]
        if kind == "region":
            if scope or step.target not in {"managed-region", "random"}:
                raise ValueError("Registration storm targets the managed region")
            result.append((step, None, "managed-region", list(cells)))
            continue
        targets = sites if kind == "site" else cells
        if scope:
            if scope not in sites:
                raise ValueError("Unknown C-RAN scope")
            targets = {key: val for key, val in targets.items() if
                       (key == scope if kind == "site" else val[0]["id"] == scope)}
        if step.target == "random":
            if not targets:
                raise ValueError("No candidate targets in the selected scope")
            target = rng.choice(sorted(targets))
        else:
            target = step.target
        if target not in targets:
            raise ValueError(f"{step.fault} cannot target {target} in this scope")
        site = sites[target] if kind == "site" else cells[target][0]
        impacted = [cell["id"] for cell in site["cells"]] if kind == "site" else [target]
        result.append((step, site, target, impacted))
    if len({(step.fault, target) for step, _, target, _ in result}) != len(result):
        raise ValueError("A scenario cannot repeat the same fault on the same target")
    if any(step.fault in ADVANCED for step, *_ in result) and len(result) != 1:
        raise ValueError("Protocol and capacity checks run individually to keep their evidence attributable")
    return result


def prepare(core, step, site, target):
    """Return the injection and inverse without permitting user-supplied commands."""
    fault = step.fault
    if fault in {"upf-down", "gnb-down", "edge-down"}:
        suffix = {"upf-down": "upf", "gnb-down": "gnb", "edge-down": "edge"}[fault]
        container = core.get(f"{target}-{suffix}")
        if container.status != "running":
            raise RuntimeError(f"{target} is already down")
        return lambda: container.stop(timeout=2), container.start

    if fault in {"fiber-cut", "n3-blackhole"}:
        link = "fronthaul" if fault == "fiber-cut" else "n3"
        network = core.client.networks.get(core.name(f"{site['id']}-{link}"))
        if network.attrs.get("Labels", {}).get(LABEL) != STACK:
            raise RuntimeError("Target network is outside the managed lab")
        endpoints = []
        for index, cell in enumerate(site["cells"]):
            key = cell["id"]
            if fault == "fiber-cut" or key == target:
                endpoints.append((core.get(f"{key}-gnb"), address(site[link], 20 + index), key))

        def detach():
            for container, _, _ in endpoints:
                network.disconnect(container)

        def attach():
            for container, ip, alias in endpoints:
                container.reload()
                if network.name not in container.attrs["NetworkSettings"]["Networks"]:
                    network.connect(container, ipv4_address=ip, aliases=[alias])

        return detach, attach

    if fault == "n6-route-lost":
        box = core.get(f"{target}-upf")
        prefix, gateway = site["edge"], address(site["n6"], 2)
    elif fault == "return-route-lost":
        box = core.get(f"{target}-router")
        prefix, gateway = core.design["pool"], address(site["n6"], 10)
    else:
        raise ValueError(f"Unsupported fault {fault}")
    route = ["ip", "route"]
    current = core.execute(box, [*route, "show", "exact", prefix])
    if f"{prefix} via {gateway}" not in current:
        raise RuntimeError(f"The expected route to {prefix} through {gateway} is missing before injection")
    return (
        lambda: core.execute(box, [*route, "del", prefix, "via", gateway]),
        lambda: core.execute(box, [*route, "replace", prefix, "via", gateway]),
    )


def run_scenario(core, scenario, seed, scope, update):
    resolved = resolve(scenario, core.design, seed, scope)
    baseline = core.sample()
    if baseline["healthy"] != baseline["total"]:
        raise RuntimeError("All managed UE probes must be healthy before running a scenario")
    if resolved[0][0].fault in ADVANCED:
        return run_advanced(core, scenario, seed, resolved[0], baseline, update)
    expected = {key for _, _, _, targets in resolved for key in targets}
    mitigations = []
    observed = set()
    ledger = []
    detected_after = None
    first_injection = None
    started = time.monotonic()
    first_fault = None

    def event(kind, **details):
        update({"at": datetime.now(timezone.utc).isoformat(), "event": kind, **details})

    def observe():
        nonlocal detected_after
        snapshot = core.sample()
        impacted = {cell["id"] for cell in snapshot["cells"] if cell["healthy"] < cell["expected"]}
        for cell in sorted(impacted - observed):
            event("UE probe incident", cell=cell)
            if detected_after is None and first_injection is not None:
                detected_after = time.monotonic() - first_injection
        observed.update(impacted)

    try:
        for step, site, target, affected in resolved:
            deadline = started + step.delay_s
            while time.monotonic() < deadline:
                observe()
                time.sleep(min(1, max(0, deadline - time.monotonic())))
            inject, clear = prepare(core, step, site, target)
            mitigations.append((step, target, clear))
            if first_injection is None:
                first_injection = time.monotonic()
            inject()
            entry = {"fault_id": f"{len(ledger) + 1}", "fault": step.fault, "target": target,
                     "expected_cells": affected, "expected_symptoms": scenario.expected,
                     "injected_at": datetime.now(timezone.utc).isoformat()}
            ledger.append(entry)
            event("Fault applied", fault=step.fault, target=target)
        deadline = time.monotonic() + scenario.hold_s
        while time.monotonic() < deadline:
            observe()
            time.sleep(1)
    except Exception as error:
        first_fault = error
    finally:
        cleanup_errors = []
        for step, target, clear in reversed(mitigations):
            try:
                clear()
                for entry in ledger:
                    if entry["fault"] == step.fault and entry["target"] == target:
                        entry["cleared_at"] = datetime.now(timezone.utc).isoformat()
                event("Fault cleared", fault=step.fault, target=target)
            except Exception as error:
                cleanup_errors.append(f"{step.fault} at {target}: {error}")
        if cleanup_errors:
            raise RuntimeError("Could not clear: " + "; ".join(cleanup_errors)) from first_fault
        # A restarted UPF has lost its in-memory PFCP sessions. Reattach the affected UEs.
        applied = {(entry["fault"], entry["target"]) for entry in ledger}
        reattach = set()
        restart_gnbs = set()
        for step, site, target, keys in resolved:
            if (step.fault, target) not in applied:
                continue
            if step.fault == "upf-down":
                upf = core.get(f"{target}-upf")
                pfcp = address(core.design["core"], 40 + core.design["sites"].index(site))
                wait_until(lambda: core.pfcp_ready(upf, pfcp), f"PFCP recovery for {target}", timeout=35)
                reattach.update(keys)
            elif step.fault == "gnb-down":
                gnb = core.get(f"{target}-gnb")
                wait_until(lambda: ng_setup_ready(gnb), f"NG Setup recovery for {target}", timeout=35)
                reattach.update(keys)
            elif step.fault in {"fiber-cut", "n3-blackhole"}:
                # Rebind the gNodeB sockets after Docker recreates the interface.
                restart_gnbs.update(keys)
                reattach.update(keys)
        for key in sorted(restart_gnbs):
            gnb = core.get(f"{key}-gnb")
            gnb.restart(timeout=2)
            wait_until(lambda: ng_setup_ready(gnb), f"NG Setup recovery for {key}", timeout=35)
        for key in sorted(reattach):
            core.restart_ue(key)
    if first_fault:
        raise first_fault
    def recovered():
        return core.sample()["healthy"] == baseline["total"]

    try:
        wait_until(recovered, "first UE probe recovery", timeout=15)
    except RuntimeError:
        for cell in core.sample()["cells"]:
            if cell["id"] in expected and cell["healthy"] < cell["expected"]:
                event("Retried UE attach", cell=cell["id"])
                core.restart_ue(cell["id"])
        wait_until(recovered, "UE probe recovery", timeout=50)
    event("Recovery verified", healthy=baseline["total"])
    return {"scenario_id": scenario.id, "seed": seed, "passed": observed == expected, "expected_cells": sorted(expected),
            "detected_cells": sorted(observed), "false_positives": sorted(observed - expected),
            "missed": sorted(expected - observed), "detect_s": detected_after,
            "recovered_ues": baseline["total"], "answer_key": ledger}
