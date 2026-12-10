"""Milestone 1 exit checks: generation, persistence, revisions and API edits."""

import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
import yaml

from anl4.api.inventory import router
from anl4.domain.addressing import validate_plan
from anl4.domain.scenario import (
    dump_inventory, dump_scenario, generate, load_inventory, load_scenario,
)
from anl4.domain.store import InventoryStore
from anl4.domain.scenario import ScenarioConfig


class InventoryTest(unittest.TestCase):
    def test_bulk_applies_one_revision_and_checks_final_graph(self):
        with tempfile.TemporaryDirectory() as folder:
            inventory = InventoryStore(Path(folder) / "inventory.sqlite3")
            try:
                app = FastAPI()
                app.state.inventory = inventory
                app.include_router(router)
                with TestClient(app) as client:
                    headers = {"X-ANL4-Console": "1", "If-Match": '"0"'}
                    changes = [
                        {"op": "create", "entity": {"id": "region-bulk", "name": "Bulk region", "kind": "region"}},
                        {"op": "create", "entity": {"id": "core-bulk", "name": "Bulk core",
                                                   "kind": "core_site", "region_id": "region-bulk",
                                                   "location": {"lat": 32.7, "lon": -96.8}}},
                    ]
                    response = client.post("/api/inventory/bulk", json={"changes": changes}, headers=headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["revision"], 1)
                    self.assertEqual(inventory.summary()["counts"]["core_site"], 1)
                    self.assertEqual(client.post("/api/inventory/bulk", json={"changes": changes},
                                                 headers=headers).status_code, 409)
            finally:
                inventory.close()

    def test_national_generation_and_yaml_roundtrip(self):
        config = load_scenario("server-national")
        self.assertEqual(config, ScenarioConfig.model_validate(yaml.safe_load(dump_scenario(config))))
        document = generate(config)
        counts = document.counts()
        self.assertEqual(counts["cran_site"], 100)
        self.assertTrue(900 <= counts["gnb"] <= 1100)
        self.assertEqual(counts["ue"], 10000)
        self.assertEqual(counts["subscriber"], 10000)
        self.assertEqual(len({entity.id for entity in document.entities}), len(document.entities))
        validate_plan(document.address_plan)
        again = generate(config)
        self.assertEqual(document.address_plan, again.address_plan)
        self.assertEqual([entity.id for entity in document.entities], [entity.id for entity in again.entities])
        self.assertEqual([entity.created_at for entity in document.entities],
                         [entity.created_at for entity in again.entities])
        del again
        restored = load_inventory(dump_inventory(document))
        self.assertEqual(restored.counts(), counts)
        self.assertEqual(restored.address_plan, document.address_plan)

    def test_api_crud_revision_and_reference_guards(self):
        with tempfile.TemporaryDirectory() as folder:
            inventory = InventoryStore(Path(folder) / "inventory.sqlite3")
            try:
                app = FastAPI()
                app.state.inventory = inventory
                app.include_router(router)
                with TestClient(app) as client:
                    self.assertEqual(client.get("/api/inventory/summary").json()["revision"], 0)
                    preview = client.post("/api/inventory/scenarios/dev-small/preview").json()
                    self.assertEqual(preview["counts"]["ue"], 3)
                    self.assertEqual(client.get("/api/inventory/summary").json()["revision"], 0)
                    headers = {"X-ANL4-Console": "1", "If-Match": '"0"'}
                    loaded = client.post("/api/inventory/scenarios/dev-small/load", headers=headers)
                    self.assertEqual(loaded.status_code, 200, loaded.text)
                    self.assertEqual(loaded.json()["revision"], 1)
                    self.assertEqual(client.post("/api/inventory/scenarios/dev-small/load", headers=headers).status_code, 409)
                    self.assertEqual(client.get("/api/inventory", params={"kind": "gnb", "limit": 1}).json()["total"], 1)
                    plan = client.get("/api/inventory/address-plan").json()["address_plan"]
                    self.assertEqual(plan["core-region-live"], "10.203.10.0/24")
                    self.assertEqual(plan["ue-nf-upf-live-dnn-internet"], "10.45.0.0/16")
                    self.assertEqual(client.delete("/api/inventory/core-live", headers={**headers, "If-Match": '"1"'}).status_code, 422)
                    base_address = client.get("/api/inventory/address-plan").json()["address_plan"]["core-region-live"]
                    extra = {"id": "region-aaa", "name": "Additional region", "kind": "region"}
                    created = client.post("/api/inventory", json=extra,
                                          headers={**headers, "If-Match": '"1"'})
                    self.assertEqual(created.status_code, 201, created.text)
                    self.assertEqual(client.get("/api/inventory/address-plan").json()["address_plan"]["core-region-live"], base_address)
                    extra["name"] = "Renamed region"
                    updated = client.put("/api/inventory/region-aaa", json=extra,
                                         headers={**headers, "If-Match": '"2"'})
                    self.assertEqual(updated.status_code, 200, updated.text)
                    self.assertEqual(client.get("/api/inventory/region-aaa").json()["entity"]["name"], "Renamed region")
                    deleted = client.delete("/api/inventory/region-aaa", headers={**headers, "If-Match": '"3"'})
                    self.assertEqual(deleted.status_code, 200, deleted.text)
                    self.assertEqual(client.get("/api/inventory/region-aaa").status_code, 404)
                    exported = client.get("/api/inventory/export")
                    self.assertEqual(exported.status_code, 200)
                    imported = client.post("/api/inventory/import", content=exported.content,
                                           headers={**headers, "If-Match": '"4"', "Content-Type": "application/yaml"})
                    self.assertEqual(imported.status_code, 200, imported.text)
                    self.assertEqual(imported.json()["counts"]["ue"], 3)
            finally:
                inventory.close()


if __name__ == "__main__":
    unittest.main()
