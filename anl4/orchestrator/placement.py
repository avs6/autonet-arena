"""Place a generated inventory on the profile's hosts and check host budgets.

Placement is a pure function: no Docker, no side effects. The result is a new
inventory with `placement {host, pod}` set on every deployable entity, plus a
report the CLI and the deployments API can show.
"""

from anl4.domain.models import (
    CellSite, CoreSite, CranSite, EdgeApp, GNodeB, Host, InventoryDocument,
    NetworkFunction, Placement, Region, UeBlock,
)
from anl4.domain.profile import DeploymentProfile, host_entities


class PlacementError(ValueError):
    """The inventory cannot fit on this profile."""


# Estimates, replaced by measurements in Milestone 8. CPU in cores, memory MB.
FOOTPRINT = {
    "AMF": (1.0, 512), "SMF": (1.0, 512), "UPF": (2.0, 1024),
    "NRF": (0.5, 256), "SCP": (0.5, 256), "AUSF": (0.5, 256),
    "UDM": (0.5, 256), "UDR": (0.5, 256), "PCF": (0.5, 256),
    "NSSF": (0.5, 256), "BSF": (0.5, 256),
}
GNB_FOOTPRINT = (0.5, 256)
EDGE_FOOTPRINT = (0.25, 128)
BLOCK_FOOTPRINT = (0.5, 256)


def _pod_for(entity, by_id) -> str | None:
    if isinstance(entity, Region):
        return "control"
    if isinstance(entity, CoreSite):
        return f"core-{entity.region_id}"
    if isinstance(entity, CranSite):
        return f"cran-{entity.id}"
    if isinstance(entity, CellSite):
        return f"cran-{entity.cran_site_id}"
    if isinstance(entity, GNodeB):
        return f"cran-{entity.cu_site_id}"
    if isinstance(entity, NetworkFunction):
        site = by_id.get(entity.site_id)
        if isinstance(site, CranSite):
            if entity.nf_type == "UPF" and site.upf_mode == "shared-regional":
                return f"upf-{site.region_id}"
            return f"cran-{site.id}"
        if isinstance(site, CoreSite):
            return f"core-{site.region_id}"
    if isinstance(entity, EdgeApp):
        site = by_id.get(entity.site_id)
        if isinstance(site, CranSite):
            return f"cran-{site.id}"
        if isinstance(site, CoreSite):
            return f"core-{site.region_id}"
    if isinstance(entity, UeBlock):
        gnb = by_id.get(entity.gnb_id)
        if isinstance(gnb, GNodeB):
            return f"cran-{gnb.cu_site_id}"
    return None


def _footprint(entity) -> tuple[float, int]:
    if isinstance(entity, NetworkFunction):
        return FOOTPRINT.get(entity.nf_type, (0.5, 256))
    if isinstance(entity, GNodeB):
        return GNB_FOOTPRINT
    if isinstance(entity, EdgeApp):
        return EDGE_FOOTPRINT
    if isinstance(entity, UeBlock):
        return BLOCK_FOOTPRINT
    return (0.0, 0)


def _pods(document) -> dict[str, str]:
    """Return pod -> role for every pod the inventory needs."""
    regions = [entity for entity in document.entities if isinstance(entity, Region)]
    crans = [entity for entity in document.entities if isinstance(entity, CranSite)]
    pods = {"control": "control"}
    for region in regions:
        pods[f"core-{region.id}"] = "core"
    for cran in crans:
        pods[f"cran-{cran.id}"] = "ran"
    for region in regions:
        if any(cran.region_id == region.id and cran.upf_mode == "shared-regional" for cran in crans):
            pods[f"upf-{region.id}"] = "core"
    return pods


def _assign_hosts(pods: dict[str, str], profile: DeploymentProfile) -> dict[str, str]:
    assigned: dict[str, str] = {}
    remaining = {host.name: [float(host.cpu), float(host.memory_gb * 1024)] for host in profile.hosts}
    round_robin = 0
    for pod, role in pods.items():
        candidates = [host for host in profile.hosts if role in host.roles]
        if not candidates:
            raise PlacementError(f"Profile {profile.name} has no host with role {role} for {pod}")
        if profile.placement == "pinned":
            name = profile.pinned.get(pod)
            if not name:
                raise PlacementError(f"Pinned placement has no host for pod {pod}")
            host = next((candidate for candidate in candidates if candidate.name == name), None)
            if host is None:
                raise PlacementError(f"Pod {pod} is pinned to {name}, which lacks role {role}")
        elif profile.placement == "spread-cran-pods" and role == "ran":
            host = candidates[round_robin % len(candidates)]
            round_robin += 1
        else:
            host = next((candidate for candidate in candidates
                         if remaining[candidate.name][0] > 0 and remaining[candidate.name][1] > 0),
                        candidates[0])
        assigned[pod] = host.name
    return assigned


def place(document: InventoryDocument, profile: DeploymentProfile) -> tuple[InventoryDocument, dict]:
    """Return (inventory with placement and Host entities, placement report)."""
    by_id = {entity.id: entity for entity in document.entities}
    pods = _pods(document)
    assigned = _assign_hosts(pods, profile)

    hosts = host_entities(profile)
    entities = [entity for entity in document.entities if not isinstance(entity, Host)] + hosts
    used = {host.name: [0.0, 0] for host in profile.hosts}
    placements: dict[str, dict[str, str]] = {}
    placed = []
    for entity in entities:
        if isinstance(entity, Host):
            placed.append(entity)
            continue
        if entity.labels.get("anl4.external") == "compose":
            placed.append(entity)
            continue
        pod = _pod_for(entity, by_id)
        if pod is None or pod not in assigned:
            placed.append(entity)
            continue
        host = assigned[pod]
        cpu, memory = _footprint(entity)
        used[host][0] += cpu
        used[host][1] += memory
        placements[entity.id] = {"host": host, "pod": pod}
        placed.append(entity.model_copy(update={"placement": Placement(host=host, pod=pod)}))

    over = []
    for host in profile.hosts:
        cpu, memory = used[host.name]
        if cpu > host.cpu or memory > host.memory_gb * 1024:
            over.append(f"{host.name}: needs {cpu:.1f} CPU / {memory} MB, "
                        f"has {host.cpu} CPU / {host.memory_gb * 1024} MB")
    if over:
        raise PlacementError("Host budget exceeded — " + "; ".join(over))

    result = InventoryDocument(scenario=document.scenario, entities=placed,
                               address_plan=document.address_plan)
    report = {
        "profile": profile.name,
        "pods": assigned,
        "hosts": {host.name: {"cpu": round(used[host.name][0], 2),
                              "memory_mb": used[host.name][1],
                              "cpu_budget": host.cpu, "memory_budget_mb": host.memory_gb * 1024}
                  for host in profile.hosts},
        "placements": placements,
    }
    return result, report