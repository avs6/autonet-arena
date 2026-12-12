"""Derive the managed deployer design from a placed desired inventory."""

from ipaddress import IPv4Network

from anl4.domain.models import (
    Cell, CranSite, GNodeB, InventoryDocument, Region, Subscriber, UE,
)
from anl4.orchestrator.managed_core import ManagedCell, ManagedDesign, ManagedSite


def _edge_subnet(n6: str, plan: dict[str, str], used: set[str]) -> str:
    """Pick a free /24 from the n6 pool for a site's edge network.

    The address plan assigns core, N3, N6, fronthaul and UE pools. The edge app
    needs its own network, so take the next free /24 in the same /16 as N6.
    """
    network = IPv4Network(n6)
    pool = IPv4Network(f"{network.network_address}/16", strict=False)
    planned = [IPv4Network(value) for value in plan.values()]
    for index in range(pool.num_addresses // 256):
        candidate = IPv4Network((int(pool.network_address) + index * 256, 24))
        if str(candidate) in used or any(candidate.overlaps(item) for item in planned):
            continue
        used.add(str(candidate))
        return str(candidate)
    raise ValueError(f"No free edge /24 in {pool}")


def design_from_inventory(document: InventoryDocument) -> ManagedDesign:
    """Map one-region inventory entities and address plan to the deployer model."""
    by_id = {entity.id: entity for entity in document.entities}
    plan = document.address_plan
    regions = [entity for entity in document.entities if isinstance(entity, Region)]
    if len(regions) != 1:
        raise ValueError("The managed laptop design supports exactly one region")
    core_key = f"core-{regions[0].id}"
    if core_key not in plan:
        raise ValueError(f"Address plan has no {core_key}")
    crans = sorted((entity for entity in document.entities if isinstance(entity, CranSite)),
                   key=lambda entity: entity.id)
    if not crans:
        raise ValueError("Inventory has no C-RAN sites to deploy")
    sites = []
    used_edges: set[str] = set()
    for cran in crans:
        for key in (f"fh-{cran.id}", f"n3-{cran.id}", f"n6-{cran.id}"):
            if key not in plan:
                raise ValueError(f"Address plan has no {key}")
        gnbs = sorted((entity for entity in document.entities
                       if isinstance(entity, GNodeB) and entity.cu_site_id == cran.id),
                      key=lambda entity: entity.gnb_id)
        if not gnbs:
            raise ValueError(f"C-RAN {cran.id} has no gNodeBs")
        cells = []
        for gnb in gnbs:
            imsis = sorted(by_id[ue.subscriber_id].imsi for ue in document.entities
                           if isinstance(ue, UE) and ue.gnb_id == gnb.id
                           and isinstance(by_id.get(ue.subscriber_id), Subscriber))
            cell = next((entity for entity in document.entities
                         if isinstance(entity, Cell) and entity.gnb_id == gnb.id), None)
            cells.append(ManagedCell(id=gnb.id, ues=len(imsis), imsis=imsis,
                                     nci=cell.nci if isinstance(cell, Cell) else None))
        sites.append(ManagedSite(
            id=cran.id,
            tac=cran.tac or gnbs[0].tac,
            fronthaul=plan[f"fh-{cran.id}"],
            n3=plan[f"n3-{cran.id}"],
            n6=plan[f"n6-{cran.id}"],
            edge=_edge_subnet(plan[f"n6-{cran.id}"], plan, used_edges),
            cells=cells,
        ))
    pools = [value for key, value in plan.items() if key.startswith("ue-")]
    if not pools:
        raise ValueError("Address plan has no UE pool")
    return ManagedDesign(core=plan[core_key], pool=pools[0], sites=sites)