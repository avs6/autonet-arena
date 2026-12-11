"""Placement is a pure inventory-to-profile function with a budget check."""
import copy
import unittest

from anl4.domain.models import (
    Cell, CellSite, CoreSite, CranSite, DataNetwork, EdgeApp, GNodeB, InventoryDocument,
    Location, NetworkFunction, Region,
)
from anl4.domain.profile import DeploymentProfile, load_profile
from anl4.orchestrator.placement import PlacementError, place


def inventory():
    location = Location(lat=32.78, lon=-96.80)
    entities = [
        Region(id="r1", name="North Texas", location=location),
        CoreSite(id="core1", name="Core", region_id="r1", location=location),
        CranSite(id="cran-a", name="Cran A", region_id="r1", core_site_id="core1", location=location),
        CranSite(id="cran-b", name="Cran B", region_id="r1", core_site_id="core1", location=location),
        CellSite(id="site-a", name="Site A", cran_site_id="cran-a", location=location),
        CellSite(id="site-b", name="Site B", cran_site_id="cran-b", location=location),
        GNodeB(id="gnb-a", name="gNB A", cell_site_id="site-a", cu_site_id="cran-a",
               gnb_id=1, plmn="99970", tac=1, location=location),
        GNodeB(id="gnb-b", name="gNB B", cell_site_id="site-b", cu_site_id="cran-b",
               gnb_id=2, plmn="99970", tac=2, location=location),
        Cell(id="cell-a", name="Cell A", gnb_id="gnb-a", nci=1 << 4, tac=1),
        Cell(id="cell-b", name="Cell B", gnb_id="gnb-b", nci=2 << 4, tac=2),
        DataNetwork(id="dnn", name="Internet", dnn="internet"),
        NetworkFunction(id="amf", name="AMF", nf_type="AMF", site_id="core1"),
        NetworkFunction(id="smf", name="SMF", nf_type="SMF", site_id="core1", controls_upf_ids=["upf-a", "upf-b"]),
        NetworkFunction(id="upf-a", name="UPF A", nf_type="UPF", site_id="cran-a", dnn_ids=["dnn"]),
        NetworkFunction(id="upf-b", name="UPF B", nf_type="UPF", site_id="cran-b", dnn_ids=["dnn"]),
        EdgeApp(id="edge-a", name="Edge A", site_id="cran-a", dnn_id="dnn", endpoint="http://10.0.0.10:8080/"),
        EdgeApp(id="edge-b", name="Edge B", site_id="cran-b", dnn_id="dnn", endpoint="http://10.0.0.11:8080/"),
    ]
    return InventoryDocument(entities=entities)


def profile(**overrides):
    data = {
        "name": "test",
        "hosts": [
            {"name": "local", "cpu": 16, "memory_gb": 32, "roles": ["control", "core", "ran"]},
        ],
        "pools": {
            "core": "10.64.0.0/16", "n3": "10.65.0.0/16", "n6": "10.66.0.0/16",
            "fronthaul": "10.96.0.0/11", "ue": "10.80.0.0/12",
        },
    }
    data.update(overrides)
    return DeploymentProfile.model_validate(data)


class PlacementTests(unittest.TestCase):
    def test_laptop_places_everything_on_one_host(self):
        placed, report = place(inventory(), load_profile("laptop"))
        self.assertEqual(report["pods"]["control"], "local")
        self.assertEqual(report["pods"]["cran-cran-a"], "local")
        self.assertEqual(report["pods"]["cran-cran-b"], "local")
        for entity_id in ("gnb-a", "gnb-b", "upf-a", "edge-a", "amf"):
            entity = next(item for item in placed.entities if item.id == entity_id)
            self.assertEqual(entity.placement.host, "local", entity_id)
        self.assertGreater(report["hosts"]["local"]["cpu"], 0)
        self.assertTrue(any(entity.kind == "host" for entity in placed.entities))

    def test_spread_policy_puts_each_cran_pod_on_a_different_ran_host(self):
        placed, report = place(inventory(), load_profile("profiles/onprem.yaml.example"))
        self.assertEqual(report["pods"]["control"], "cp1")
        self.assertEqual(report["pods"]["core-r1"], "cp1")
        self.assertEqual(report["pods"]["cran-cran-a"], "ran1")
        self.assertEqual(report["pods"]["cran-cran-b"], "ran2")
        self.assertEqual(report["hosts"]["cp1"]["cpu"], 2.0)
        self.assertEqual(report["placements"]["gnb-a"]["host"], "ran1")
        self.assertEqual(report["placements"]["gnb-b"]["host"], "ran2")

    def test_pinned_placement_is_honoured(self):
        two_host = profile(
            hosts=[
                {"name": "local", "cpu": 16, "memory_gb": 32, "roles": ["control", "core"]},
                {"name": "ran2", "cpu": 16, "memory_gb": 32, "roles": ["ran"]},
            ],
            placement="pinned",
            pinned={"control": "local", "core-r1": "local",
                    "cran-cran-a": "ran2", "cran-cran-b": "ran2"},
        )
        _, report = place(inventory(), two_host)
        self.assertEqual(report["pods"]["cran-cran-a"], "ran2")
        self.assertEqual(report["pods"]["core-r1"], "local")

    def test_pinned_placement_without_a_pod_host_fails(self):
        two_host = profile(
            hosts=[
                {"name": "local", "cpu": 16, "memory_gb": 32, "roles": ["control", "core"]},
                {"name": "ran2", "cpu": 16, "memory_gb": 32, "roles": ["ran"]},
            ],
            placement="pinned",
            pinned={"control": "local", "core-r1": "local", "cran-cran-a": "ran2"},
        )
        with self.assertRaises(PlacementError):
            place(inventory(), two_host)

    def test_over_budget_profile_is_rejected_with_a_reason(self):
        tiny = profile(hosts=[{"name": "local", "cpu": 1, "memory_gb": 1,
                               "roles": ["control", "core", "ran"]}])
        with self.assertRaises(PlacementError) as caught:
            place(inventory(), tiny)
        self.assertIn("budget exceeded", str(caught.exception))

    def test_compose_entities_are_left_unplaced(self):
        document = inventory()
        for entity in document.entities:
            if entity.id == "gnb-a":
                entity.labels["anl4.external"] = "compose"
        placed, _ = place(document, load_profile("laptop"))
        gnb = next(item for item in placed.entities if item.id == "gnb-a")
        self.assertIsNone(gnb.placement.host)

    def test_shared_regional_upf_uses_a_core_pod(self):
        document = inventory()
        next(item for item in document.entities if item.id == "cran-a").upf_mode = "shared-regional"
        placed, report = place(document, load_profile("onprem.yaml.example"))
        self.assertIn("upf-r1", report["pods"])
        self.assertEqual(report["pods"]["upf-r1"], "cp1")
        upf = next(item for item in placed.entities if item.id == "upf-a")
        self.assertEqual(upf.placement.pod, "upf-r1")


if __name__ == "__main__":
    unittest.main()