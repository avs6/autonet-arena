"""The fault catalog: each fault has a distinct, observable signature.

`expected_detectors` is what telemetry should raise; `evidence` names the tool output that
tells the fault apart from its near neighbours; `accepted_actions` are the remediations that
count as correct when scoring. This file is content, and is the specification the
mechanisms, detectors and rules harness are checked against.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FaultSpec:
    id: str
    name: str
    layer: str  # ran | transport | core | subscriber
    target_kind: str  # gnb | cran | upf | edge | amf | ue_block
    description: str
    expected_detectors: tuple[str, ...]
    accepted_actions: tuple[str, ...]
    evidence: str
    tags: tuple[str, ...] = field(default_factory=tuple)


CATALOG: dict[str, FaultSpec] = {spec.id: spec for spec in [
    FaultSpec("gnb-down", "gNodeB powered off", "ran", "gnb",
              "The gNodeB container stops. Its UEs lose radio and the AMF loses the NG association.",
              ("gnb_not_running", "probe_failure"), ("restart_gnb",),
              "gnb_state: container not running; or running with NG down after n2_attempt 'Connection refused' "
              "(it started before the AMF listened)"),
    FaultSpec("n2-sctp-loss", "N2 SCTP blocked", "transport", "gnb",
              "SCTP to the AMF is dropped on the gNodeB's N2 path. The gNodeB runs but cannot "
              "set up NG, so its UEs cannot attach.",
              ("gnb_ng_down", "probe_failure"), ("clear_link_impairment",),
              "gnb_state: running with NG down and n2_attempt not refused (no answer or a timeout); "
              "ping gNodeB->AMF succeeds"),
    FaultSpec("n3-blackhole", "N3 user plane blackholed", "transport", "gnb",
              "GTP-U between the gNodeB and the UPF is dropped. Registration and PDU sessions stay up "
              "but no user traffic passes.",
              ("probe_failure",), ("clear_link_impairment",),
              "ue_state: PDU sessions up and no idle UEs; gnb_state: no lost_session_errors; ping UE->gateway fails"),
    FaultSpec("session-loss", "UE data sessions lost", "ran", "gnb",
              "The gNodeB and its UEs freeze, as when the host sleeps. The UEs stay registered with "
              "their tunnels up, but the gNodeB holds no data session for them.",
              ("probe_failure",), ("restart_gnb",),
              "ue_state: UEs idle with data waiting; or gnb_state: lost_session_errors above 0"),
    FaultSpec("fiber-cut", "C-RAN fronthaul cut", "transport", "cran",
              "Every gNodeB in the C-RAN loses its fronthaul, so all UEs in the C-RAN lose radio.",
              ("probe_failure",), ("clear_link_impairment",),
              "gnb_state: all gNodeBs running with NG up; ping UE->gNodeB fails across the C-RAN"),
    FaultSpec("upf-down", "UPF stopped", "core", "upf",
              "The C-RAN's UPF stops; all user traffic in the C-RAN stops.",
              ("nf_down", "probe_failure"), ("restart_nf",),
              "nf_status: UPF not running"),
    FaultSpec("n4-pfcp-loss", "N4 PFCP blocked", "transport", "upf",
              "PFCP between SMF and UPF is dropped. Established traffic may continue briefly; "
              "new sessions fail and the association is lost.",
              ("pfcp_peer_lost",), ("clear_link_impairment",),
              "pfcp_sessions: peers 0 while the UPF runs"),
    FaultSpec("n6-route-lost", "UPF route to the edge withdrawn", "core", "upf",
              "The UPF loses its route to the edge network. Sessions are up; traffic times out.",
              ("upf_route_missing", "probe_failure"), ("restore_route",),
              "routes(upf): no route to the edge subnet"),
    FaultSpec("edge-down", "Edge application stopped", "core", "edge",
              "The edge application stops. The network is healthy but the service is not.",
              ("nf_down", "probe_failure"), ("restart_nf",),
              "nf_status: edge not running; probes fail with connection refused or unreachable"),
    FaultSpec("n3-latency", "N3 latency degradation", "transport", "gnb",
              "250 ms of delay on the gNodeB's N3 path. Probes still succeed, slowly.",
              ("probe_latency_slo",), ("clear_link_impairment",),
              "probe_status: healthy with latency above the SLO on one gNodeB only"),
    FaultSpec("amf-down", "AMF stopped", "core", "amf",
              "The AMF stops. Established user plane keeps working; gNodeBs only notice when SCTP "
              "times out, and no UE can register or re-attach.",
              ("nf_down",), ("restart_nf",),
              "nf_status: AMF not running while probes stay healthy"),
    FaultSpec("subscriber-deprovisioned", "Subscribers deprovisioned", "subscriber", "ue_block",
              "The UE block's subscriber records are deleted and the UEs re-register.",
              ("registration_failure",), ("reprovision_subscriber",),
              "UE log: Initial Registration failed [PLMN_NOT_ALLOWED]; AMF log: Registration reject [11]",
              ("near-twin",)),
    FaultSpec("wrong-subscriber-key", "Subscriber key mismatch", "subscriber", "ue_block",
              "The UE block's authentication key is changed in the database and the UEs re-register.",
              ("registration_failure",), ("reprovision_subscriber",),
              "UE log: Initial Registration failed [UNSPECIFIED_PROTOCOL_ERROR]; UDM log: Re-synch MAC failed",
              ("near-twin",)),
]}

LAYERS = ("ran", "transport", "core", "subscriber")
FAULT_CLASSES = tuple(CATALOG)


def public_catalog() -> list[dict]:
    return [{"id": spec.id, "name": spec.name, "layer": spec.layer, "target_kind": spec.target_kind,
             "description": spec.description, "expected_detectors": list(spec.expected_detectors),
             "accepted_actions": list(spec.accepted_actions), "evidence": spec.evidence}
            for spec in CATALOG.values()]
