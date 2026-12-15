from anl4.lab.deployer import desired, plan
from anl4.topology.generator import expand, load_spec


def _running(specs):
    return {spec.key: spec.fingerprint for spec in specs}


def test_reapplying_the_same_topology_changes_nothing():
    nets, specs = desired(expand(load_spec("laptop-3cran")))
    result = plan(nets, specs, _running(specs), {net.key: net.cidr for net in nets})
    assert not result["create"] and not result["recreate"] and not result["remove"]


def test_scaling_one_cran_recreates_only_its_ue_and_probe_containers():
    spec = load_spec("laptop-3cran")
    nets, before = desired(expand(spec))
    scaled = spec.model_copy(update={"crans": [c.model_copy(update={"ues_per_gnb": 6}) if c.id == "cran-3" else c
                                               for c in spec.crans]})
    nets2, after = desired(expand(scaled))
    result = plan(nets2, after, _running(before), {net.key: net.cidr for net in nets})
    assert not result["create"] and not result["remove"]
    assert result["recreate"] and all(key.startswith("cran-3-gnb-") and key.endswith(("-ues", "-probe"))
                                      for key in result["recreate"])


def test_removing_a_cran_removes_its_containers_and_networks():
    spec = load_spec("laptop-3cran")
    nets, specs = desired(expand(spec))
    smaller = spec.model_copy(update={"crans": spec.crans[:2]})
    nets2, specs2 = desired(expand(smaller))
    result = plan(nets2, specs2, _running(specs), {net.key: net.cidr for net in nets})
    assert result["remove"] and all(key.startswith("cran-3") for key in result["remove"])
    assert set(result["recreate"]) == {"amf", "smf"}  # their configs list the served TACs and UPFs
