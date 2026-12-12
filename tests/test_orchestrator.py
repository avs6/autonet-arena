"""Checks for the inventory transitions behind live RAN expansion."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from anl4.domain.addressing import validate_plan
from anl4.domain.models import GNodeB, InventoryDocument, Subscriber, UE
from anl4.domain.scenario import generate, load_scenario
from anl4.domain.scenario import dump_inventory, load_inventory
from anl4.domain.store import InventoryStore
from anl4.orchestrator.expansion import expand, remove_expansion
from anl4.orchestrator.reconcile import _blocks, reconcile
from anl4.orchestrator.render import gnb_config


class ExpansionTest(unittest.TestCase):
    def test_empty_inventory_bootstraps_actual_lab(self):
        document = expand(InventoryDocument(), "gnb-test", 20)
        self.assertEqual(document.counts()["ue"], 23)
        self.assertEqual(document.address_plan["core-region-live"], "10.203.10.0/24")
        self.assertEqual(document.address_plan["ue-nf-upf-live-dnn-internet"], "10.45.0.0/16")

    def test_add_remove_and_reuse_address_plan(self):
        base = generate(load_scenario("dev-small"))
        first = expand(base, "gnb-test-1", 20)
        second = expand(first, "gnb-test-2", 100)
        validate_plan(second.address_plan)
        self.assertEqual(second.counts()["ue"], base.counts()["ue"] + 120)
        self.assertEqual(len({e.imsi for e in second.entities if isinstance(e, Subscriber)}),
                         second.counts()["subscriber"])
        gnb = next(e for e in first.entities if isinstance(e, GNodeB) and e.id == "gnb-test-1")
        subscribers = {e.id: e for e in first.entities if isinstance(e, Subscriber)}
        ues = [e for e in first.entities if isinstance(e, UE) and e.gnb_id == gnb.id]
        blocks = _blocks(ues, subscribers, gnb.id)
        self.assertEqual([len(chunk) for _, chunk, _ in blocks], [20])
        self.assertEqual(len(_blocks([e for e in second.entities if isinstance(e, UE)
                                      and e.gnb_id == "gnb-test-2"],
                                     {e.id: e for e in second.entities if isinstance(e, Subscriber)},
                                     "gnb-test-2")), 1)
        restored = remove_expansion(second, "gnb-test-1")
        self.assertEqual(restored.counts()["ue"], base.counts()["ue"] + 100)
        self.assertIn("fh-cran-live", restored.address_plan)
        self.assertEqual(restored.address_plan["fh-cran-live"],
                         second.address_plan["fh-cran-live"])
        with self.assertRaises(ValueError):
            remove_expansion(restored, "gnb-test-1")
        gnbs = [e for e in second.entities if isinstance(e, GNodeB)
                and e.id in {"gnb-test-1", "gnb-test-2"}]
        nci_values = []
        for gnb in gnbs:
            path, _ = gnb_config(gnb, "10.203.10.160", "10.96.0.2")
            import yaml
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
            nci_values.append(int(config["nci"], 16))
            self.assertEqual(int(config["nci"], 16) >> (36 - config["idLength"]), gnb.gnb_id)
        self.assertEqual(len(set(nci_values)), 2)

    def test_revision_tracks_desired_state_only(self):
        with tempfile.TemporaryDirectory() as folder:
            store = InventoryStore(Path(folder) / "inventory.sqlite3")
            try:
                document = expand(generate(load_scenario("dev-small")), "gnb-test", 20)
                self.assertEqual(store.replace(document, 0), 1)
                gnb = next(e for e in document.entities if isinstance(e, GNodeB)
                           and e.id == "gnb-test")
                from anl4.domain.models import Deployment
                store.set_deployment(gnb.id, Deployment(status="ready"))
                self.assertEqual(store.revision(), 1)
                self.assertEqual(store.document().counts()["ue"], 23)
                self.assertEqual(store.get(gnb.id)["entity"]["deployment"]["status"], "ready")
                exported = dump_inventory(store.document())
                self.assertNotIn("deployment:", exported)
                self.assertEqual(load_inventory(exported).entities[0].deployment.status, "planned")
                changed = store.document()
                next(entity for entity in changed.entities if entity.id == gnb.id).name = "Renamed"
                store.replace(changed, 1)
                self.assertEqual(store.get(gnb.id)["entity"]["name"], "Renamed")
                self.assertEqual(store.get(gnb.id)["entity"]["deployment"]["status"], "planned")
            finally:
                store.close()

    def test_failure_is_recorded_per_gnb_and_next_gnb_is_attempted(self):
        class FailingDriver:
            attempted = []

            def shared_core_ready(self):
                pass

            def managed_containers(self):
                return {}

            def managed_networks(self):
                return {}

            def legacy_managed_containers(self):
                return self.managed_containers()

            def legacy_managed_networks(self):
                return self.managed_networks()

            def ensure_fronthaul(self, site_id, subnet):
                self.attempted.append(site_id)
                raise RuntimeError(f"Fronthaul unavailable: {site_id}")

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as folder:
            store = InventoryStore(Path(folder) / "inventory.sqlite3")
            try:
                document = expand(expand(InventoryDocument(), "gnb-test-1", 1), "gnb-test-2", 1)
                store.replace(document, 0)
                with patch("anl4.orchestrator.reconcile.DockerDriver", FailingDriver):
                    result = reconcile(store)
                self.assertEqual(result["status"], "failed")
                self.assertEqual(len(result["failures"]), 2)
                self.assertEqual(FailingDriver.attempted, ["cran-live", "cran-live"])
                self.assertEqual(store.get("gnb-test-1")["entity"]["deployment"]["status"], "failed")
                self.assertEqual(store.get("gnb-test-2")["entity"]["deployment"]["status"], "failed")
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
