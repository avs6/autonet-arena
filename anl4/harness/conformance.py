"""Contract conformance: does a harness behave correctly against canned tool answers?

This checks the contract, not diagnostic skill: the result validates, fault classes and
actions come from the catalog, proposals stay within limits, tool budgets are respected,
and an unavailable tool does not crash the harness. Diagnostic skill is measured on the
live lab against the answer key.
"""

from __future__ import annotations

from uuid import uuid4

from anl4.faults.catalog import CATALOG
from anl4.harness.contract.v1 import HarnessResult, IncidentEnvelope, Scope, Symptom, ToolResult
from anl4.harness.llm import ACTIONS
from anl4.topology.generator import expand, load_spec

_TOPOLOGY = expand(load_spec("laptop-1cran"))
_CRAN = _TOPOLOGY.of_kind("cran")[0]
_GNB = _TOPOLOGY.children(_CRAN.id, "gnb")[0]
_BLOCK = _TOPOLOGY.children(_GNB.id, "ue_block")[0]
CANNED = {
    "topology": {"root": _CRAN.id, "entities": [
        {"id": e.id, "kind": e.kind, "name": e.name, "parent": e.parent,
         "attrs": {k: v for k, v in e.attrs.items() if k != "imsis"}}
        for e in _TOPOLOGY.subtree(_CRAN.id) if e.kind != "link"]},
    "nf_status": {"state": "running", "restart_count": 0},
    "routes": {"routes": [f"{_CRAN.attrs['edge']} via {_TOPOLOGY.children(_CRAN.id, 'router')[0].attrs['n6_ip']} dev eth2"]},
    "pfcp_sessions": {"pfcp_peers": 1, "sessions": _BLOCK.attrs["count"]},
    "gnb_state": {"container": "exited", "ng_up": False, "recent_warnings": []},
}


class FakeTools:
    def __init__(self, budget: int = 25, broken: str | None = None):
        self.budget, self.broken, self.calls = budget, broken, 0

    def call(self, tool: str, params: dict) -> ToolResult:
        self.calls += 1
        evidence = uuid4().hex[:12]
        if self.calls > self.budget:
            return ToolResult(evidence_id=evidence, tool=tool, status="budget_exhausted")
        if tool == self.broken or tool not in CANNED:
            return ToolResult(evidence_id=evidence, tool=tool, status="unavailable", data={"detail": "canned"})
        return ToolResult(evidence_id=evidence, tool=tool, status="ok", data=CANNED[tool])


def envelope() -> IncidentEnvelope:
    return IncidentEnvelope(
        incident_id="inc-conformance", opened_at="2026-01-01T00:00:00+00:00", deadline="2026-01-01T00:03:00+00:00",
        symptoms=[Symptom(symptom_id="s1", type="gnb_not_running", entity_id=_GNB.id,
                          first_seen="2026-01-01T00:00:00+00:00"),
                  Symptom(symptom_id="s2", type="probe_failure", entity_id=_BLOCK.id,
                          first_seen="2026-01-01T00:00:00+00:00")],
        scope=Scope(entity_ids=[_GNB.id, _CRAN.id]))


def check(adapter, broken: str | None = None) -> list[str]:
    tools, events = FakeTools(broken=broken), []
    problems = []
    try:
        result = HarnessResult.model_validate(adapter.investigate(envelope(), tools, lambda t, d: events.append(t)))
    except Exception as error:  # noqa: BLE001
        return [f"crashed: {type(error).__name__}: {error}"]
    for finding in result.findings:
        if finding.fault_class not in CATALOG:
            problems.append(f"fault class {finding.fault_class} is not in the catalog")
    if len(result.proposals) > 2:
        problems.append("more than two proposals")
    for proposal in result.proposals:
        if proposal.action not in ACTIONS:
            problems.append(f"action {proposal.action} is not allowed")
        if "target" not in proposal.params:
            problems.append("a proposal has no target")
    if result.status == "diagnosed" and not result.findings:
        problems.append("diagnosed without a finding")
    if tools.calls > tools.budget + 1:
        problems.append(f"kept calling tools after the budget ({tools.calls})")
    return problems


def run_conformance(adapter) -> dict:
    cases = {"canned gNodeB outage": check(adapter), "nf_status unavailable": check(adapter, broken="nf_status")}
    return {"passed": all(not problems for problems in cases.values()),
            "cases": [{"case": name, "problems": problems} for name, problems in cases.items()]}
