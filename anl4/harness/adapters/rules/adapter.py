"""Deterministic baseline harness. It can only read and propose."""

from uuid import uuid4

from anl4.harness.contract.v1 import Finding, HarnessResult, Proposal


class RulesAdapter:
    name = "rules"

    def investigate(self, incident, tools, emit, settings=None, key=None):
        emit = emit or (lambda event_type, data: None)
        emit("log", {"message": "Rules harness started", "incident": incident.incident_id})
        findings: list[Finding] = []
        proposals: list[Proposal] = []
        seen_actions: set[tuple[str, str]] = set()

        def evidence_refs(entity_id):
            refs = [item.evidence_id for item in incident.evidence
                    if item.entity_id in (None, entity_id)]
            try:
                observation = tools.call("get_resource", {"id": entity_id})
            except Exception:  # noqa: BLE001 - a tool failure is not evidence of a fault
                observation = None
            if observation is not None and observation.status == "ok":
                refs.append(observation.evidence_id)
            return refs

        def add(action, target, fault_class, confidence, summary):
            key = (action, target)
            if action not in incident.policy_hint.proposable_actions:
                return
            if len(proposals) >= incident.policy_hint.max_proposals or key in seen_actions:
                return
            refs = evidence_refs(target)
            finding = Finding(
                finding_id=uuid4().hex[:12], root_entity=target, fault_class=fault_class,
                confidence=confidence, summary=summary, evidence_refs=refs)
            findings.append(finding)
            emit("finding", finding.model_dump())
            proposal = Proposal(
                proposal_id=uuid4().hex[:12], action=action, params={"target": target},
                rationale=summary, evidence_refs=refs)
            proposals.append(proposal)
            seen_actions.add(key)
            emit("proposal", proposal.model_dump())

        for symptom in incident.symptoms:
            if symptom.entity_id.startswith("gnb-") and symptom.type in {
                    "probe_failure", "chaos_injection", "gnb_down", "gnb-down"}:
                add("restart_gnb", symptom.entity_id, "gnb_unavailable", 0.8,
                    f"{symptom.entity_id} lost its UE probes; restart the gNodeB.")
            elif symptom.type in {"route_lost", "n6_route_lost", "n6-route-lost"}:
                add("restore_route", symptom.entity_id, "n6_route_lost", 0.75,
                    f"{symptom.entity_id} lost its N6 edge route; restore the route.")
            elif symptom.type in {"edge_down", "edge-down"}:
                add("restart_nf", symptom.entity_id, "edge_unavailable", 0.7,
                    f"{symptom.entity_id} is not answering; restart the edge service.")

        status = "diagnosed" if findings else "undetermined"
        summary = findings[0].summary if findings else "No rule matched the supplied evidence."
        emit("completed", {"status": status, "findings": len(findings),
                           "proposals": len(proposals)})
        return HarnessResult(status=status, findings=findings, proposals=proposals,
                             summary=summary, evidence=incident.evidence)