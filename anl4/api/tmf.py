"""A thin TM Forum view of the same state: TMF639 resources, TMF642 alarms, TMF652 orders.

Resources are topology entities with their live status; alarms are incident symptoms; a
resource order applies a topology spec. Nothing here has state of its own.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from anl4.api.security import require
from anl4.topology.models import TopologySpec

router = APIRouter(prefix="/tmf-api")
RIM = "/resourceInventoryManagement/v4"
ALARM = "/alarmManagement/v4"
ORDER = "/resourceOrderManagement/v4"
SEVERITY = {"down": "critical", "degraded": "major", "pending": "minor"}


def _rt(request: Request):
    return request.app.state.runtime


def _resource(entity, status: dict, base: str) -> dict:
    state = status.get("status", "unknown")
    return {"id": entity.id, "href": f"{base}{RIM}/resource/{entity.id}", "name": entity.name,
            "@type": "LogicalResource", "resourceSpecification": {"id": entity.kind, "name": entity.kind},
            "operationalState": "enable" if state in {"healthy", "up"} else "disable",
            "resourceStatus": "available" if state in {"healthy", "up"} else "alarm" if state != "unknown" else "unknown",
            "place": [{"id": entity.id, "@type": "GeographicLocation",
                       "geometry": {"lat": entity.lat, "lon": entity.lon}}] if entity.lat is not None else [],
            "resourceRelationship": ([{"relationshipType": "isContainedIn", "resource": {"id": entity.parent}}]
                                     if entity.parent else []),
            "resourceCharacteristic": [{"name": key, "value": value} for key, value in entity.attrs.items()
                                       if key not in {"imsis", "cidrs"}]}


@router.get(RIM + "/resource")
def resources(request: Request, kind: str | None = None):
    runtime = _rt(request)
    topology = runtime.topology()
    if topology is None:
        return []
    status = runtime.entity_status()
    base = str(request.base_url).rstrip("/") + "/tmf-api"
    return [_resource(entity, status.get(entity.id, {}), base) for entity in topology.entities
            if kind is None or entity.kind == kind]


@router.get(RIM + "/resource/{resource_id}")
def resource(resource_id: str, request: Request):
    runtime = _rt(request)
    topology = runtime.topology()
    if topology is None or not topology.has(resource_id):
        raise HTTPException(404, "No such resource")
    return _resource(topology.get(resource_id), runtime.entity_status().get(resource_id, {}),
                     str(request.base_url).rstrip("/") + "/tmf-api")


def _alarms(runtime) -> list[dict]:
    rows = []
    for incident in runtime.incidents.list()[-200:]:
        for symptom in incident.symptoms:
            rows.append({"id": f"{incident.id}:{symptom.key}", "alarmType": "qualityOfServiceAlarm",
                         "probableCause": symptom.type, "specificProblem": symptom.detail,
                         "perceivedSeverity": "critical" if symptom.active else "cleared",
                         "state": "raised" if symptom.active else "cleared",
                         "alarmRaisedTime": symptom.first_seen, "alarmChangedTime": symptom.last_seen,
                         "alarmedObject": {"id": symptom.entity_id, "@referredType": "Resource"},
                         "correlatedAlarm": [], "parentAlarm": [], "ackState": "unacknowledged",
                         "externalAlarmId": incident.id})
    return rows


@router.get(ALARM + "/alarm")
def alarms(request: Request, state: str | None = None):
    return [alarm for alarm in _alarms(_rt(request)) if state is None or alarm["state"] == state]


@router.get(ALARM + "/alarm/{alarm_id}")
def alarm(alarm_id: str, request: Request):
    found = next((item for item in _alarms(_rt(request)) if item["id"] == alarm_id), None)
    if found is None:
        raise HTTPException(404, "No such alarm")
    return found


@router.get(ORDER + "/resourceOrder")
def orders(request: Request):
    return [{"id": f"rev-{item['rev']}", "state": "completed", "completionDate": item.get("saved_at"),
             "description": item.get("name")} for item in _rt(request).topologies.revisions()]


@router.post(ORDER + "/resourceOrder", status_code=201)
def order(body: dict, request: Request, user: dict = require("operator")):
    """The order's first item carries a topology spec as its resource characteristic `spec`."""
    try:
        item = body["resourceOrderItem"][0]
        spec = next(c["value"] for c in item["resource"]["resourceCharacteristic"] if c["name"] == "spec")
        job = _rt(request).apply_spec(TopologySpec.model_validate(spec))
    except (KeyError, IndexError, StopIteration):
        raise HTTPException(422, "resourceOrderItem[0].resource.resourceCharacteristic must contain 'spec'")
    except ValueError as error:
        raise HTTPException(409, str(error))
    return {"id": job["id"], "state": "inProgress", "orderDate": job["started_at"]}
