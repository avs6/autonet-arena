"""Reproducible, nonoverlapping lab network allocations for desired inventory."""

from collections import Counter
from ipaddress import IPv4Network, ip_network
import os

from anl4.domain.models import InventoryDocument, NetworkFunction


POOLS = {
    "core": IPv4Network("10.64.0.0/16"),
    "n3": IPv4Network("10.65.0.0/16"),
    "n6": IPv4Network("10.66.0.0/16"),
    "fh": IPv4Network(os.environ.get("ANL4_FRONTHAUL_POOL", "10.96.0.0/11")),
    "ue": IPv4Network("10.80.0.0/12"),
}
PREFIX = {"core": 24, "n3": 24, "n6": 24,
          "fh": int(os.environ.get("ANL4_FRONTHAUL_PREFIX", "24" if POOLS["fh"].prefixlen == 16 else "22")),
          "ue": 24}
if not POOLS["fh"].prefixlen <= PREFIX["fh"] <= 29:
    raise ValueError("ANL4_FRONTHAUL_PREFIX must fit in ANL4_FRONTHAUL_POOL and leave Docker endpoint space")


def _subnet(pool: IPv4Network, prefix: int, index: int) -> str:
    capacity = 1 << (prefix - pool.prefixlen)
    if index >= capacity:
        raise ValueError(f"Address pool {pool} supports only {capacity} /{prefix} networks")
    size = 1 << (32 - prefix)
    return str(IPv4Network((int(pool.network_address) + index * size, prefix)))


def allocate(document: InventoryDocument, existing: dict[str, str] | None = None,
             pools: dict[str, IPv4Network] | None = None) -> dict[str, str]:
    """Assign subnets in stable order, retaining allocations across local edits."""
    pools = pools or POOLS
    entities = document.entities
    if document.scenario == "us-dev-small" and any(e.id == "core-live" for e in entities):
        base = {
            "core-region-live": "10.203.10.0/24",
            "n6-cran-live": "10.203.20.0/24",
            "edge-cran-live": "10.203.30.0/24",
            "ue-nf-upf-live-dnn-internet": "10.45.0.0/16",
        }
        existing = existing or {}
        used = set(base.values())
        def assign_extra(kind: str, keys: list[str]):
            pool, prefix = pools[kind], PREFIX[kind]
            for key in keys:
                if key in existing:
                    value = existing[key]
                    network = ip_network(value, strict=True)
                    if not network.subnet_of(pool) or network.prefixlen != prefix or value in used:
                        raise ValueError(f"Invalid retained subnet for {key}")
                    base[key] = value
                    used.add(value)
            index = 0
            for key in keys:
                if key not in base:
                    while _subnet(pool, prefix, index) in used:
                        index += 1
                    base[key] = _subnet(pool, prefix, index)
                    used.add(base[key])

        assign_extra("core", [f"core-{e.id}" for e in entities if e.kind == "region" and e.id != "region-live"])
        assign_extra("n3", [f"n3-{e.id}" for e in entities if e.kind == "cran_site" and e.id != "cran-live"])
        assign_extra("n6", [f"n6-{e.id}" for e in entities if e.kind == "cran_site" and e.id != "cran-live"])
        managed_crans = {e.cran_site_id for e in entities if e.kind == "cell_site"
                         and e.labels.get("anl4.external") != "compose"}
        assign_extra("fh", [f"fh-{cran_id}" for cran_id in sorted(managed_crans)])
        assign_extra("ue", [f"ue-{e.id}-{d.id}" for e in entities if isinstance(e, NetworkFunction)
                             and e.nf_type == "UPF" and e.id != "nf-upf-live"
                             for d in entities if d.kind == "data_network" and (not e.dnn_ids or d.id in e.dnn_ids)])
        validate_ue_capacity(document, base)
        return base
    by_kind = lambda kind: sorted((e for e in entities if e.kind == kind), key=lambda e: e.id)
    addresses: dict[str, str] = {}
    existing = existing or {}

    def assign(kind: str, keys: list[str]):
        pool = pools[kind]
        prefix = PREFIX[kind]
        used: set[str] = set()
        for key in keys:
            if key in existing:
                network = ip_network(existing[key], strict=True)
                if network.prefixlen != prefix or not network.subnet_of(pool) or str(network) in used:
                    raise ValueError(f"Invalid retained subnet for {key}")
                addresses[key] = str(network)
                used.add(str(network))
        index = 0
        for key in keys:
            if key not in addresses:
                while _subnet(pool, prefix, index) in used:
                    index += 1
                network = _subnet(pool, prefix, index)
                addresses[key] = network
                used.add(network)
                index += 1

    assign("core", [f"core-{region.id}" for region in by_kind("region")])
    assign("n3", [f"n3-{cran.id}" for cran in by_kind("cran_site")])
    assign("n6", [f"n6-{cran.id}" for cran in by_kind("cran_site")])
    assign("fh", [f"fh-{cran.id}" for cran in by_kind("cran_site")])
    upfs = [e for e in by_kind("network_function") if isinstance(e, NetworkFunction) and e.nf_type == "UPF"]
    pairs = [(upf.id, dnn.id) for upf in upfs for dnn in by_kind("data_network") if not upf.dnn_ids or dnn.id in upf.dnn_ids]
    assign("ue", [f"ue-{upf_id}-{dnn_id}" for upf_id, dnn_id in pairs])
    validate_ue_capacity(document, addresses)
    return addresses


def validate_ue_capacity(document: InventoryDocument, addresses: dict[str, str]) -> None:
    by_id = {entity.id: entity for entity in document.entities}
    upf_for_gnb = {link.a: link.b for link in document.entities if link.kind == "link"
                   and link.link_type == "N3" and by_id.get(link.b, None)
                   and getattr(by_id[link.b], "nf_type", None) == "UPF"}
    counts = Counter()
    for ue in document.entities:
        if ue.kind != "ue" or ue.gnb_id not in upf_for_gnb:
            continue
        subscriber = by_id[ue.subscriber_id]
        for dnn_id in subscriber.dnn_ids:
            counts[f"ue-{upf_for_gnb[ue.gnb_id]}-{dnn_id}"] += 1
    for key, count in counts.items():
        if key in addresses and count > IPv4Network(addresses[key]).num_addresses - 2:
            raise ValueError(f"UE pool {key} has {count} subscribers but only "
                             f"{IPv4Network(addresses[key]).num_addresses - 2} usable addresses")


def validate_plan(addresses: dict[str, str]) -> None:
    networks = sorted((ip_network(value, strict=True), key) for key, value in addresses.items())
    if len({str(network) for network, _ in networks}) != len(networks):
        raise ValueError("Address plan contains duplicate networks")
    for (left, left_key), (right, right_key) in zip(networks, networks[1:]):
        if left.overlaps(right):
            raise ValueError(f"Address plan overlaps: {left_key} and {right_key}")
