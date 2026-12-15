from ipaddress import ip_address

import pytest

from anl4.config import Limits
from anl4.topology.generator import expand, load_spec
from anl4.topology.models import CranSpec, TopologySpec


def test_expansion_is_deterministic_and_scaling_ues_changes_only_ue_entities():
    spec = load_spec("laptop-3cran")
    first, second = expand(spec), expand(spec)
    assert first.model_dump() == second.model_dump()
    bigger = spec.model_copy(update={"crans": [cran.model_copy(update={"ues_per_gnb": 6}) if i == 2 else cran
                                               for i, cran in enumerate(spec.crans)]})
    changed = {e.id for e in expand(bigger).entities} ^ {e.id for e in first.entities}
    differing = {e.id for e in expand(bigger).entities
                 if first.has(e.id) and first.get(e.id).attrs != e.attrs}
    assert not changed
    assert differing and all(first.get(item).kind == "ue_block" for item in differing)


def test_no_two_entities_share_an_address_or_imsi():
    topology = expand(load_spec("demo-6cran"))
    addresses, imsis = [], []
    for entity in topology.entities:
        for key, value in entity.attrs.items():
            if (key.endswith("_ip") or key == "ip") and key not in {"amf_ip", "gnb_fh_ip"}:
                addresses.append((entity.attrs.get("container") or entity.id, key, ip_address(value)))
        imsis += entity.attrs.get("imsis", [])
    # One container may expose the same address under two names, but two containers may not share one.
    owners = {}
    for owner, _, address in addresses:
        assert owners.setdefault(address, owner) == owner, f"{address} is used twice"
    assert len(imsis) == len(set(imsis)) == 6 * 2 * 8


def test_limits_are_enforced():
    spec = TopologySpec(name="big", crans=[CranSpec(id=f"cran-{i}", gnbs=2, ues_per_gnb=8) for i in range(1, 5)])
    with pytest.raises(ValueError, match="gNodeBs"):
        expand(spec, Limits(max_crans=6, max_gnbs=6, max_ues=120, max_ues_per_gnb=60))


def test_lca_and_cran_lookup():
    topology = expand(load_spec("laptop-3cran"))
    gnbs = topology.children("cran-1", "gnb")
    assert topology.lca([g.id for g in gnbs]) == "cran-1"
    assert topology.lca([gnbs[0].id, "cran-2-upf"]) == "region"
    assert topology.cran_of(f"{gnbs[0].id}-ues").id == "cran-1"
