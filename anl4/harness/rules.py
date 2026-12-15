"""Baseline harness: a fixed troubleshooting procedure over the read-only tools.

It sees what any harness sees: the incident envelope (symptom types, entities, scope) and
tool results. It never sees fault names. Its decision procedure is the honest floor an AI
harness must beat.
"""

from __future__ import annotations

from uuid import uuid4

from anl4.faults.catalog import CATALOG
from anl4.harness.contract.v1 import Finding, HarnessResult, IncidentEnvelope, Proposal

ACTION_FOR = {fault: spec.accepted_actions[0] for fault, spec in CATALOG.items()}


class Investigation:
    def __init__(self, client, emit):
        self.client = client
        self.emit = emit
        self.evidence: list[str] = []

    def call(self, tool, **params) -> dict | None:
        result = self.client.call(tool, params)
        self.emit("tool", {"tool": tool, "params": params, "status": result.status,
                           "evidence_id": result.evidence_id})
        if result.status != "ok":
            return None
        self.evidence.append(result.evidence_id)
        return result.data


def _result(fault: str | None, root: str, summary: str, evidence: list[str], confidence=0.9) -> HarnessResult:
    if fault is None:
        return HarnessResult(status="undetermined", summary=summary)
    finding = Finding(finding_id=f"f-{uuid4().hex[:8]}", root_entity=root, fault_class=fault,
                      confidence=confidence, summary=summary, evidence_refs=evidence[-6:])
    proposal = Proposal(proposal_id=f"p-{uuid4().hex[:8]}", action=ACTION_FOR[fault], params={"target": root},
                        rationale=summary, evidence_refs=evidence[-3:])
    return HarnessResult(status="diagnosed", findings=[finding], proposals=[proposal], summary=summary)


class RulesHarness:
    name = "rules"

    def investigate(self, envelope: IncidentEnvelope, client, emit) -> HarnessResult:
        inv = Investigation(client, emit)
        scope = envelope.scope.entity_ids[0]
        types = {symptom.type for symptom in envelope.symptoms}
        # scope.entity_ids = [incident scope, enclosing C-RAN] (or just the region/core).
        container = envelope.scope.entity_ids[-1]
        entities = (inv.call("topology", entity_id=container) or {"entities": []})["entities"]
        by_kind: dict[str, list[dict]] = {}
        for item in entities:
            by_kind.setdefault(item["kind"], []).append(item)

        # 1. Core network functions.
        if "core" in {item["kind"] for item in entities} or scope in {"region", "core"} or any(
                symptom.entity_id.startswith("nf-") for symptom in envelope.symptoms):
            core = (inv.call("topology", entity_id="core") or {}).get("entities", [])
            amf_id = next((item["id"] for item in core if item["attrs"].get("nf_type") == "amf"), None)
            amf = inv.call("nf_status", entity_id=amf_id) if amf_id else None
            if amf and amf["state"] != "running":
                return _result("amf-down", amf_id, "The AMF container is not running.", inv.evidence)

        # 2. Per-C-RAN user-plane functions.
        for upf in by_kind.get("upf", []):
            status = inv.call("nf_status", entity_id=upf["id"])
            if status and status["state"] != "running":
                return _result("upf-down", upf["id"], f"{upf['name']} is not running.", inv.evidence)
        for edge in by_kind.get("edge", []):
            status = inv.call("nf_status", entity_id=edge["id"])
            if status and status["state"] != "running":
                return _result("edge-down", edge["id"], f"{edge['name']} is not running.", inv.evidence)
        for upf in by_kind.get("upf", []):
            cran = next((item for item in entities if item["id"] == upf["parent"]), None)
            routes = inv.call("routes", entity_id=upf["id"])
            edge_subnet = (cran or {}).get("attrs", {}).get("edge")
            if routes and edge_subnet and not any(line.startswith(edge_subnet) for line in routes["routes"]):
                return _result("n6-route-lost", upf["id"],
                               f"{upf['name']} has no route to the edge subnet {edge_subnet}.", inv.evidence)
            pfcp = inv.call("pfcp_sessions", entity_id=upf["id"])
            if pfcp and pfcp.get("pfcp_peers") == 0:
                return _result("n4-pfcp-loss", upf["id"], f"{upf['name']} is running with no PFCP peer.",
                               inv.evidence)

        # 3. gNodeBs.
        gnbs = by_kind.get("gnb", [])
        refused = []  # gNodeBs the AMF refused, and which did not try again
        dropping = set()  # gNodeBs that hold no session for traffic they receive
        for gnb in gnbs:
            state = inv.call("gnb_state", entity_id=gnb["id"])
            if state and state["container"] != "running":
                return _result("gnb-down", gnb["id"], f"{gnb['name']} is not running.", inv.evidence)
            if state and state["ng_up"] is False and "refused" in (state.get("n2_attempt") or ""):
                # An answer came back, so N2 is not blocked: the gNodeB started before the AMF listened.
                refused.append(gnb)
            elif state and state["ng_up"] is False:
                return _result("n2-sctp-loss", gnb["id"],
                               f"{gnb['name']} is running but NG is not up.", inv.evidence)
            if state and state.get("lost_session_errors"):
                dropping.add(gnb["id"])
        if refused:
            names = ", ".join(gnb["name"] for gnb in refused)
            summary = f"Running without NG after the AMF refused the connection: {names}."
            result = _result("gnb-down", refused[0]["id"], summary, inv.evidence)
            # A host that restarts every container can leave several behind: propose the restart for each.
            result.proposals += [_result("gnb-down", gnb["id"], summary, inv.evidence).proposals[0]
                                 for gnb in refused[1:2]]
            return result

        # 4. Subscribers.
        if "registration_failure" in types or "pdu_session_missing" in types:
            for symptom in envelope.symptoms:
                if symptom.type not in {"registration_failure", "pdu_session_missing"}:
                    continue
                ue = inv.call("ue_state", entity_id=symptom.entity_id)
                text = " ".join((ue or {}).get("recent_errors", []))
                if "PLMN_NOT_ALLOWED" in text or "Registration reject [11]" in text:
                    return _result("subscriber-deprovisioned", symptom.entity_id,
                                   "UEs are rejected as unknown subscribers (PLMN_NOT_ALLOWED).", inv.evidence)
                if "PROTOCOL_ERROR" in text or "MAC" in text:
                    return _result("wrong-subscriber-key", symptom.entity_id,
                                   "UE registration fails in authentication.", inv.evidence)

        # 5. Latency only.
        if types == {"probe_latency_slo"}:
            block = envelope.symptoms[0].entity_id
            probes = inv.call("probe_status", entity_id=block)
            gnb = (probes or {}).get("ue_blocks", [{}])[0].get("gnb")
            if gnb:
                return _result("n3-latency", gnb, "Probes succeed with latency above the SLO on one gNodeB.",
                               inv.evidence, 0.8)

        # 6. User-plane path: localise with pings.
        if "probe_failure" in types:
            failing = [symptom.entity_id for symptom in envelope.symptoms if symptom.type == "probe_failure"]
            radio_lost, tunnel_lost, sessions_lost = [], [], []
            for block in failing:
                parent = next((item["parent"] for item in entities if item["id"] == block), None)
                if not parent:
                    continue
                radio = inv.call("ping", from_id=block, to=parent)
                if radio and not radio["reachable"]:
                    radio_lost.append(parent)
                    continue
                # Idle UEs with data waiting, or a gNodeB without their sessions. Checked before the
                # gateway ping, which uses one UE's tunnel and misses a block that lost only some.
                ue = inv.call("ue_state", entity_id=block)
                if parent in dropping or (ue or {}).get("idle_ues"):
                    sessions_lost.append(parent)
                    continue
                tunnel = inv.call("ping", from_id=block, to="gateway")
                if tunnel and not tunnel["reachable"]:
                    tunnel_lost.append(parent)
            cran = next((item for item in entities if item["kind"] == "cran"), None)
            if radio_lost and cran and len(set(radio_lost)) == len(gnbs) and len(gnbs) > 1:
                return _result("fiber-cut", cran["id"],
                               "UEs cannot reach any gNodeB in the C-RAN over fronthaul.", inv.evidence)
            if sessions_lost:
                result = _result("session-loss", sessions_lost[0],
                                 f"UEs are registered, but {', '.join(sessions_lost)} lost some or all of their data sessions.",
                                 inv.evidence)
                # A host that slept loses them on every gNodeB at once: propose the restart for each.
                result.proposals += [_result("session-loss", other, result.summary, inv.evidence).proposals[0]
                                     for other in sessions_lost[1:]]
                return result
            if tunnel_lost:
                return _result("n3-blackhole", tunnel_lost[0],
                               "UEs reach the gNodeB but nothing passes their GTP tunnel to the UPF.",
                               inv.evidence, 0.8)
            if radio_lost:
                return _result("fiber-cut", cran["id"] if cran else radio_lost[0],
                               "UEs cannot reach their gNodeB over fronthaul.", inv.evidence, 0.6)

        return _result(None, scope, "No rule matched the evidence.", inv.evidence)
