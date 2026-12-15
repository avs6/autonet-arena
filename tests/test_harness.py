from datetime import datetime
"""The rules harness on canned tool answers, and the gateway's scope and budget."""

from uuid import uuid4

from anl4.harness.ladder import ladder, parse
from anl4.harness.contract.v1 import IncidentEnvelope, Scope, Symptom, ToolResult, ToolSpec
from anl4.harness.conformance import run_conformance
from anl4.harness.gateway import GatewayClient, Provider, ToolGateway
from anl4.harness.rules import RulesHarness
from anl4.harness.tools import n2_attempt
from anl4.topology.generator import expand, load_spec

TOPOLOGY = expand(load_spec("laptop-3cran"))


class Lab:
    """Canned tool answers for a healthy cran-2 unless overridden."""

    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.calls = []

    def call(self, tool, params):
        self.calls.append(tool)
        entity = params.get("entity_id") or params.get("from_id")
        data = self.overrides.get((tool, entity)) or self.default(tool, params)
        return ToolResult(evidence_id=uuid4().hex[:8], tool=tool, status="ok", data=data)

    def default(self, tool, params):
        if tool == "topology":
            return {"entities": [{"id": e.id, "kind": e.kind, "name": e.name, "parent": e.parent,
                                  "attrs": e.attrs} for e in TOPOLOGY.subtree(params["entity_id"])]}
        if tool == "nf_status":
            return {"state": "running"}
        if tool == "routes":
            return {"routes": [f"{TOPOLOGY.get('cran-2').attrs['edge']} via 10.61.6.2 dev eth2"]}
        if tool == "pfcp_sessions":
            return {"pfcp_peers": 1, "sessions": 8}
        if tool == "gnb_state":
            return {"container": "running", "ng_up": True, "recent_warnings": []}
        if tool == "ping":
            return {"reachable": True}
        if tool == "ue_state":
            return {"recent_errors": []}
        return {}


def envelope(*symptoms, scope=("cran-2-gnb-1", "cran-2")):
    return IncidentEnvelope(incident_id="i", opened_at="2026-01-01T00:00:00+00:00", deadline="2026-01-01T00:05:00+00:00",
                            symptoms=[Symptom(symptom_id=str(n), type=t, entity_id=e, first_seen="2026-01-01T00:00:00+00:00")
                                      for n, (t, e) in enumerate(symptoms)], scope=Scope(entity_ids=list(scope)))


def diagnose(lab, *symptoms, **kwargs):
    result = RulesHarness().investigate(envelope(*symptoms, **kwargs), lab, lambda kind, data: None)
    finding = result.findings[0] if result.findings else None
    return (finding.fault_class, finding.root_entity) if finding else None, result


def test_rules_harness_tells_near_twins_apart_from_ue_logs():
    symptom = ("registration_failure", "cran-2-gnb-1-ues")
    unknown = Lab({("ue_state", "cran-2-gnb-1-ues"): {"recent_errors": ["Initial Registration failed [PLMN_NOT_ALLOWED]"]}})
    bad_key = Lab({("ue_state", "cran-2-gnb-1-ues"): {"recent_errors": ["UNSPECIFIED_PROTOCOL_ERROR"]}})
    assert diagnose(unknown, symptom)[0] == ("subscriber-deprovisioned", "cran-2-gnb-1-ues")
    assert diagnose(bad_key, symptom)[0] == ("wrong-subscriber-key", "cran-2-gnb-1-ues")


def test_rules_harness_localises_a_missing_route_and_proposes_the_catalog_action():
    edge = TOPOLOGY.get("cran-2").attrs["edge"]
    lab = Lab({("routes", "cran-2-upf"): {"routes": ["default via 10.61.6.1 dev eth0"]}})
    found, result = diagnose(lab, ("probe_failure", "cran-2-gnb-1-ues"), ("upf_route_missing", "cran-2-upf"),
                             scope=("cran-2",))
    assert found == ("n6-route-lost", "cran-2-upf") and edge
    assert [(p.action, p.params["target"]) for p in result.proposals] == [("restore_route", "cran-2-upf")]


def test_rules_harness_separates_tunnel_loss_from_radio_loss():
    class TunnelLost(Lab):
        def default(self, tool, params):
            if tool == "ping":
                return {"reachable": params["to"] != "gateway"}
            return super().default(tool, params)

    symptom = ("probe_failure", "cran-2-gnb-1-ues")
    assert diagnose(TunnelLost(), symptom)[0] == ("n3-blackhole", "cran-2-gnb-1")
    idle = TunnelLost({("ue_state", "cran-2-gnb-1-ues"): {"idle_ues": 8, "recent_errors": []}})
    dropping = TunnelLost({("gnb_state", "cran-2-gnb-1"): {"container": "running", "ng_up": True, "lost_session_errors": 5}})
    some_idle = Lab({("ue_state", "cran-2-gnb-1-ues"): {"idle_ues": 2, "recent_errors": []}})  # the pinged UE works
    for lab in (idle, dropping, some_idle):
        found, result = diagnose(lab, symptom)
        assert found == ("session-loss", "cran-2-gnb-1")
        assert [(p.action, p.params["target"]) for p in result.proposals] == [("restart_gnb", "cran-2-gnb-1")]


def test_rules_harness_restarts_a_refused_gnb_but_clears_a_blocked_n2_path():
    trying = "[sctp] [info] Trying to establish SCTP connection... (amf:38412)"
    failed = "[sctp] [error] Connecting to amf:38412 failed. SCTP could not connect: "
    up = "[sctp] [info] SCTP connection established (amf:38412)"
    later = "[rrc] [debug] UE[1] new signal detected"
    refused, timed_out = failed + "Connection refused", failed + "Connection timed out"
    for log, expected in (([trying, up, trying, refused, later], ("gnb-down", "restart_gnb")),
                          ([trying, refused, trying, later], ("n2-sctp-loss", "clear_link_impairment")),  # blocked since
                          ([trying, timed_out], ("n2-sctp-loss", "clear_link_impairment")),
                          ([trying, up, later], ("n2-sctp-loss", "clear_link_impairment")),
                          ([], ("n2-sctp-loss", "clear_link_impairment"))):
        lab = Lab({("gnb_state", "cran-2-gnb-1"): {"container": "running", "ng_up": False, "n2_attempt": n2_attempt(log)}})
        found, result = diagnose(lab, ("gnb_ng_down", "cran-2-gnb-1"))
        assert found == (expected[0], "cran-2-gnb-1")
        assert [(p.action, p.params["target"]) for p in result.proposals] == [(expected[1], "cran-2-gnb-1")]


def test_rules_harness_passes_conformance():
    assert run_conformance(RulesHarness())["passed"]


def test_gateway_enforces_scope_and_budget():
    spec = ToolSpec(name="nf_status", description="")
    gateway = ToolGateway({"nf_status": Provider(spec, lambda params: {"ok": True})})
    client = GatewayClient(gateway, gateway.issue("i", {"cran-1-upf"}, max_calls=1))
    assert client.call("nf_status", {"entity_id": "cran-2-upf"}).status == "out_of_scope"
    assert client.call("nf_status", {"entity_id": "cran-1-upf"}).status == "ok"
    assert client.call("nf_status", {"entity_id": "cran-1-upf"}).status == "budget_exhausted"


def test_ladder_marks_unanswered_requests_and_merges_repeats():
    def log(*lines):  # (seconds, text) as Docker writes them
        return "\n".join(f"2026-01-01T00:00:{at:06.3f}000000Z {text}" for at, text in lines)

    peers = {"10.0.0.1": "gnb-a", "10.0.0.2": "upf-a"}
    messages = parse("gnb", "gnb-a", log((1, "[ngap] Sending NG Setup Request"), (1.1, "[ngap] NG Setup Response received"),
                                         (9, "[ngap] Sending NG Setup Request")), peers)
    messages += parse("amf", "nf-amf", log((5, "gNB-N2[10.0.0.1] connection refused!!!"), (5, "gNB-N2[10.9.9.9] connection refused!!!")), peers)
    messages += parse("smf", "nf-smf", log((6, "[7] LOCAL  No Reponse. Give up! for step 1 type 50 peer [10.0.0.2]:8805")), peers)
    messages += parse("ue", "gnb-a", log(*((2 + n / 10, f"[99970000000000{n}|nas] Sending Service Request due to [X]") for n in range(3)),
                                         (3, "[999700000000001|nas] Service Accept received")), peers)
    rows = ladder(messages, [{"at": "2026-01-01T00:00:07+00:00", "note": "n", "kind": "symptom"}],
                  datetime.fromisoformat("2026-01-01T00:00:30+00:00"))["rows"]
    assert [(row.get("name", "note"), row.get("state"), row.get("count")) for row in rows] == [
        ("NG Setup Request", "ok", 1), ("NG Setup Response", "ok", 1), ("Service Request", "missing", 2),
        ("Service Request", "ok", 1), ("Service Accept", "ok", 1), ("N2 association lost", "failed", 1),
        ("PFCP Session Establishment Request", "missing", 1), ("note", None, None), ("NG Setup Request", "missing", 1)]
    assert [row["entity"] for row in rows if row.get("protocol") in ("SCTP", "PFCP")] == ["gnb-a", "upf-a"]


def test_a_harness_that_found_nothing_looks_again_when_a_symptom_arrives(runtime, monkeypatch):
    monkeypatch.setattr("anl4.runtime.SETTLE_S", 0)
    topology, missing = runtime.topology(), ("pdu_session_missing", "cran-2-gnb-1-ues")
    looks = []

    def run(incident_id, name, propose):
        looks.append((name, propose))
        if len(looks) == 2:  # arrives while the first look is still running
            runtime.correlator.update(topology, {missing: "", ("pfcp_peer_lost", "cran-2-upf"): ""})
        return {"findings": ["found"] if name == "second" or len(looks) > 2 else []}

    monkeypatch.setattr(runtime, "run_harness", run)
    runtime.correlator.on_open = lambda incident: None
    incident = runtime.correlator.update(topology, {missing: ""})[0]
    runtime._investigate_all(incident, ["first", "second"])
    assert looks == [("first", True), ("second", False), ("first", True)]
