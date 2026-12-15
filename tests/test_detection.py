import pytest

from anl4.detection import correlator as correlation
from anl4.detection.correlator import Correlator
from anl4.detection.detectors import evaluate
from anl4.incidents.store import IncidentStore
from anl4.topology.generator import expand, load_spec

UES = "cran-1-gnb-1-ues"
FAILING = {"running": True, "tunnels": 8, "expected": 8, "healthy": 0}
HEALTHY = {"running": True, "tunnels": 8, "expected": 8, "healthy": 8, "latency_ms": 20}


@pytest.fixture
def topology():
    return expand(load_spec("laptop-3cran"))


@pytest.fixture
def correlator(tmp_path):
    return Correlator(IncidentStore(tmp_path / "incidents.json"))


def test_detectors_need_two_of_three_fresh_samples():
    kinds = {UES: "ue_block"}
    assert not evaluate(kinds, [{UES: HEALTHY}, {UES: HEALTHY}, {UES: FAILING}])
    assert ("probe_failure", UES) in evaluate(kinds, [{UES: HEALTHY}, {UES: FAILING}, {UES: FAILING}])
    stale = {**FAILING, "stale": True}
    assert not evaluate(kinds, [{UES: stale}, {UES: stale}, {UES: stale}])


def test_registration_failure_needs_the_ue_reject_line():
    kinds = {UES: "ue_block"}
    missing = {"running": True, "tunnels": 0, "expected": 8, "healthy": 0}
    rejected = {**missing, "reject": "Initial Registration failed [PLMN_NOT_ALLOWED]"}
    assert ("registration_failure", UES) in evaluate(kinds, [{UES: rejected}] * 3)
    fired = evaluate(kinds, [{UES: missing}] * 4)
    assert ("pdu_session_missing", UES) in fired and ("registration_failure", UES) not in fired


def test_a_gnb_and_its_ues_form_one_incident_scoped_to_the_gnb(topology, correlator):
    correlator.update(topology, {("gnb_not_running", "cran-1-gnb-1"): "", ("probe_failure", UES): ""})
    [incident] = correlator.store.open()
    assert incident.scope == "cran-1-gnb-1" and len(incident.symptoms) == 2


def test_symptoms_on_every_gnb_of_a_cran_scope_to_the_cran(topology, correlator):
    gnbs = [g.id for g in topology.children("cran-1", "gnb")]
    correlator.update(topology, {("probe_failure", f"{gnb}-ues"): "" for gnb in gnbs})
    [incident] = correlator.store.open()
    assert incident.scope == "cran-1"


def test_unrelated_crans_open_separate_incidents_and_resolve_when_quiet(topology, correlator, monkeypatch):
    correlator.update(topology, {("probe_failure", UES): "", ("upf_route_missing", "cran-3-upf"): ""})
    assert sorted(i.scope for i in correlator.store.open()) == ["cran-1-gnb-1-ues", "cran-3-upf"]
    monkeypatch.setattr(correlation, "RESOLVE_AFTER_S", 0)
    correlator.update(topology, {})
    assert not correlator.store.open()
