"""The console's managed endpoints create TMF652 orders, never direct writes."""
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from anl4.api.managed import router


class FakeTmf:
    def __init__(self):
        self.orders = {}
        self.processed = []

    def status(self):
        return {"available": True, "healthy": 8, "total": 8, "orders": []}

    def list_orders(self):
        return list(self.orders.values())

    def order(self, order_id):
        return self.orders.get(order_id)

    def create_order(self, order):
        order.id = f"o{len(self.orders) + 1}"
        order.href = f"/tmf-api/resourceOrderManagement/v4/resourceOrder/{order.id}"
        self.orders[order.id] = order
        return order

    async def process_order(self, order_id):
        self.processed.append(order_id)


class ManagedApiTests(unittest.TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(router)
        app.state.tmf = FakeTmf()
        self.client = TestClient(app)
        self.headers = {"X-ANL4-Console": "1"}

    def test_status(self):
        response = self.client.get("/api/managed/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["healthy"], 8)

    def test_add_creates_a_gnodeb_order(self):
        response = self.client.post("/api/managed/orders", headers=self.headers, json={
            "action": "add", "gnb": "demo-1", "cran": "cran-west", "ues": 2})
        self.assertEqual(response.status_code, 201)
        order = self.client.app.state.tmf.orders["o1"]
        resource = order.orderItem[0].resource
        self.assertEqual(resource["resourceType"], "GNodeB")
        self.assertEqual(resource["name"], "demo-1")
        self.assertEqual(order.state, "acknowledged")

    def test_add_ues_creates_a_ueblock_order(self):
        response = self.client.post("/api/managed/orders", headers=self.headers, json={
            "action": "add-ues", "gnb": "gnb-west-1", "ues": 3})
        self.assertEqual(response.status_code, 201)
        resource = self.client.app.state.tmf.orders["o1"].orderItem[0].resource
        self.assertEqual(resource["resourceType"], "UeBlock")
        self.assertEqual(resource["resourceCharacteristic"][0]["value"], "gnb-west-1")

    def test_delete_creates_a_delete_order(self):
        response = self.client.post("/api/managed/orders", headers=self.headers, json={
            "action": "delete", "gnb": "gnb-demo-1"})
        self.assertEqual(response.status_code, 201)
        item = self.client.app.state.tmf.orders["o1"].orderItem[0]
        self.assertEqual(item.action, "delete")
        self.assertEqual(item.resource["id"], "gnb-demo-1")

    def test_write_requires_console_header(self):
        response = self.client.post("/api/managed/orders", json={"action": "add", "gnb": "demo-1"})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()