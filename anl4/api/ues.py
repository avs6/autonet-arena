"""Inventory-backed UE view with live Compose and managed probe evidence."""

from collections import Counter

from fastapi import APIRouter, Query, Request

from anl4.domain.models import CellSite, GNodeB, Link, NetworkFunction, Subscriber, UE


router = APIRouter()


def build_rows(document, sample: dict, observation: dict | None) -> list[dict]:
    by_id = {entity.id: entity for entity in document.entities}
    upf_by_gnb = {}
    for entity in document.entities:
        if not isinstance(entity, Link) or entity.link_type != "N3":
            continue
        a, b = by_id.get(entity.a), by_id.get(entity.b)
        if isinstance(a, GNodeB) and isinstance(b, NetworkFunction):
            upf_by_gnb[a.id] = b.id
        elif isinstance(b, GNodeB) and isinstance(a, NetworkFunction):
            upf_by_gnb[b.id] = a.id

    probes_by_imsi = {}
    for block in sample.get("ue_blocks", {}).values():
        probes = block.get("probe", {}).get("probes", [])
        imsis = block.get("imsis", [])
        at = block.get("probe", {}).get("at") or sample.get("at")
        attributed = {probe["imsi"]: probe for probe in probes if probe.get("imsi")}
        if attributed:
            # Join on the tunnel owner, not position: a missing tunnel must
            # not shift every later probe onto the wrong UE.
            for imsi, probe in attributed.items():
                probes_by_imsi[(block.get("gnb_id"), imsi)] = (probe, at)
        elif len(probes) == len(imsis):
            # Older collectors did not attribute probes. Fall back only when
            # the counts match, so a partial block is never misattributed.
            for imsi, probe in zip(imsis, probes):
                probes_by_imsi[(block.get("gnb_id"), imsi)] = (probe, at)

    legacy = {entry.get("imsi"): entry for entry in (observation or {}).get("subscribers", [])}

    rows = []
    for ue in (entity for entity in document.entities if isinstance(entity, UE)):
        subscriber = by_id.get(ue.subscriber_id)
        gnb = by_id.get(ue.gnb_id)
        site = by_id.get(gnb.cell_site_id) if isinstance(gnb, GNodeB) else None
        imsi = subscriber.imsi if isinstance(subscriber, Subscriber) else None
        compose = ue.labels.get("anl4.external") == "compose"
        if compose:
            entry = legacy.get(imsi, {})
            probe = entry.get("probe", {})
            session = entry.get("session", {})
            registered = session.get("registered")
            pdu_session = session.get("session_active")
            probe_at = observation.get("sampled_at") if probe else None
        else:
            probe, probe_at = probes_by_imsi.get((ue.gnb_id, imsi), ({}, None))
            # A tunnel IP proves an established PDU session. A failed HTTP probe
            # alone says nothing reliable about registration or session state.
            registered = True if probe.get("source_ip") else None
            pdu_session = True if probe.get("source_ip") else None
        probe_status = probe.get("status", "unavailable")
        state = ("healthy" if probe_status == "healthy" else
                 "fault" if probe_status not in ("unavailable", "pending") or ue.deployment.status == "failed"
                 else "pending")
        rows.append({
            "id": ue.id, "name": ue.name, "imsi": imsi,
            "gnb": ue.gnb_id, "cran": site.cran_site_id if isinstance(site, CellSite) else None,
            "upf": upf_by_gnb.get(ue.gnb_id), "host": None,
            "registered": registered, "pdu_session": pdu_session,
            "ue_ip": probe.get("source_ip"),
            "probe": probe, "probe_at": probe_at, "state": state,
            "deployment_status": ue.deployment.status,
        })
    return sorted(rows, key=lambda row: (row["gnb"], row["id"]))


@router.get("/api/ues")
def list_ues(request: Request, gnb: str | None = None, state: str | None = None,
             q: str | None = None, offset: int = Query(default=0, ge=0),
             limit: int = Query(default=100, ge=1, le=500), include_gnbs: bool = False):
    fleet = fleet_snapshot(request.app.state, include_gnbs)
    rows = fleet.pop("ues")
    if gnb:
        rows = [row for row in rows if row["gnb"] == gnb]
    if state:
        rows = [row for row in rows if row["state"] == state]
    if q:
        needle = q.casefold()
        rows = [row for row in rows if any(needle in str(row.get(key) or "").casefold()
                                           for key in ("id", "name", "imsi", "gnb", "cran", "upf"))]
    return {**fleet, "total": len(rows), "offset": offset, "limit": limit, "ues": rows[offset:offset + limit]}


def fleet_snapshot(runtime, include_gnbs=True):
    revision, document = runtime.inventory.versioned_document()
    sample = runtime.deployment_telemetry[-1] if runtime.deployment_telemetry else {}
    rows = build_rows(document, sample, runtime.live.get("observation"))
    counts = Counter(row["state"] for row in rows)
    gnbs = []
    if include_gnbs:
        live_gnbs = sample.get("gnbs", {})
        groups = {}
        for entity in document.entities:
            if isinstance(entity, GNodeB):
                managed = entity.labels.get("anl4.managed") == "true"
                observed = live_gnbs.get(entity.id, {}).get("status")
                groups[entity.id] = {"id": entity.id, "managed": managed, "observed": observed,
                                     "status": (entity.deployment.status if entity.deployment.status != "ready"
                                                else observed or "ready"),
                                     "expected": 0, "healthy": 0, "fault": 0}
                if entity.labels.get("anl4.external") == "compose":
                    running = (runtime.live.get("observation") or {}).get("ran", {}).get("gnb_running")
                    groups[entity.id]["status"] = {True: "running", False: "stopped"}.get(running, "unknown")
        for row in rows:
            group = groups[row["gnb"]]
            group["expected"] += 1
            group["healthy"] += row["state"] == "healthy"
            group["fault"] += row["state"] == "fault"
        gnbs = sorted(groups.values(), key=lambda group: group["id"])
    registered = sum(row["registered"] is True for row in rows)
    return {"revision": revision, "sampled_at": sample.get("at"),
            "summary": {"ues": sum(counts.values()), "registered": registered,
                        "probes_ok": counts["healthy"], "fault": counts["fault"], "pending": counts["pending"]},
            "ues": rows, "gnbs": gnbs}
