"""Coordinate and health feed for the React map console."""

from fastapi import APIRouter, Query, Request


router = APIRouter()
MAP_KINDS = {"region", "core_site", "cran_site", "cell_site", "gnb", "network_function", "edge_app"}


@router.get("/api/map")
def map_data(request: Request, limit: int = Query(default=5000, ge=1, le=20000)):
    runtime = request.app.state
    revision, document = runtime.inventory.versioned_document()
    assurance = getattr(runtime, "assurance", None)
    managed = None
    if assurance is not None:
        try:
            managed = assurance.document()
        except Exception:  # noqa: BLE001 - no saved managed deployment
            managed = None
    telemetry = runtime.deployment_telemetry[-1] if runtime.deployment_telemetry else {}
    health = {}
    for block in telemetry.get("ue_blocks", {}).values():
        gnb_id = block.get("gnb_id")
        if gnb_id:
            probes = block.get("probe", {}).get("probes", [])
            health[gnb_id] = (sum(probe.get("status") == "healthy" for probe in probes),
                              block.get("expected_ues", 0))

    entities = []
    seen = set()
    for source_document, source in ((managed, "managed"), (document, "inventory")):
        if source_document is None:
            continue
        by_id = {entity.id: entity for entity in source_document.entities}
        site_location = {}
        for entity in source_document.entities:
            location = getattr(entity, "location", None)
            if location is not None:
                site_location[entity.id] = (location.lat, location.lon)
        for entity in source_document.entities:
            if entity.id in seen or entity.kind not in MAP_KINDS:
                continue
            seen.add(entity.id)
            location = getattr(entity, "location", None)
            if location is not None:
                lat, lon = location.lat, location.lon
            elif entity.kind in {"network_function", "edge_app"}:
                lat, lon = site_location.get(getattr(entity, "site_id", ""), (None, None))
            else:
                lat, lon = None, None
            if lat is None or lon is None:
                continue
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
                children = [entity.id for entity in source_document.entities
                            if getattr(entity, "cu_site_id", None) == entity.id]
                item["cells"] = len(children)
                item["healthy"] = sum(health.get(gnb_id, (0, 0))[0] for gnb_id in children)
                item["expected"] = sum(health.get(gnb_id, (0, 0))[1] for gnb_id in children)
                item["status"] = ("healthy" if item["expected"] and item["healthy"] == item["expected"]
                                  else "fault" if item["expected"] else "pending")
            entities.append(item)

    counts = {}
    for item in entities:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    crans = [{"id": item["id"], "name": item["name"], "lat": item["lat"], "lon": item["lon"]}
             for item in entities if item["kind"] == "cran_site" and item["source"] == "managed"]
    return {"revision": revision, "entities": entities[:limit], "counts": counts,
            "managed_crans": crans}