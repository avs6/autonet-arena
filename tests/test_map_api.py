"""The map feed serves the managed deployment and its live probe health."""
import time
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
        design = {
            "sites": [
                {"id": "cran-west", "cells": [{"id": "gnb-west-1", "ues": 3, "imsis": []},
                                              {"id": "gnb-west-2", "ues": 3, "imsis": []}]},
                {"id": "cran-east", "cells": [{"id": "gnb-east-1", "ues": 2, "imsis": []}]},
            ],
        }

        class Inventory:
            def versioned_document(self):
                return 7, legacy

        class Assurance:
            def document(self):
                return managed

            def design(self):
                return design

        sample = {
            "at": "2026-12-12T00:00:00+00:00",
            "ue_blocks": {
                "gnb-west-1": {"gnb_id": "gnb-west-1", "expected_ues": 3,
                               "probe": {"probes": [{"status": "healthy"}] * 3}},
                "gnb-west-2": {"gnb_id": "gnb-west-2", "expected_ues": 3,
                               "probe": {"probes": [{"status": "healthy"}] * 3}},
                "gnb-east-1": {"gnb_id": "gnb-east-1", "expected_ues": 2,
                               "probe": {"probes": [{"status": "unreachable"}] * 2}},
            },
            "gnbs": {"gnb-west-1": {"status": "ready"}, "gnb-west-2": {"status": "ready"},
                     "gnb-east-1": {"status": "fault"}},
        }

        app = FastAPI()
        app.include_router(router)
        app.state.inventory = Inventory()
        app.state.assurance = Assurance()
        app.state.deployment_telemetry = []
        app.state.managed_sample_cache = (time.monotonic(), sample)
        self.client = TestClient(app)

    def test_map_prefers_the_managed_deployment(self):
        data = self.client.get("/api/map").json()
        self.assertEqual(data["revision"], 0)
        self.assertEqual(data["counts"]["gnb"], 3)
        self.assertEqual(data["counts"]["cran_site"], 2)
        self.assertEqual({cran["id"] for cran in data["managed_crans"]},
                         {"cran-west", "cran-east"})
        by_id = {entity["id"]: entity for entity in data["entities"]}
        self.assertEqual(by_id["gnb-west-1"]["status"], "healthy")
        self.assertEqual(by_id["gnb-east-1"]["status"], "fault")
        self.assertEqual(by_id["gnb-west-1"]["source"], "managed")
        self.assertEqual(by_id["gnb-west-1"]["healthy"], 3)
        self.assertEqual(by_id["gnb-west-1"]["expected"], 3)
        self.assertEqual(by_id["gnb-west-1"]["ues"], 3)
        # The legacy Compose gNodeB is not mixed into a managed deployment.
        self.assertNotIn("gnb-compose", by_id)

    def test_map_includes_ues_and_ue_blocks(self):
        data = self.client.get("/api/map").json()
        ues = [entity for entity in data["entities"] if entity["kind"] == "ue"]
        blocks = [entity for entity in data["entities"] if entity["kind"] == "ue_block"]
        self.assertEqual(len(ues), 8)
        self.assertEqual(len(blocks), 3)
        self.assertEqual(ues[0]["status"], "pending")  # probes carry no IMSI attribution here
        self.assertTrue(all("imsi" in entity for entity in ues))


if __name__ == "__main__":
    unittest.main()