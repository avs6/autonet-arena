"""TMF tier-1 mapping, TMF630 behaviour and the order state machine."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario
from anl4.tmf.behavior import apply_fields, apply_filter, page, sort_items
from anl4.tmf.models import EventSubscription, OrderItem, Resource, ResourceOrder
from anl4.tmf.router import router
from anl4.tmf.service import (
    TmfService, alarms_from, parse_order_item, problems_from, resources_from,
)


class BehaviorTests(unittest.TestCase):
    def test_filter_equality_not_equal_and_or_lists(self):
        items = [{"name": "A", "state": "raised"}, {"name": "B", "state": "cleared"},
                 {"name": "C", "state": "raised"}]
        self.assertEqual(apply_filter(items, "state=raised"), [items[0], items[2]])
        self.assertEqual(apply_filter(items, "state!=raised"), [items[1]])
        self.assertEqual(apply_filter(items, "name=A,C"), [items[0], items[2]])

    def test_fields_sort_and_pagination(self):
        items = [{"id": "a", "name": "B"}, {"id": "b", "name": "A"}]
        self.assertEqual(apply_fields(items[0], "id"), {"id": "a"})
        self.assertEqual([item["name"] for item in sort_items(items, "name")], ["A", "B"])
        self.assertEqual(page(items, 1, 5), [items[1]])


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.document = generate(load_scenario("dev-managed"),
                                 pools=load_profile("laptop").pools.pool_map())

    def test_resources_cover_the_inventory(self):
        resources = resources_from(self.document)
        types = {resource.resourceType for resource in resources}
        self.assertTrue({"GNodeB", "UPF", "UeBlock", "Site"} <= types)
        gnb = next(resource for resource in resources if resource.id == "gnb-west-1")
        characteristics = {item.name: item.value for item in gnb.resourceCharacteristic}
        self.assertEqual(characteristics["gnbId"], 1)
        self.assertEqual(characteristics["tac"], 1)
        self.assertEqual(gnb.place["role"], "geographicSite")
        self.assertEqual(gnb.place["id"], "gnb-west-1-place")
        self.assertEqual(gnb.resourceSpecification["id"], "GNodeB")

    def test_alarms_and_problems_follow_incident_state(self):
        incidents = [{"id": "inc1", "gnb_id": "gnb-west-1", "status": "detected",
                      "opened_at": "2026-12-11T00:00:00Z", "finding": "probe failure"}]
        alarm = alarms_from(incidents)[0]
        self.assertEqual(alarm.state, "raised")
        self.assertEqual(alarm.alarmedObject.id, "gnb-west-1")
        self.assertEqual(problems_from(incidents)[0].status, "acknowledged")
        incidents[0].update(status="recovered", recovered_at="2026-12-11T00:05:00Z")
        self.assertEqual(alarms_from(incidents)[0].state, "cleared")
        self.assertEqual(problems_from(incidents)[0].status, "resolved")


class OrderItemTests(unittest.TestCase):
    def test_add_gnodeb(self):
        operation, parameters = parse_order_item({
            "action": "add", "resource": {
                "resourceType": "GNodeB", "name": "gnb-tmf-1",
                "resourceCharacteristic": [{"name": "cran", "value": "cran-west"},
                                           {"name": "ueCount", "value": 2}]}})
        self.assertEqual(operation, "add_gnb")
        self.assertEqual(parameters, {"key": "tmf-1", "cran_id": "cran-west", "ues": 2})

    def test_append_ueblock(self):
        operation, parameters = parse_order_item({
            "action": "add", "resource": {
                "resourceType": "UeBlock", "name": "gnb-west-1",
                "resourceCharacteristic": [{"name": "gnb", "value": "west-1"},
                                           {"name": "ueCount", "value": 3}]}})
        self.assertEqual(operation, "append_ues")
        self.assertEqual(parameters, {"gnb_id": "gnb-west-1", "count": 3})

    def test_delete_gnodeb(self):
        operation, parameters = parse_order_item({
            "action": "delete", "resource": {"id": "gnb-west-1", "resourceType": "GNodeB"}})
        self.assertEqual(operation, "remove_gnb")
        self.assertEqual(parameters, {"gnb_id": "gnb-west-1"})

    def test_unsupported_item_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_order_item({"action": "modify", "resource": {"resourceType": "GNodeB"}})


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.document = generate(load_scenario("dev-managed"),
                                 pools=load_profile("laptop").pools.pool_map())

    def test_order_runs_to_completed_and_publishes_events(self):
        events = []

        async def publisher(event_type, payload):
            events.append((event_type, payload))

        service = TmfService(document=self.document, publisher=publisher, persist=False,
                             apply_order=lambda order: {"healthy": 10, "total": 10})
        order = service.create_order(ResourceOrder(orderItem=[OrderItem(
            action="add", resource={"resourceType": "GNodeB", "name": "tmf-1",
                                    "resourceCharacteristic": [
                                        {"name": "cran", "value": "cran-west"},
                                        {"name": "ueCount", "value": 2}]})]))
        asyncio.run(service.process_order(order.id))
        stored = service.orders[order.id]
        self.assertEqual(stored["state"], "completed")
        self.assertEqual(stored["orderItem"][0]["state"], "completed")
        self.assertEqual(stored["result"], {"healthy": 10, "total": 10})
        kinds = [event[0] for event in events]
        self.assertIn("resourceOrderStateChange", kinds)
        self.assertIn("resourceCreationNotification", kinds)

    def test_patch_resource_updates_administrative_state(self):
        service = TmfService(document=self.document, persist=False)
        resource = service.update_resource("gnb-west-1", {"administrativeState": "locked"})
        self.assertEqual(resource.administrativeState, "locked")
        self.assertEqual(service.resource("gnb-west-1").administrativeState, "locked")
        with self.assertRaises(ValueError):
            service.update_resource("gnb-west-1", {"administrativeState": "broken"})
        self.assertIsNone(service.update_resource("missing", {"administrativeState": "locked"}))

    def test_patch_alarm_sets_ack_state(self):
        class Tracker:
            def list(self):
                return [{"id": "inc1", "gnb_id": "gnb-west-1", "status": "detected",
                         "opened_at": "2026-12-11T00:00:00Z", "finding": "probe failure"}]
        service = TmfService(document=self.document, tracker=Tracker(), persist=False)
        alarm = service.alarms()[0]
        updated = service.update_alarm(str(alarm.id), {"ackState": "acknowledged"})
        self.assertEqual(updated.ackState, "acknowledged")
        self.assertEqual(service.alarm(str(alarm.id)).ackState, "acknowledged")
        with self.assertRaises(ValueError):
            service.update_alarm(str(alarm.id), {"ackState": "maybe"})
        self.assertIsNone(service.update_alarm("0", {"ackState": "acknowledged"}))

    def test_failed_apply_marks_the_order_failed(self):
        async def publisher(event_type, payload):
            return None

        def failing(order):
            raise RuntimeError("lab refused")

        service = TmfService(document=self.document, publisher=publisher, apply_order=failing,
                             persist=False)
        order = service.create_order(ResourceOrder(orderItem=[OrderItem(
            action="delete", resource={"id": "gnb-west-1", "resourceType": "GNodeB"})]))
        asyncio.run(service.process_order(order.id))
        self.assertEqual(service.orders[order.id]["state"], "failed")
        self.assertIn("lab refused", service.orders[order.id]["failureReason"])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.document = generate(load_scenario("dev-managed"),
                                 pools=load_profile("laptop").pools.pool_map())

    def test_completed_order_and_hub_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            service = TmfService(document=self.document, persist=True,
                                 state_dir=Path(directory),
                                 apply_order=lambda order: {"healthy": 10, "total": 10})
            order = service.create_order(ResourceOrder(orderItem=[OrderItem(
                action="add", resource={"resourceType": "GNodeB", "name": "p-1"})]))
            asyncio.run(service.process_order(order.id))
            service.register_hub(EventSubscription(callback="http://127.0.0.1:9/events"))
            restarted = TmfService(document=self.document, persist=True,
                                   state_dir=Path(directory))
            self.assertEqual(restarted.orders[order.id]["state"], "completed")
            self.assertEqual(len(restarted.hubs), 1)

    def test_interrupted_order_is_failed_on_load(self):
        with tempfile.TemporaryDirectory() as directory:
            service = TmfService(document=self.document, persist=True,
                                 state_dir=Path(directory))
            order = service.create_order(ResourceOrder(orderItem=[OrderItem(
                action="add", resource={"resourceType": "GNodeB", "name": "p-1"})]))
            restarted = TmfService(document=self.document, persist=True,
                                   state_dir=Path(directory))
            self.assertEqual(restarted.orders[order.id]["state"], "failed")
            self.assertIn("restarted", restarted.orders[order.id]["failureReason"])


class RouterTests(unittest.TestCase):
    class Fake:
        def resources(self):
            return [Resource(id="g1", name="g1", resourceType="GNodeB")]

        def resource(self, resource_id):
            return None

        def alarms(self):
            return []

        def problems(self):
            return []

        def list_orders(self):
            return []

        def catalog(self):
            return [{"id": "GNodeB"}]

        def geographic_sites(self):
            return []

        def list_hubs(self):
            return []

        def create_order(self, order):
            order.id = "o1"
            order.href = "/tmf-api/resourceOrderManagement/v4/resourceOrder/o1"
            return order

        async def process_order(self, order_id):
            return None

    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        app.state.tmf = self.Fake()
        self.client = TestClient(app)

    def test_resource_list_has_tmf630_headers(self):
        response = self.client.get("/tmf-api/resourceInventoryManagement/v4/resource")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Total-Count"], "1")
        self.assertEqual(response.json()[0]["id"], "g1")

    def test_missing_resource_returns_404(self):
        response = self.client.get("/tmf-api/resourceInventoryManagement/v4/resource/nope")
        self.assertEqual(response.status_code, 404)

    def test_create_order_returns_201_and_location(self):
        response = self.client.post(
            "/tmf-api/resourceOrderManagement/v4/resourceOrder",
            json={"orderItem": [{"action": "add", "resource": {"name": "tmf-1"}}]})
        self.assertEqual(response.status_code, 201)
        self.assertIn("/resourceOrder/o1", response.headers["Location"])


if __name__ == "__main__":
    unittest.main()