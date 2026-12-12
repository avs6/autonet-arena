"""The map feed merges managed and inventory entities with live probe health."""
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from anl4.api.map import router
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario


class MapApiTests(unittest.TestCase):
    def setUp(self):
        managed = generate(load_scenario("dev-managed"),
                           pools=load_profile("laptop").pools.pool_map())
        legacy = generate(load_scenario("dev-small"))

        class Inventory:
            def versioned_document(self):
                return 7, legacy

        class Assurance:
            def document(self):
                return managed

        app = FastAPI()
        app.include_router(router)
        app.state.inventory = Inventory()
        app.state.assurance = Assurance()
        app.state.deployment_telemetry = [{"ue_blocks": {
            "west": {"gnb_id": "gnb-west-1", "expected_ues": 3,
                     "probe": {"probes": [{"status": "healthy"}] * 3}},
            "east": {"gnb_id": "gnb-east-1", "expected_ues": 2,
                     "probe": {"probes": [{"status": "unreachable"}] * 2}},
        }}]
        self.client = TestClient(app)

    def test_map_entities_health_and_managed_crans(self):
        data = self.client.get("/api/map").json()
        self.assertEqual(data["revision"], 7)
        self.assertEqual(data["counts"]["gnb"], 4)  # 3 managed + the Compose gNodeB
        self.assertEqual(data["counts"]["cran_site"], 3)  # 2 managed + the Compose C-RAN
        self.assertEqual({cran["id"] for cran in data["managed_crans"]},
                         {"cran-west", "cran-east"})
        by_id = {entity["id"]: entity for entity in data["entities"]}
        self.assertEqual(by_id["gnb-west-1"]["status"], "healthy")
        self.assertEqual(by_id["gnb-east-1"]["status"], "fault")
        self.assertEqual(by_id["gnb-west-1"]["source"], "managed")
        self.assertEqual(by_id["gnb-west-1"]["healthy"], 3)
        self.assertEqual(by_id["gnb-west-1"]["expected"], 3)
        # Legacy Compose entities with coordinates are included from the inventory.
        self.assertIn("gnb-compose", by_id)
        self.assertEqual(by_id["gnb-compose"]["source"], "inventory")


if __name__ == "__main__":
    unittest.main()