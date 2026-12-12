"""Coordinate, link and health feed for the React console."""
from collections import defaultdict

from fastapi import APIRouter, Query, Request

from anl4.api.ues import managed_context, managed_sample

router = APIRouter()

MAP_KINDS = {"region", "core_site", "cran_site", "cell_site", "gnb",
             "network_function", "edge_app", "ue", "ue_block"}


def _documents(runtime):
    """Prefer the managed deployment; fall back to the legacy inventory."""
    _, design, managed = managed_context(runtime)
    if managed is not None:
        return 0, [(managed, "managed")]
    revision, document = runtime.inventory.versioned_document()
    return revision, [(document, "inventory")]


def _sample(runtime, documents) -> dict:
    if any(source == "managed" for _, source in documents):
        return managed_sample(runtime) or {}
    return runtime.deployment_telemetry[-1] if runtime.deployment_telemetry else {}


@router.get("/api/map")
def map_data(request: Request, limit: int = Query(default=5000, ge=1, le=20000)):
    runtime = request.app.state
    revision, documents = _documents(runtime)
    sample = _sample(runtime, documents)

    health = {}
    probe_by_imsi = {}
    for block in sample.get("ue_blocks", {}).values():
        gnb_id = block.get("gnb_id")
        probes = block.get("probe", {}).get("probes", [])
        health[gnb_id] = (sum(probe.get("status") == "healthy" for probe in probes),
                          block.get("expected_ues", 0))
        attributed = {probe["imsi"]: probe for probe in probes if probe.get("imsi")}
        if not attributed and len(probes) == len(block.get("imsis", [])):
            attributed = dict(zip(block.get("imsis", []), probes))
        for imsi, probe in attributed.items():
            probe_by_imsi[(gnb_id, imsi)] = probe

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

    imsi_by_subscriber = {entity.id: entity.imsi for entity, _ in entries
                          if entity.kind == "subscriber"}
    ues_by_gnb = defaultdict(list)
    for entity, _ in entries:
        if entity.kind == "ue":
            imsi = imsi_by_subscriber.get(getattr(entity, "subscriber_id", ""))
            if imsi:
                ues_by_gnb[getattr(entity, "gnb_id", "")].append(imsi)

    locations = {}
    for entity, _ in entries:
        location = getattr(entity, "location", None)
        if location is not None:
            locations[entity.id] = (location.lat, location.lon)
    for entity, _ in entries:
        if entity.id in locations:
            continue
        parent = None
        if entity.kind in {"network_function", "edge_app"}:
            parent = getattr(entity, "site_id", "")
        elif entity.kind in {"ue", "ue_block"}:
            parent = getattr(entity, "gnb_id", "")
        if parent and parent in locations:
            locations[entity.id] = locations[parent]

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
            imsis = sorted(ues_by_gnb.get(entity.id, []))
            item.update(cran=entity.cu_site_id, tac=entity.tac, healthy=healthy,
                        expected=expected, ues=len(imsis), imsis=imsis,
                        status=("healthy" if expected and healthy == expected
                                else "fault" if expected else "pending"))
        elif entity.kind == "network_function":
            item.update(nf_type=entity.nf_type, site=getattr(entity, "site_id", None))
        elif entity.kind == "edge_app":
            item["site"] = getattr(entity, "site_id", None)
        elif entity.kind == "cell":
            item["gnb"] = getattr(entity, "gnb_id", None)
        elif entity.kind == "cell_site":
            item["cran"] = getattr(entity, "cran_site_id", None)
        elif entity.kind == "ue":
            imsi = imsi_by_subscriber.get(getattr(entity, "subscriber_id", ""))
            probe = probe_by_imsi.get((getattr(entity, "gnb_id", ""), imsi), {})
            item.update(imsi=imsi, gnb=getattr(entity, "gnb_id", ""),
                        status=probe.get("status", "pending"),
                        ue_ip=probe.get("source_ip"))
        elif entity.kind == "ue_block":
            item.update(gnb=getattr(entity, "gnb_id", ""),
                        count=getattr(entity, "count", 0),
                        first_imsi=getattr(entity, "first_imsi", None))
        elif entity.kind == "cran_site":
            ids = children.get(entity.id, [])
            item["children"] = len(ids)
            item["healthy"] = sum(health.get(gnb_id, (0, 0))[0] for gnb_id in ids)
            item["expected"] = sum(health.get(gnb_id, (0, 0))[1] for gnb_id in ids)
            item["status"] = ("healthy" if item["expected"] and item["healthy"] == item["expected"]
                              else "fault" if item["expected"] else "pending")
            item["ues"] = sum(len(ues_by_gnb.get(gnb_id, [])) for gnb_id in ids)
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
                          "from": [source[1], source[0]], "to": [target[1], target[0]]})

    counts = {}
    for item in entities:
        counts[item["kind"]] = counts.get(item["kind"], 0) + 1
    counts["link"] = len(links)
    crans = [{"id": item["id"], "name": item["name"], "lat": item["lat"], "lon": item["lon"],
              "healthy": item.get("healthy", 0), "expected": item.get("expected", 0),
              "status": item.get("status", "pending"), "children": item.get("children", 0),
              "ues": item.get("ues", 0)}
             for item in entities if item["kind"] == "cran_site" and item["source"] == "managed"]
    return {"revision": revision, "entities": entities[:limit], "links": links[:3000],
            "counts": counts, "managed_crans": crans}