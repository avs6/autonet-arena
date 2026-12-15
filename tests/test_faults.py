from anl4.faults.catalog import CATALOG
from anl4.faults.engine import plan_chaos
from anl4.faults.mechanisms import MECHANISMS, valid_targets
from anl4.detection.detectors import DETECTOR_NAMES
from anl4.topology.generator import expand, load_spec

ACTIONS = {"restart_gnb", "restart_nf", "restore_route", "clear_link_impairment", "reprovision_subscriber"}


def test_every_fault_has_a_mechanism_known_detectors_actions_and_targets():
    topology = expand(load_spec("laptop-3cran"))
    assert set(CATALOG) == set(MECHANISMS)
    for fault, spec in CATALOG.items():
        assert set(spec.expected_detectors) <= set(DETECTOR_NAMES), fault
        assert set(spec.accepted_actions) <= ACTIONS, fault
        assert valid_targets(topology, fault), fault


def test_chaos_schedule_is_seeded_and_never_stacks_faults_on_one_target():
    targets = {"gnb-down": ["a", "b"], "n3-latency": ["a", "b"]}
    first = plan_chaos(7, 900, 30, list(targets), targets, ttl_s=60)
    assert first == plan_chaos(7, 900, 30, list(targets), targets, ttl_s=60)
    assert first != plan_chaos(8, 900, 30, list(targets), targets, ttl_s=60)
    busy: dict[str, float] = {}
    for step in first:
        assert step["at_s"] >= busy.get(step["target"], 0), step
        busy[step["target"]] = step["at_s"] + step["ttl_s"]
