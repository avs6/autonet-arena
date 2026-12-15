"""Detectors: pure functions from a short window of signals to symptoms.

A detector fires when its condition holds in at least `need` of the last `window` samples
(debounce). It sees only telemetry. The detector names are the vocabulary the fault catalog
uses in `expected_detectors`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

LATENCY_SLO_MS = 150


@dataclass(frozen=True)
class Detector:
    name: str
    kinds: tuple[str, ...]
    condition: Callable[[dict], bool]
    describe: Callable[[dict], str]
    need: int = 2
    window: int = 3


def _failing(signal: dict) -> bool:
    return (signal.get("running") is True and not signal.get("stale")
            and signal.get("tunnels", 0) > 0 and signal.get("healthy", 0) < signal.get("tunnels", 0))


def _missing_sessions(signal: dict) -> bool:
    return (signal.get("running") is True and not signal.get("stale")
            and signal.get("tunnels", 0) < signal.get("expected", 0))


DETECTORS: list[Detector] = [
    Detector("probe_failure", ("ue_block",), _failing,
             lambda s: f"{s.get('tunnels', 0) - s.get('healthy', 0)} of {s.get('tunnels', 0)} UE probes failing"),
    Detector("probe_latency_slo", ("ue_block",),
             lambda s: (s.get("running") is True and s.get("healthy", 0) > 0
                        and (s.get("latency_ms") or 0) > LATENCY_SLO_MS),
             lambda s: f"median probe latency {s.get('latency_ms')} ms > {LATENCY_SLO_MS} ms"),
    Detector("registration_failure", ("ue_block",),
             lambda s: _missing_sessions(s) and bool(s.get("reject")),
             lambda s: f"{s.get('expected', 0) - s.get('tunnels', 0)} UEs without a session; UE log: "
                       f"{s.get('reject')}"),
    Detector("pdu_session_missing", ("ue_block",),
             lambda s: _missing_sessions(s) and not s.get("reject"),
             lambda s: f"{s.get('tunnels', 0)} of {s.get('expected', 0)} UE sessions up", need=3, window=4),
    Detector("gnb_not_running", ("gnb",), lambda s: s.get("running") is False,
             lambda s: "gNodeB container is not running"),
    Detector("gnb_ng_down", ("gnb",), lambda s: s.get("running") is True and s.get("ng_up") is False,
             lambda s: "gNodeB is running but NG is not up"),
    Detector("nf_down", ("nf", "upf", "edge", "router"), lambda s: s.get("running") is False,
             lambda s: "function is not running"),
    Detector("pfcp_peer_lost", ("upf",), lambda s: s.get("running") is True and s.get("pfcp_peers") == 0,
             lambda s: "UPF has no PFCP peer"),
    Detector("upf_route_missing", ("upf",), lambda s: s.get("running") is True and s.get("route_ok") is False,
             lambda s: "UPF has no route to the edge network"),
]
DETECTOR_NAMES = tuple(detector.name for detector in DETECTORS)


def evaluate(kind_of: dict[str, str], history: list[dict[str, dict]]) -> dict[tuple[str, str], str]:
    """Return {(detector, entity_id): detail} for every detector firing on the given history.

    `history` is a list of whole samples (entity id -> signal), oldest first.
    """
    firing = {}
    if not history:
        return firing
    for entity_id, kind in kind_of.items():
        for detector in DETECTORS:
            if kind not in detector.kinds:
                continue
            window = [sample.get(entity_id) for sample in history[-detector.window:]]
            hits = [signal for signal in window if signal and detector.condition(signal)]
            if len(hits) >= detector.need:
                firing[(detector.name, entity_id)] = detector.describe(hits[-1])
    return firing
