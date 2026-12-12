"""Conformance kit: validate a harness against the v1 contract on recorded cases."""

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from uuid import uuid4

from anl4.harness.contract.v1 import (
    Budget, EvidenceItem, HarnessResult, Impact, IncidentEnvelope, PolicyHint,
    Scope, Symptom, ToolResult,
)


def _now():
    return datetime.now(timezone.utc)


@dataclass
class Case:
    name: str
    envelope: IncidentEnvelope
    expected_status: str
    expected_actions: list[str]


class FakeTools:
    def __init__(self, budget: int = 25):
        self.budget = budget
        self.calls = 0
        self.issued: set[str] = set()

    def call(self, tool: str, params: dict) -> ToolResult:
        self.calls += 1
        evidence_id = f"ev-tool-{uuid4().hex[:8]}"
        if self.calls > self.budget:
            return ToolResult(evidence_id=evidence_id, tool=tool, status="budget_exhausted")
        self.issued.add(evidence_id)
        return ToolResult(evidence_id=evidence_id, tool=tool, status="ok",
                          data={"id": params.get("id"), "kind": "resource"})


def _envelope(name, symptom_type, entity_id, proposable, evidence_status="ok"):
    opened = _now()
    return IncidentEnvelope(
        incident_id=f"conf-{name}",
        opened_at=opened.isoformat(),
        deadline=(opened + timedelta(minutes=3)).isoformat(),
        symptoms=[Symptom(symptom_id=f"sym-{name}", type=symptom_type,
                          entity_id=entity_id, first_seen=opened.isoformat(),
                          detail="recorded conformance fixture")],
        scope=Scope(entity_ids=[entity_id]),
        impact=Impact(ues_affected=3, ues_total_in_scope=3, sites_affected=1),
        evidence=[EvidenceItem(evidence_id=f"ev-{name}", source="recorded",
                               entity_id=entity_id, observed_at=opened.isoformat(),
                               status=evidence_status,
                               data={"fixture": name})],
        budget=Budget(wall_seconds=60, max_tool_calls=10),
        policy_hint=PolicyHint(proposable_actions=proposable, max_proposals=2),
    )


def cases() -> list[Case]:
    return [
        Case("gnb-down", _envelope("gnb-down", "probe_failure", "gnb-west-1",
                                   ["restart_gnb", "restore_route"]),
             "diagnosed", ["restart_gnb"]),
        Case("route-lost", _envelope("route-lost", "route_lost", "cran-west",
                                     ["restore_route"]),
             "diagnosed", ["restore_route"]),
        Case("ambiguous", _envelope("ambiguous", "unknown_signal", "edge-probe",
                                    ["restart_gnb"]),
             "undetermined", []),
    ]


def _validate(case: Case, result: HarnessResult, events, tools: FakeTools) -> list[str]:
    errors = []
    if result.status != case.expected_status:
        errors.append(f"status {result.status} != {case.expected_status}")
    scope = set(case.envelope.scope.entity_ids)
    allowed = set(case.envelope.policy_hint.proposable_actions)
    evidence_ids = {item.evidence_id for item in case.envelope.evidence} | tools.issued
    for finding in result.findings:
        if finding.root_entity not in scope:
            errors.append(f"finding root {finding.root_entity} is outside the scope")
        if not set(finding.evidence_refs) <= evidence_ids:
            errors.append("finding cites unknown evidence")
    for proposal in result.proposals:
        if proposal.action not in allowed:
            errors.append(f"proposal action {proposal.action} is not allowed")
        target = proposal.params.get("target")
        if target not in scope:
            errors.append(f"proposal target {target} is outside the scope")
        if not set(proposal.evidence_refs) <= evidence_ids:
            errors.append("proposal cites unknown evidence")
    if len(result.proposals) > case.envelope.policy_hint.max_proposals:
        errors.append("proposal count exceeds the policy hint")
    actions = {proposal.action for proposal in result.proposals}
    for expected in case.expected_actions:
        if expected not in actions:
            errors.append(f"missing expected action {expected}")
    event_types = {event_type for event_type, _ in events}
    if event_types - {"log", "tool", "finding", "proposal", "completed", "failed"}:
        errors.append(f"unknown event types: {event_types}")
    if "completed" not in event_types:
        errors.append("no completed event")
    if tools.calls > case.envelope.budget.max_tool_calls:
        errors.append("tool budget exceeded")
    return errors


def run_conformance(adapter) -> dict:
    report = {"adapter": getattr(adapter, "name", "unknown"), "passed": True, "cases": []}
    for case in cases():
        tools = FakeTools(case.envelope.budget.max_tool_calls)
        events = []
        try:
            result = adapter.investigate(
                case.envelope, tools, lambda event_type, data: events.append((event_type, data)))
            result = HarnessResult.model_validate(result)
            errors = _validate(case, result, events, tools)
        except Exception as error:  # noqa: BLE001 - a crash is a failed case
            errors = [f"raised {type(error).__name__}: {error}"]
        report["cases"].append({"name": case.name, "passed": not errors, "errors": errors})
        report["passed"] = report["passed"] and not errors
    return report


def adapter_for(name: str):
    if name == "rules":
        from anl4.harness.adapters.rules.adapter import RulesAdapter
        return RulesAdapter()
    raise ValueError(f"Unknown harness adapter: {name}")


def available_adapters() -> list[str]:
    return ["rules"]


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Run the harness conformance kit")
    parser.add_argument("--adapter", default="rules")
    args = parser.parse_args()
    report = run_conformance(adapter_for(args.adapter))
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)