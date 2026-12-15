"""A TM Forum Open API view of the same state: TMF639 resources, TMF642 alarms, TMF652 orders.

Resources are topology entities with their live status; alarms are incident symptoms; a
resource order applies a topology spec. Only the alarm event hub (tmf_hub.py) has state of its own.

List endpoints follow the TMF630 REST guidelines: `fields=` attribute selection, `offset` /
`limit` paging with X-Total-Count and X-Result-Count (206 when the page is partial), and
attribute filtering with `?name=value` (dotted paths reach nested attributes, commas mean OR).
Errors use the TMF630 error body {code, reason, message, status}.
"""

from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response

from anl4.api.security import require
from anl4.api.tmf_hub import AlarmHub, now_iso
from anl4.topology.models import TopologySpec

router = APIRouter(prefix="/tmf-api")
RIM = "/resourceInventoryManagement/v4"
ALARM = "/alarmManagement/v4"
ORDER = "/resourceOrderManagement/v4"
SOURCE_SYSTEM = "anl4"
RESERVED = {"fields", "offset", "limit", "sort"}
ALWAYS = ("id", "href", "@type")

APIS = [
    {"id": "TMF639", "name": "Resource Inventory Management", "version": "4.0", "basePath": RIM,
     "resources": ["resource"]},
    {"id": "TMF642", "name": "Alarm Management", "version": "4.0", "basePath": ALARM,
     "resources": ["alarm", "ackAlarms", "clearAlarms", "hub"]},
    {"id": "TMF652", "name": "Resource Order Management", "version": "4.0", "basePath": ORDER,
     "resources": ["resourceOrder"]},
]


def tmf_error(status: int, reason: str, message: str = "") -> dict:
    """TMF630 error body."""
    return {"code": str(status), "reason": reason, "message": message or reason, "status": str(status),
            "@type": "Error"}


def _value(item: dict, path: str):
    for key in path.split("."):
        if isinstance(item, list):
            item = item[0] if item else None
        if not isinstance(item, dict):
            return None
        item = item.get(key)
    return item


def select(items: list[dict], query: dict[str, str], offset: int = 0, limit: int | None = None) -> tuple[list[dict], int]:
    """TMF630 filtering, paging and attribute selection. Returns (page, total matches)."""
    for name, wanted in query.items():
        if name in RESERVED:
            continue
        options = set(wanted.split(","))
        items = [item for item in items if str(_value(item, name)) in options]
    total = len(items)
    page = items[max(offset, 0):][: limit if limit is not None and limit >= 0 else None]
    fields = query.get("fields")
    if fields:
        keep = set(ALWAYS) | {name.strip() for name in fields.split(",")}
        page = [{key: value for key, value in item.items() if key in keep} for item in page]
    return page, total


def _listing(request: Request, response: Response, items: list[dict]) -> list[dict]:
    query = dict(request.query_params)
    try:
        offset = int(query.get("offset", 0))
        limit = int(query["limit"]) if "limit" in query else None
    except ValueError:
        raise HTTPException(400, "offset and limit must be integers")
    page, total = select(items, query, offset, limit)
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Result-Count"] = str(len(page))
    if len(page) < total:
        response.status_code = 206
    return page


def _rt(request: Request):
    return request.app.state.runtime


def _base(request: Request) -> str:
    return str(request.base_url).rstrip("/") + "/tmf-api"


def _resource(entity, status: dict, base: str) -> dict:
    state = status.get("status", "unknown")
    return {"id": entity.id, "href": f"{base}{RIM}/resource/{entity.id}", "name": entity.name,
            "@type": "LogicalResource", "@baseType": "Resource",
            "category": entity.kind,
            "resourceSpecification": {"id": entity.kind, "name": entity.kind, "@referredType": "ResourceSpecification"},
            "operationalState": "enable" if state in {"healthy", "up"} else "disable",
            "administrativeState": "unlocked",
            "resourceStatus": "available" if state in {"healthy", "up"} else "alarm" if state != "unknown" else "unknown",
            "place": [{"id": entity.id, "@type": "GeographicLocation",
                       "geometry": {"lat": entity.lat, "lon": entity.lon}}] if entity.lat is not None else [],
            "resourceRelationship": ([{"relationshipType": "isContainedIn",
                                       "resource": {"id": entity.parent, "href": f"{base}{RIM}/resource/{entity.parent}"}}]
                                     if entity.parent else []),
            "resourceCharacteristic": [{"name": key, "value": value} for key, value in entity.attrs.items()
                                       if key not in {"imsis", "cidrs"}]}


@router.get("")
def apis(request: Request):
    """The TM Forum Open APIs this console exposes, with their base URLs."""
    return [{**api, "href": _base(request) + api["basePath"]} for api in APIS]


@router.get(RIM + "/resource")
def resources(request: Request, response: Response):
    runtime = _rt(request)
    topology = runtime.topology()
    if topology is None:
        return []
    status = runtime.entity_status()
    base = _base(request)
    return _listing(request, response, [_resource(entity, status.get(entity.id, {}), base) for entity in topology.entities])


@router.get(RIM + "/resource/{resource_id}")
def resource(resource_id: str, request: Request):
    runtime = _rt(request)
    topology = runtime.topology()
    if topology is None or not topology.has(resource_id):
        raise HTTPException(404, f"No resource with id {resource_id}")
    return _resource(topology.get(resource_id), runtime.entity_status().get(resource_id, {}), _base(request))


def alarm_body(incident, symptom, base: str) -> dict:
    alarm_id = f"{incident.id}:{symptom.type}:{symptom.entity_id}"
    raised, ack, cleared = symptom.active and not symptom.cleared, symptom.ack, symptom.cleared
    body = {"id": alarm_id, "href": f"{base}{ALARM}/alarm/{alarm_id}", "@type": "Alarm",
            "sourceSystemId": SOURCE_SYSTEM, "alarmType": "qualityOfServiceAlarm",
            "probableCause": symptom.type, "specificProblem": symptom.detail,
            "perceivedSeverity": "critical" if raised else "cleared",
            "state": "raised" if raised else "cleared",
            "alarmRaisedTime": symptom.first_seen,
            "alarmChangedTime": max([symptom.last_seen] + [mark["at"] for mark in (ack, cleared) if mark]),
            "alarmClearedTime": None if raised else cleared["at"] if cleared else symptom.last_seen,
            "alarmedObject": {"id": symptom.entity_id, "href": f"{base}{RIM}/resource/{symptom.entity_id}",
                              "@referredType": "Resource"},
            "isRootCause": False, "correlatedAlarm": [], "parentAlarm": [],
            "ackState": "acknowledged" if ack else "unacknowledged", "externalAlarmId": incident.id}
    if ack:
        body |= {"ackUserId": ack["user"], "ackSystemId": ack["system"], "ackTime": ack["at"]}
    if cleared:
        body |= {"clearUserId": cleared["user"], "clearSystemId": cleared["system"]}
    return body


def _symptoms(runtime) -> list[tuple]:
    """(incident, symptom) behind each alarm, for the newest 200 incidents."""
    return [(incident, symptom) for incident in runtime.incidents.list()[:200] for symptom in incident.symptoms]


def _alarms(runtime, base: str) -> list[dict]:
    return [alarm_body(incident, symptom, base) for incident, symptom in _symptoms(runtime)]


@router.get(ALARM + "/alarm")
def alarms(request: Request, response: Response):
    return _listing(request, response, _alarms(_rt(request), _base(request)))


@router.get(ALARM + "/alarm/{alarm_id}")
def alarm(alarm_id: str, request: Request):
    found = next((item for item in _alarms(_rt(request), _base(request)) if item["id"] == alarm_id), None)
    if found is None:
        raise HTTPException(404, f"No alarm with id {alarm_id}")
    return found


def _actor(body: dict, prefix: str, user: dict) -> tuple[str, str, str]:
    """(user, system, who signed in). The calling system may name its own user; default is who signed in."""
    named, system = body.get(f"{prefix}UserId") or user["name"], body.get(f"{prefix}SystemId") or SOURCE_SYSTEM
    if not isinstance(named, str) or not isinstance(system, str):
        raise HTTPException(400, f"{prefix}UserId and {prefix}SystemId must be strings")
    return named, system, user["name"]


@router.patch(ALARM + "/alarm/{alarm_id}")
def acknowledge(alarm_id: str, body: dict, request: Request, user: dict = require("operator")):
    """Only the acknowledgement can be changed here; everything else in an alarm comes from telemetry."""
    other = {key for key in body if not key.startswith("@")} - {"ackState", "ackUserId", "ackSystemId"}
    if other:
        raise HTTPException(400, f"Cannot change {', '.join(sorted(other))}; only ackState, ackUserId and ackSystemId")
    if body.get("ackState") not in ("acknowledged", "unacknowledged"):
        raise HTTPException(400, "ackState must be acknowledged or unacknowledged")
    runtime, base = _rt(request), _base(request)
    for incident, symptom in _symptoms(runtime):
        if alarm_body(incident, symptom, base)["id"] == alarm_id:
            runtime.mark_alarm(incident, symptom, body["ackState"], *_actor(body, "ack", user))
            return alarm_body(incident, symptom, base)
    raise HTTPException(404, f"No alarm with id {alarm_id}")


def _matches(pattern: dict, alarm: dict) -> bool:
    """Every attribute in the pattern has the same value in the alarm."""
    return all(_matches(value, alarm[key]) if isinstance(value, dict) and isinstance(alarm.get(key), dict)
               else alarm.get(key) == value for key, value in pattern.items())


def _alarm_task(body: dict, request: Request, user: dict, prefix: str, change: str) -> dict:
    """Apply a change to each alarm that fits any of the patterns. An empty pattern would fit them all."""
    patterns = body.get("alarmPattern")
    if not isinstance(patterns, list) or not patterns or not all(isinstance(p, dict) and p for p in patterns):
        raise HTTPException(400, 'alarmPattern must list at least one alarm to match, such as {"id": "…"}')
    runtime, base = _rt(request), _base(request)
    actor = _actor(body, prefix, user)
    found = [(incident, symptom) for incident, symptom in _symptoms(runtime)
             if any(_matches(pattern, alarm_body(incident, symptom, base)) for pattern in patterns)]
    for incident, symptom in found:
        runtime.mark_alarm(incident, symptom, change, *actor)
    return {"id": uuid4().hex, "state": "done", f"{prefix}UserId": actor[0], f"{prefix}SystemId": actor[1],
            "alarmPattern": patterns,
            f"{prefix}edAlarm": [{"id": item["id"], "href": item["href"], "@referredType": "Alarm"}
                                 for item in (alarm_body(*pair, base) for pair in found)]}


@router.post(ALARM + "/ackAlarms", status_code=201)
def ack_alarms(body: dict, request: Request, user: dict = require("operator")):
    return {"@type": "AckAlarms", "ackTime": now_iso(), **_alarm_task(body, request, user, "ack", "acknowledged")}


@router.post(ALARM + "/clearAlarms", status_code=201)
def clear_alarms(body: dict, request: Request, user: dict = require("operator")):
    """Clears the alarms only. Their incidents stay open until telemetry shows the symptoms are gone."""
    return {"@type": "ClearAlarms", "alarmClearedTime": now_iso(),
            **_alarm_task(body, request, user, "clear", "cleared_by_person")}


def start_hub(runtime):
    """Send every symptom change the correlator sees to the registered alarm listeners."""
    runtime.alarm_hub = AlarmHub(alarm_body, select)
    runtime.on_symptom = runtime.alarm_hub.publish


def _listener(request: Request, item: dict) -> dict:
    return {"id": item["id"], "href": f"{_base(request)}{ALARM}/hub/{item['id']}", "@type": "Hub",
            "callback": item["callback"], "query": item["query"], "registeredAt": item["registered_at"],
            "deliveries": item["deliveries"]}


@router.get(ALARM + "/hub")
def listeners(request: Request, user: dict = require("operator")):
    """Registered listeners with their latest deliveries. Callbacks can hold secrets, so operators only."""
    return [_listener(request, item) for item in _rt(request).alarm_hub.list()]


@router.post(ALARM + "/hub", status_code=201)
def register_listener(body: dict, request: Request, user: dict = require("operator")):
    callback, query = body.get("callback"), body.get("query") or ""
    if not isinstance(callback, str) or not isinstance(query, str):
        raise HTTPException(400, "callback must be a URL and query a string")
    try:
        return _listener(request, _rt(request).alarm_hub.register(callback.strip(), query.strip(), _base(request)))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except FileExistsError as error:
        raise HTTPException(409, str(error))


@router.delete(ALARM + "/hub/{listener_id}", status_code=204)
def remove_listener(listener_id: str, request: Request, user: dict = require("operator")):
    if not _rt(request).alarm_hub.remove(listener_id):
        raise HTTPException(404, f"No listener with id {listener_id}")


def _orders(request: Request) -> list[dict]:
    base = _base(request)
    return [{"id": f"rev-{item['rev']}", "href": f"{base}{ORDER}/resourceOrder/rev-{item['rev']}", "@type": "ResourceOrder",
             "state": "completed", "orderDate": item.get("saved_at"), "completionDate": item.get("saved_at"),
             "description": f"Deploy topology {item.get('name')}", "category": "topology",
             "resourceOrderItem": [{"id": "1", "action": "add", "state": "completed", "@type": "ResourceOrderItem",
                                    "resource": {"name": item.get("name"), "@type": "LogicalResource"}}]}
            for item in _rt(request).topologies.revisions()]


@router.get(ORDER + "/resourceOrder")
def orders(request: Request, response: Response):
    return _listing(request, response, _orders(request))


@router.get(ORDER + "/resourceOrder/{order_id}")
def resource_order(order_id: str, request: Request):
    found = next((item for item in _orders(request) if item["id"] == order_id), None)
    job = _rt(request).job
    if found is None and job and job.get("id") == order_id:
        state = {"running": "inProgress", "done": "completed", "failed": "failed"}.get(job.get("state"), "inProgress")
        found = {"id": order_id, "href": f"{_base(request)}{ORDER}/resourceOrder/{order_id}", "@type": "ResourceOrder",
                 "state": state, "orderDate": job.get("started_at"), "completionDate": job.get("finished_at"),
                 "description": f"Deploy topology {job.get('spec')}", "category": "topology",
                 "resourceOrderItem": [{"id": "1", "action": "add", "state": state, "@type": "ResourceOrderItem",
                                        "resource": {"name": job.get("spec"), "@type": "LogicalResource"}}]}
    if found is None:
        raise HTTPException(404, f"No resource order with id {order_id}")
    return found


@router.post(ORDER + "/resourceOrder", status_code=201)
def order(body: dict, request: Request, user: dict = require("operator")):
    """The order's first item carries a topology spec as its resource characteristic `spec`."""
    try:
        item = body["resourceOrderItem"][0]
        spec = next(c["value"] for c in item["resource"]["resourceCharacteristic"] if c["name"] == "spec")
        job = _rt(request).apply_spec(TopologySpec.model_validate(spec))
    except (KeyError, IndexError, StopIteration, TypeError):
        raise HTTPException(400, "resourceOrderItem[0].resource.resourceCharacteristic must contain 'spec'")
    except ValueError as error:
        raise HTTPException(409, str(error))
    return {"id": job["id"], "href": f"{_base(request)}{ORDER}/resourceOrder/{job['id']}", "@type": "ResourceOrder",
            "state": "inProgress", "orderDate": job["started_at"],
            "resourceOrderItem": [{"id": "1", "action": "add", "state": "inProgress", "@type": "ResourceOrderItem",
                                   "resource": {"name": spec.get("name"), "@type": "LogicalResource"}}]}
