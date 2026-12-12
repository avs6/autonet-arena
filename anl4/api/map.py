"""Coordinate, link and health feed for the React map console."""

from collections import defaultdict

from fastapi import APIRouter, Query, Request


router = APIRouter()
MAP_KINDS = {"region", "core_site", "cran_site", "cell_site", "gnb", "network_function", "edge_app"}


def _documents(runtime):
    revision, document = runtime.inventory.versioned_document()
    assurance = getattr(runtime, "assurance", None)
    managed = None
    if assurance is not None:
        try:
            managed = assurance.document()
        except Exception:  # noqa: BLE001 - no saved managed deployment
            managed = None
    return revision, [(managed, "managed"), (document, "inventory")]


@router.get("/api/map")
def map_data(request: Request, limit: int = Query(default=5000, ge=1, le=20000)):
    runtime = request.app.state
    revision, documents = _documents(runtime)
    telemetry = runtime.deployment_telemetry[-1] if runtime.deployment_telemetry else {}
    health = {}
    for block in telemetry.get("ue_blocks", {}).values():
        gnb_id = block.get("gnb_id")
        if gnb_id:
            probes = block.get("probe", {}).get("probes", [])
            health[gnb_id] = (sum(probe.get("status") == "healthy" for probe in probes),
                              block.get("expected_ues", 0))

    entries = []  # (entity, source)
    seen = set()
    for document, source in documents:
        if document is None:
            continue
        for entity in document.entities:
            if entity.id in seen:
                continue
            seen.add(entity.id)
            entries.append((entity, source))

    site_locations = {}
    for entity, _ in entries:
        location = getattr(entity, "location", None)
        if location is not None:
            site_locations[entity.id] = (location.lat, location.lon)
    locations = {}
    for entity, _ in entries:
        location = getattr(entity, "location", None)
        if location is not None:
            locations[entity.id] = (location.lat, location.lon)
        elif entity.kind in {"network_function", "edge_app"}:
            site = site_locations.get(getattr(entity, "site_id", ""))
            if site is not None:
                locations[entity.id] = site

    children = defaultdict(list)
    for entity, _ in entries:
        if entity.kind == "gnb":
            children[entity.cu_site_id].append(entity.id)

    entities = []
    for entity, source in entries:
        if entity.kind not in MAP_KINDS or entity.id not in locations:
            continue
        lat, lon = locations[entity.id]
        item = {"id": entity.id, "name": entity.name, "kind": entity.kind,
                "lat": lat, "lon": lon, "source": source}
        if entity.kind == "gnb":
            healthy, expected = health.get(entity.id, (0, 0))
            item.update(cran=entity.cu_site_id, tac=entity.tac, healthy=healthy,
                        expected=expected,
                        status=("healthy" if expected and healthy == expected
                                else "fault" if expected else "pending"))
        elif entity.kind == "network_function":
            item["nf_type"] = entity.nf_type
        elif entity.kind == "cran_site":
            ids = children.get(entity.id, [])
            item["children"] = len(ids)
            item["healthy"] = sum(health.get(gnb_id, (0, 0))[0] for gnb_id in ids)
            item["expected"] = sum(health.get(gnb_id, (0, 0))[1] for gnb_id in ids)
            item["status"] = ("healthy" if item["expected"] and item["healthy"] == item["expected"]
                              else "fault" if item["expected"] else "pending")
        entities.append(item)

    links = []
    seen_links = set()
    for document, _ in documents:
        if document is None:
            continue
        for link in document.entities:
            if link.kind != "link" or link.id in seen_links:
                continue
            seen_links.add(link.id)
            source = locations.get(link.a)
            target = locations.get(link.b)
            if source is None or target is None:
                continue
            links.append({"id": link.id, "type": link.link_type, "a": link.a, "b": link.b,
                          "from": [source[1], source[0]],
                          "to": [target[1], target[0]]})

    counts = {}
    for item in entities:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    counts["link"] = len(links)
    crans = [{"id": item["id"], "name": item["name"], "lat": item["lat"], "lon": item["lon"],
              "healthy": item.get("healthy", 0), "expected": item.get("expected", 0),
              "status": item.get("status", "pending"), "children": item.get("children", 0)}
             for item in entities if item["kind"] == "cran_site" and item["source"] == "managed"]
    return {"revision": revision, "entities": entities[:limit], "links": links[:3000],
            "counts": counts, "managed_crans": crans}