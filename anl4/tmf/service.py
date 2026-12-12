"""Tier-1 TMF services: inventory resources, alarms, problems, orders and hubs.

The order path drives the same change service as the `anl4` CLI: edit the saved
managed inventory, re-place it, re-derive the design and reconcile the stack.
"""

import asyncio
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import yaml

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import InventoryDocument, Subscriber
from anl4.domain.profile import load_profile
from anl4.domain.scenario import dump_inventory
from anl4.network.changes import add_gnb, append_ues, remove_gnb
from anl4.orchestrator.design import design_from_inventory
from anl4.orchestrator.managed_core import ManagedCore
from anl4.orchestrator.placement import place
from anl4.orchestrator.render import remove_js
from anl4.tmf.models import (
    Alarm, EventRecord, EventSubscription, Resource, ResourceCharacteristic,
    ResourceOrder, ResourceRef, ServiceProblem,
)


ROOT = Path(__file__).resolve().parents[2]
DESIGNS = ROOT / ".anl4-runtime" / "deployments"
TMF_RUNTIME = ROOT / ".anl4-runtime" / "tmf"
BASE = "/tmf-api"
RESOURCE_PATH = "/resourceInventoryManagement/v4/resource"
ORDER_PATH = "/resourceOrderManagement/v4/resourceOrder"


class TmfUnavailable(RuntimeError):
    """No managed deployment is configured or saved."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _characteristics(**values):
    return [ResourceCharacteristic(name=name, value=value)
            for name, value in values.items() if value is not None]


def _resource_type(entity) -> str:
    if entity.kind == "network_function":
        return entity.nf_type
    return {
        "gnb": "GNodeB", "cell": "Cell", "cran_site": "Site", "core_site": "Site",
        "cell_site": "CellSite", "ue_block": "UeBlock", "edge_app": "EdgeApp",
        "data_network": "DataNetwork", "link": "Link", "subscriber": "Subscriber",
        "ue": "UE", "region": "Region", "host": "Host",
    }.get(entity.kind, entity.kind)


def resource_from(entity) -> Resource:
    values = {}
    if entity.kind == "gnb":
        values = {"gnbId": entity.gnb_id, "tac": entity.tac, "plmn": entity.plmn,
                  "cellSite": entity.cell_site_id, "host": entity.placement.host}
    elif entity.kind == "network_function":
        values = {"nfType": entity.nf_type, "site": entity.site_id, "version": entity.version}
    elif entity.kind == "ue_block":
        values = {"gnbId": entity.gnb_id, "count": entity.count, "firstImsi": entity.first_imsi}
    elif entity.kind in {"cran_site", "core_site"}:
        values = {"region": entity.region_id, "tac": getattr(entity, "tac", None)}
    elif entity.kind == "cell":
        values = {"nci": entity.nci, "tac": entity.tac}
    elif entity.kind == "edge_app":
        values = {"site": entity.site_id, "endpoint": entity.endpoint}
    elif entity.kind == "link":
        values = {"a": entity.a, "b": entity.b, "linkType": entity.link_type}
    elif entity.kind == "host":
        values = {"cpu": entity.cpu, "memoryGb": entity.memory_gb,
                  "roles": ",".join(entity.roles), "docker": entity.docker_endpoint}
    elif entity.kind == "ue":
        values = {"subscriber": entity.subscriber_id, "gnb": entity.gnb_id}
    place = None
    if entity.location:
        place = {"id": f"{entity.id}-place",
                 "href": f"{BASE}/geographicSiteManagement/v4/geographicSite/{entity.id}",
                 "role": "geographicSite"}
    rtype = _resource_type(entity)
    relationships = []
    if entity.kind == "cell":
        relationships = [{"id": entity.gnb_id, "relationshipType": "containedBy",
                          "@type": "ResourceRelationship"}]
    elif entity.kind == "gnb":
        relationships = [{"id": entity.cell_site_id, "relationshipType": "containedBy",
                          "@type": "ResourceRelationship"}]
    elif entity.kind == "network_function":
        relationships = [{"id": entity.site_id, "relationshipType": "containedBy",
                          "@type": "ResourceRelationship"}]
    return Resource(
        id=entity.id,
        href=f"{BASE}{RESOURCE_PATH}/{entity.id}",
        name=entity.name,
        resourceSpecification={
            "id": rtype,
            "href": f"{BASE}/resourceCatalogManagement/v4/resourceSpecification/{rtype}",
            "name": rtype},
        category=entity.kind,
        operationalState="disable" if entity.deployment.status == "failed" else "enable",
        administrativeState="locked" if entity.admin_state == "locked" else "unlocked",
        resourceCharacteristic=_characteristics(**values),
        resourceRelationship=relationships,
        place=place,
        type=rtype,
    )


def resources_from(document: InventoryDocument) -> list[Resource]:
    return [resource_from(entity) for entity in document.entities]


def _alarm_id(incident_id: str) -> int:
    """TMF642 v4 types Alarm.id as an integer; derive a stable one per incident."""
    return int(hashlib.sha1(incident_id.encode("utf-8")).hexdigest()[:12], 16)


def alarms_from(incidents) -> list[Alarm]:
    alarms = []
    for incident in incidents:
        recovered = incident.get("status") == "recovered"
        alarm_id = _alarm_id(incident["id"])
        alarms.append(Alarm(
            id=alarm_id,
            href=f"{BASE}/alarmManagement/v4/alarm/{alarm_id}",
            alarmType="managedProbeFailure",
            perceivedSeverity="major",
            probableCause="equipmentFailure",
            state="cleared" if recovered else "raised",
            alarmRaisedTime=incident.get("opened_at"),
            alarmClearedTime=incident.get("recovered_at"),
            alarmedObject=ResourceRef(id=incident.get("gnb_id", ""),
                                      href=f"{BASE}{RESOURCE_PATH}/{incident.get('gnb_id', '')}"),
            sourceSystemId="anl4",
            reportingSystemId="anl4",
            alarmDetails=incident.get("finding", ""),
            specificProblem=incident.get("finding", "") or None,
        ))
    return alarms


def problems_from(incidents) -> list[ServiceProblem]:
    problems = []
    for incident in incidents:
        recovered = incident.get("status") == "recovered"
        problems.append(ServiceProblem(
            id=incident["id"],
            href=f"{BASE}/serviceProblemManagement/v4/serviceProblem/{incident['id']}",
            status="resolved" if recovered else "acknowledged",
            impactImportanceFactor="High",
            description=incident.get("finding", ""),
            category="networkIssue",
            affectedResource=[ResourceRef(id=incident.get("gnb_id", ""),
                                          href=f"{BASE}{RESOURCE_PATH}/{incident.get('gnb_id', '')}")],
            reason=incident.get("finding"),
            creationDate=incident.get("opened_at"),
            resolutionDate=incident.get("recovered_at"),
            lastUpdate=incident.get("recovered_at") or incident.get("opened_at"),
            statusChangeDate=incident.get("recovered_at") or incident.get("opened_at"),
        ))
    return problems


def parse_order_item(item: dict) -> tuple[str, dict]:
    """Map one TMF652 order item to a change operation."""
    resource = item.get("resource") or {}
    rtype = str(resource.get("resourceType") or resource.get("@type") or "").lower()
    characteristics = {entry.get("name"): entry.get("value")
                       for entry in resource.get("resourceCharacteristic", [])
                       if isinstance(entry, dict)}
    action = item.get("action")
    if action == "add" and rtype in {"gnodeb", "gnb", ""}:
        name = str(characteristics.get("name") or resource.get("name") or "")
        key = name.removeprefix("gnb-")
        if not key:
            raise ValueError("A GNodeB add order needs a name characteristic")
        return "add_gnb", {
            "key": key,
            "cran_id": str(characteristics.get("cran") or characteristics.get("cranId")
                           or "cran-west"),
            "ues": int(characteristics.get("ueCount") or characteristics.get("ues") or 1),
        }
    if action == "add" and rtype in {"ueblock", "ue_block"}:
        gnb_id = str(characteristics.get("gnb") or characteristics.get("gnbId")
                     or resource.get("name") or "")
        if not gnb_id:
            raise ValueError("A UeBlock add order needs a gNodeB id")
        if not gnb_id.startswith("gnb-"):
            gnb_id = f"gnb-{gnb_id}"
        return "append_ues", {
            "gnb_id": gnb_id,
            "count": int(characteristics.get("ueCount") or characteristics.get("count") or 1),
        }
    if action == "delete" and rtype in {"gnodeb", "gnb"}:
        gnb_id = str(resource.get("id") or characteristics.get("id") or "")
        if not gnb_id:
            raise ValueError("A GNodeB delete order needs a resource id")
        return "remove_gnb", {"gnb_id": gnb_id}
    if rtype in {"cell", "upf"}:
        raise ValueError(
            "The managed laptop profile keeps one UPF per site and one cell per gNodeB; "
            "add or remove a GNodeB or UeBlock instead")
    raise ValueError(f"Unsupported order item: {action} {rtype or 'unknown'}")


def _public_order(order: dict) -> dict:
    """The TMF response view: internal result and failure detail are not schema fields."""
    return {key: value for key, value in order.items()
            if key not in {"result", "failureReason"}}


def _ordered_resource(item: dict) -> dict:
    """A ResourceRefOrValue for the resource an order item touched."""
    operation, parameters = parse_order_item(item)
    if operation == "add_gnb":
        resource_id = f"gnb-{parameters['key']}"
    else:
        resource_id = parameters.get("gnb_id", "")
    if not resource_id:
        return item.get("resource") or {}
    return {"id": resource_id, "href": f"{BASE}{RESOURCE_PATH}/{resource_id}"}


class TmfService:
    def __init__(self, stack: str = "anl4-inventory", profile: str = "laptop", tracker=None,
                 document: InventoryDocument | None = None, apply_order=None, publisher=None,
                 persist: bool = True, state_dir: Path | None = None):
        self.stack = stack
        self.profile = profile
        self.tracker = tracker
        self._document = document
        self._apply_order = apply_order
        self._publisher = publisher
        self.persist = persist
        self.state_dir = state_dir or TMF_RUNTIME
        self.orders: dict[str, dict] = {}
        self.hubs: dict[str, dict] = {}
        self.problem_updates: dict[str, dict] = {}
        self.admin_states: dict[str, str] = {}
        self.alarm_updates: dict[str, dict] = {}
        self._lock = asyncio.Lock()
        if self.persist:
            self._load_state()

    def _state_path(self) -> Path:
        return self.state_dir / f"{self.stack}.json"

    def _load_state(self):
        path = self._state_path()
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        self.orders = data.get("orders", {})
        for order in self.orders.values():
            if order.get("state") != "completed":
                continue
            for item in order.get("orderItem", []):
                try:
                    item["resource"] = _ordered_resource(item)
                except ValueError:
                    pass
        self.hubs = data.get("hubs", {})
        for hub in self.hubs.values():
            hub.pop("href", None)
        self.problem_updates = data.get("problem_updates", {})
        self.admin_states = data.get("admin_states", {})
        self.alarm_updates = data.get("alarm_updates", {})
        changed = False
        for order in self.orders.values():
            if order.get("state") in {"acknowledged", "inProgress"}:
                order["state"] = "failed"
                order["completionDate"] = now()
                order["failureReason"] = "console restarted before the order completed"
                for item in order.get("orderItem", []):
                    item["state"] = "failed"
                changed = True
        if changed:
            self._persist()

    def _persist(self):
        if not self.persist:
            return
        self.state_dir.mkdir(parents=True, exist_ok=True)
        path = self._state_path()
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(
            {"orders": self.orders, "hubs": self.hubs,
             "problem_updates": self.problem_updates,
             "admin_states": self.admin_states,
             "alarm_updates": self.alarm_updates},
            indent=2, default=str), encoding="utf-8")
        pending.replace(path)

    def _load_document(self) -> InventoryDocument:
        if self._document is not None:
            return self._document
        path = DESIGNS / f"{self.stack}.inventory.yaml"
        if not path.exists():
            raise TmfUnavailable(
                f"No saved inventory for {self.stack}; run anl4 up first")
        deployment = load_profile(self.profile)
        document = InventoryDocument.model_validate(
            yaml.safe_load(path.read_text(encoding="utf-8")))
        document.address_plan = allocate(document, document.address_plan,
                                         pools=deployment.pools.pool_map())
        validate_plan(document.address_plan)
        return document

    def _save(self, document: InventoryDocument, design):
        DESIGNS.mkdir(parents=True, exist_ok=True)
        (DESIGNS / f"{self.stack}.json").write_text(
            json.dumps(design.model_dump(mode="json"), indent=2), encoding="utf-8")
        (DESIGNS / f"{self.stack}.inventory.yaml").write_text(
            dump_inventory(document), encoding="utf-8")

    def status(self) -> dict:
        """A console-friendly view of the managed deployment, shaped like the live fleet."""
        path = DESIGNS / f"{self.stack}.json"
        if not path.exists():
            return {"available": False, "stack": self.stack}
        design = json.loads(path.read_text(encoding="utf-8"))
        core = ManagedCore(design, stack=self.stack)
        try:
            sample = core.sample()
        finally:
            core.close()
        cells = sample["cells"]
        return {
            "available": True,
            "stack": self.stack,
            "connected": True,
            "revision": 0,
            "job": {"status": "ready"},
            "summary": {"ues": sample["total"], "probes_ok": sample["healthy"],
                        "registered": None, "pending": 0,
                        "fault": sample["total"] - sample["healthy"]},
            "gnbs": {
                cell["id"]: {"id": cell["id"], "managed": True, "observed": "running",
                             "status": "ready" if cell["healthy"] == cell["expected"] else "fault",
                             "expected": cell["expected"], "healthy": cell["healthy"],
                             "fault": cell["expected"] - cell["healthy"]}
                for cell in cells
            },
            "incidents": {incident["id"]: incident for incident in self.incidents()},
            "orders": [order.model_dump(by_alias=True) for order in self.list_orders()],
        }

    def resources(self) -> list[Resource]:
        resources = resources_from(self._load_document())
        for resource in resources:
            state = self.admin_states.get(resource.id)
            if state:
                resource.administrativeState = state
        return resources

    def resource(self, entity_id: str):
        return next((item for item in self.resources() if item.id == entity_id), None)

    def update_resource(self, resource_id: str, patch: dict):
        resource = self.resource(resource_id)
        if resource is None:
            return None
        allowed = {key: value for key, value in patch.items()
                   if key in {"administrativeState", "operationalState", "name",
                              "description"}}
        if "administrativeState" in allowed and allowed["administrativeState"] not in {
                "locked", "unlocked", "shutdown"}:
            raise ValueError("administrativeState must be locked, unlocked or shutdown")
        for key, value in allowed.items():
            if key == "administrativeState":
                self.admin_states[resource_id] = value
            setattr(resource, key, value)
        self._persist()
        return resource

    def incidents(self) -> list[dict]:
        if self.tracker is None:
            return []
        return self.tracker.list()

    def alarms(self) -> list[Alarm]:
        alarms = alarms_from(self.incidents())
        for alarm in alarms:
            update = self.alarm_updates.get(str(alarm.id))
            if update:
                for key, value in update.items():
                    setattr(alarm, key, value)
        return alarms

    def update_alarm(self, alarm_id: str, patch: dict):
        alarm = self.alarm(alarm_id)
        if alarm is None:
            return None
        allowed = {key: value for key, value in patch.items()
                   if key in {"ackState", "comment", "ackUserId"}}
        if "ackState" in allowed and allowed["ackState"] not in {
                "acknowledged", "unacknowledged"}:
            raise ValueError("ackState must be acknowledged or unacknowledged")
        self.alarm_updates.setdefault(str(alarm.id), {}).update(allowed)
        self._persist()
        return self.alarm(alarm_id)

    def alarm(self, alarm_id: str):
        return next((item for item in self.alarms() if str(item.id) == str(alarm_id)), None)

    def problems(self) -> list[ServiceProblem]:
        problems = problems_from(self.incidents())
        for problem in problems:
            update = self.problem_updates.get(problem.id)
            if update:
                for key, value in update.items():
                    setattr(problem, key, value)
        return problems

    def problem(self, problem_id: str):
        return next((item for item in self.problems() if item.id == problem_id), None)

    def update_problem(self, problem_id: str, patch: dict):
        if not self.problem(problem_id):
            return None
        allowed = {key: value for key, value in patch.items()
                   if key in {"status", "note", "reason",
                              "impactImportanceFactor", "priority", "description"}}
        self.problem_updates.setdefault(problem_id, {}).update(allowed)
        return self.problem(problem_id)

    def catalog(self) -> list[dict]:
        document = self._load_document()
        types = sorted({_resource_type(entity) for entity in document.entities})
        return [{"id": name, "href": f"{BASE}/resourceCatalogManagement/v4/resourceSpecification/{name}",
                 "name": name, "lifecycleStatus": "Active"} for name in types]

    def geographic_sites(self) -> list[dict]:
        document = self._load_document()
        sites = []
        for entity in document.entities:
            if entity.kind not in {"core_site", "cran_site", "cell_site"} or not entity.location:
                continue
            sites.append({"id": entity.id, "href": f"{BASE}/geographicSiteManagement/v4/geographicSite/{entity.id}",
                          "name": entity.name, "siteType": entity.kind,
                          "geometry": {"type": "Point",
                                       "coordinates": [entity.location.lon, entity.location.lat]}})
        return sites

    def create_order(self, order: ResourceOrder) -> ResourceOrder:
        data = order.model_dump(by_alias=True, exclude_none=True)
        data["id"] = uuid4().hex[:16]
        data["href"] = f"{BASE}{ORDER_PATH}/{data['id']}"
        data["state"] = "acknowledged"
        data["orderDate"] = now()
        for index, item in enumerate(data["orderItem"]):
            item.setdefault("id", str(index + 1))
            item["state"] = "acknowledged"
        self.orders[data["id"]] = data
        self._persist()
        return ResourceOrder.model_validate(data)

    def order(self, order_id: str):
        data = self.orders.get(order_id)
        return ResourceOrder.model_validate(_public_order(data)) if data else None

    def list_orders(self) -> list[ResourceOrder]:
        return [ResourceOrder.model_validate(_public_order(order))
                for order in self.orders.values()]

    async def process_order(self, order_id: str):
        order = self.orders.get(order_id)
        if order is None:
            return
        order["state"] = "inProgress"
        for item in order["orderItem"]:
            item["state"] = "inProgress"
        self._persist()
        await self.publish("resourceOrderStateChange", {"resourceOrder": _public_order(order)})
        try:
            async with self._lock:
                result = await asyncio.to_thread(self._apply, order)
            order["state"] = "completed"
            order["completionDate"] = now()
            for item in order["orderItem"]:
                item["state"] = "completed"
                try:
                    item["resource"] = _ordered_resource(item)
                except ValueError:
                    pass
            order["result"] = result
            self._persist()
            await self.publish("resourceOrderStateChange", {"resourceOrder": _public_order(order)})
            for item in order["orderItem"]:
                event = ("resourceCreationNotification" if item["action"] == "add"
                         else "resourceDeletionNotification")
                await self.publish(event, {"resource": item.get("resource")})
        except Exception as error:
            order["state"] = "failed"
            order["completionDate"] = now()
            order["failureReason"] = f"{type(error).__name__}: {error}"
            order.setdefault("note", []).append(
                {"text": f"Order failed: {order['failureReason']}",
                 "date": now(), "author": "anl4"})
            for item in order["orderItem"]:
                item["state"] = "failed"
            self._persist()
            await self.publish("resourceOrderStateChange",
                               {"resourceOrder": _public_order(order)})

    def _apply(self, order: dict):
        if self._apply_order is not None:
            return self._apply_order(order)
        deployment = load_profile(self.profile)
        pools = deployment.pools.pool_map()
        document = self._load_document()
        before = {entity.imsi for entity in document.entities if isinstance(entity, Subscriber)}
        removed_keys: set[str] = set()
        for item in order["orderItem"]:
            operation, parameters = parse_order_item(item)
            if operation == "add_gnb":
                document = add_gnb(document, pools=pools, **parameters)
            elif operation == "append_ues":
                document = append_ues(document, pools=pools, **parameters)
            else:
                document = remove_gnb(document, pools=pools, **parameters)
                gnb_id = parameters["gnb_id"]
                removed_keys.update({f"{gnb_id}-gnb", f"{gnb_id}-ue", f"{gnb_id}-probe"})
        after = {entity.imsi for entity in document.entities if isinstance(entity, Subscriber)}
        removed_imsis = sorted(before - after)
        placed, _ = place(document, deployment)
        design = design_from_inventory(placed)
        core = ManagedCore(design, stack=self.stack)
        try:
            for container in core.client.containers.list(
                    all=True, filters={"label": f"anl4.stack={core.stack}"}):
                if container.labels.get("anl4.entity") in removed_keys:
                    container.remove(force=True)
            if removed_imsis:
                core.mongosh(remove_js(removed_imsis))
            baseline = core.deploy()
        finally:
            core.close()
        self._save(placed, design)
        return baseline

    def register_hub(self, subscription: EventSubscription) -> EventSubscription:
        data = subscription.model_dump(by_alias=True, exclude_none=True)
        data["id"] = uuid4().hex[:12]
        self.hubs[data["id"]] = data
        self._persist()
        return EventSubscription.model_validate(data)

    def delete_hub(self, hub_id: str) -> bool:
        removed = self.hubs.pop(hub_id, None) is not None
        if removed:
            self._persist()
        return removed

    def list_hubs(self) -> list[EventSubscription]:
        return [EventSubscription.model_validate(hub) for hub in self.hubs.values()]

    async def publish(self, event_type: str, payload: dict):
        if self._publisher is not None:
            await self._publisher(event_type, payload)
            return
        if not self.hubs:
            return
        event = EventRecord(eventId=uuid4().hex, eventTime=now(),
                            eventType=event_type, event=payload).model_dump(
            by_alias=True, mode="json")
        async with httpx.AsyncClient(timeout=5) as client:
            for hub in list(self.hubs.values()):
                try:
                    await client.post(hub["callback"], json=event)
                except httpx.HTTPError:
                    continue