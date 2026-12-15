"""Expand a TopologySpec into a Topology.

This is the only place where entity IDs, names, IMSIs, TACs, coordinates and IP
addresses are derived. The output is deterministic for a given spec.
"""

from __future__ import annotations

from ipaddress import IPv4Network
from pathlib import Path

import yaml

from anl4.config import CONFIG, Limits
from anl4.topology.cities import CITIES, SECTORS
from anl4.topology.models import Entity, Topology, TopologySpec

CORE_NFS = ("nrf", "scp", "ausf", "udm", "udr", "nssf", "bsf", "pcf", "amf", "smf")
# Fixed host offsets inside each subnet.
DB_HOST, NF_BASE, UPF_PFCP_BASE, GNB_N2_BASE = 10, 20, 40, 100
ROUTER_HOST, SERVER_HOST, GNB_HOST_BASE, UE_HOST_BASE = 2, 10, 20, 100


def host(network: IPv4Network, offset: int) -> str:
    return str(network.network_address + offset)


def load_spec(path: str | Path) -> TopologySpec:
    path = Path(path)
    if not path.exists() and not path.suffix:
        path = CONFIG.topologies_dir / f"{path}.yaml"
    return TopologySpec.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def check_limits(spec: TopologySpec, limits: Limits) -> None:
    gnbs = sum(cran.gnbs for cran in spec.crans)
    ues = sum(cran.gnbs * cran.ues_per_gnb for cran in spec.crans)
    problems = []
    if len(spec.crans) > limits.max_crans:
        problems.append(f"{len(spec.crans)} C-RANs exceeds the limit of {limits.max_crans}")
    if gnbs > limits.max_gnbs:
        problems.append(f"{gnbs} gNodeBs exceeds the limit of {limits.max_gnbs}")
    if ues > limits.max_ues:
        problems.append(f"{ues} UEs exceeds the limit of {limits.max_ues}")
    if any(cran.ues_per_gnb > limits.max_ues_per_gnb for cran in spec.crans):
        problems.append(f"UEs per gNodeB exceeds {limits.max_ues_per_gnb}")
    if len({cran.id for cran in spec.crans}) != len(spec.crans):
        problems.append("C-RAN ids must be unique")
    if problems:
        raise ValueError("; ".join(problems))


def expand(spec: TopologySpec, limits: Limits | None = None) -> Topology:
    check_limits(spec, limits or CONFIG.limits)
    city = CITIES[spec.city]
    if len(spec.crans) > len(city["areas"]):
        raise ValueError(f"{spec.city} has names for {len(city['areas'])} C-RANs")
    addressing = spec.addressing
    core_net = addressing.core
    transport = list(addressing.transport.subnets(new_prefix=24))
    if len(transport) < 4 * len(spec.crans):
        raise ValueError("The transport range is too small")
    core_name, core_lat, core_lon = city["core"]
    entities = [
        Entity(id="region", kind="region", name=city["region"], lat=core_lat, lon=core_lon,
               attrs={"plmn": f"{spec.mcc}{spec.mnc}", "ue_pool": str(addressing.ue_pool),
                      "ue_gateway": host(addressing.ue_pool, 1), "core_net": str(core_net)}),
        Entity(id="core", kind="core", name=core_name, parent="region", lat=core_lat, lon=core_lon),
        Entity(id="nf-db", kind="nf", name="Subscriber DB", parent="core", lat=core_lat, lon=core_lon,
               attrs={"nf_type": "db", "ip": host(core_net, DB_HOST), "container": "db"}),
    ]
    for index, nf in enumerate(CORE_NFS):
        entities.append(Entity(id=f"nf-{nf}", kind="nf", name=nf.upper(), parent="core",
                               lat=core_lat, lon=core_lon,
                               attrs={"nf_type": nf, "ip": host(core_net, NF_BASE + index),
                                      "container": nf}))
    amf_ip = host(core_net, NF_BASE + CORE_NFS.index("amf"))
    ordinal = 0
    for index, cran in enumerate(spec.crans):
        area, lat, lon = city["areas"][index]
        fronthaul, n3, n6, edge = transport[index * 4: index * 4 + 4]
        tac = index + 1
        entities.append(Entity(
            id=cran.id, kind="cran", name=f"{area} C-RAN", parent="region", lat=lat, lon=lon,
            attrs={"index": index, "tac": tac, "fronthaul": str(fronthaul), "n3": str(n3),
                   "n6": str(n6), "edge": str(edge)}))
        upf_id = f"{cran.id}-upf"
        entities += [
            Entity(id=upf_id, kind="upf", name=f"{area} UPF", parent=cran.id, lat=lat, lon=lon,
                   attrs={"nf_type": "upf", "container": upf_id,
                          "pfcp_ip": host(core_net, UPF_PFCP_BASE + index),
                          "n3_ip": host(n3, SERVER_HOST), "n6_ip": host(n6, SERVER_HOST)}),
            Entity(id=f"{cran.id}-router", kind="router", name=f"{area} N6 router", parent=cran.id,
                   lat=lat, lon=lon,
                   attrs={"container": f"{cran.id}-router", "n6_ip": host(n6, ROUTER_HOST),
                          "edge_ip": host(edge, ROUTER_HOST)}),
            Entity(id=f"{cran.id}-edge", kind="edge", name=f"{area} edge app", parent=cran.id,
                   lat=lat, lon=lon,
                   attrs={"container": f"{cran.id}-edge", "ip": host(edge, SERVER_HOST), "port": 8080}),
            Entity(id=f"link-n4-{cran.id}", kind="link", name=f"{area} N4", parent=cran.id,
                   attrs={"type": "N4", "a": upf_id, "b": "nf-smf"}),
            Entity(id=f"link-n6-{cran.id}", kind="link", name=f"{area} N6", parent=cran.id,
                   attrs={"type": "N6", "a": upf_id, "b": f"{cran.id}-edge"}),
        ]
        for slot in range(cran.gnbs):
            ordinal += 1
            sector, dlat, dlon = SECTORS[slot]
            gnb_id = f"{cran.id}-gnb-{slot + 1}"
            gnb_lat, gnb_lon = round(lat + dlat, 5), round(lon + dlon, 5)
            imsis = [f"{spec.mcc}{spec.mnc}{ordinal:05d}{ue + 1:05d}" for ue in range(cran.ues_per_gnb)]
            entities += [
                Entity(id=gnb_id, kind="gnb", name=f"{area} {sector} gNodeB", parent=cran.id,
                       lat=gnb_lat, lon=gnb_lon,
                       attrs={"container": gnb_id, "ordinal": ordinal, "tac": tac,
                              "nci": ordinal << 4, "n2_ip": host(core_net, GNB_N2_BASE + ordinal),
                              "fh_ip": host(fronthaul, GNB_HOST_BASE + slot),
                              "n3_ip": host(n3, GNB_HOST_BASE + slot), "amf_ip": amf_ip}),
                Entity(id=f"{gnb_id}-ues", kind="ue_block", name=f"{area} {sector} UEs",
                       parent=gnb_id, lat=gnb_lat, lon=gnb_lon,
                       attrs={"container": f"{gnb_id}-ues", "probe_container": f"{gnb_id}-probe",
                              "imsis": imsis, "count": len(imsis),
                              "fh_ip": host(fronthaul, UE_HOST_BASE + slot),
                              "gnb_fh_ip": host(fronthaul, GNB_HOST_BASE + slot)}),
                Entity(id=f"link-n2-{gnb_id}", kind="link", name=f"{area} {sector} N2", parent=cran.id,
                       attrs={"type": "N2", "a": gnb_id, "b": "nf-amf"}),
                Entity(id=f"link-n3-{gnb_id}", kind="link", name=f"{area} {sector} N3", parent=cran.id,
                       attrs={"type": "N3", "a": gnb_id, "b": upf_id}),
            ]
    return Topology(name=spec.name, spec=spec, entities=entities)
