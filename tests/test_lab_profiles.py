import tempfile
import unittest
from pathlib import Path

from anl4.domain.lab_profiles import CranDesign, deployment_preview, dump_profile, load_profile, templates
from anl4.domain.profile_store import LabProfileStore
from anl4.domain.scenario import generate, load_scenario
from anl4.domain.store import InventoryConflict, InventoryStore


class LabProfileTests(unittest.TestCase):
    def test_version_history_survives_rename_and_restore_is_a_new_version(self):
        with tempfile.TemporaryDirectory() as directory:
            inventory = InventoryStore(Path(directory) / "inventory.sqlite")
            try:
                defaults = templates()
                store = LabProfileStore(inventory.engine, defaults)
                profile = defaults["dev-small"].model_copy(update={"name": "test-profile"}, deep=True)
                store.save(profile, "first")
                updated = profile.model_copy(update={"name": "test-renamed"}, deep=True)
                updated.network_design[0].gnbs[1].ues = 5
                store.mark_applied(profile.name)
                store.save(updated, "rename", profile.name, 1)
                self.assertEqual(store.active(), updated.name)
                with self.assertRaises(InventoryConflict):
                    store.save(updated, "stale", updated.name, 1)
                restored = store.save(updated, "restore", updated.name, 2, 1)
                self.assertEqual(restored.version, 3)
                self.assertEqual(restored.profile.name, updated.name)
                self.assertEqual(restored.profile.network_design, profile.network_design)
                self.assertEqual(load_profile(dump_profile(restored.profile)), restored.profile)
            finally:
                inventory.close()

    def test_preview_rejects_second_cran_and_preserves_existing_compose_entities(self):
        document = generate(load_scenario("dev-small"))
        profile = templates()["dev-small"].model_copy(deep=True)
        preview, desired = deployment_preview(profile, document, 4, 0)
        self.assertEqual(preview["blockers"], [])
        self.assertEqual(desired.counts()["ue"], 8)
        self.assertTrue(all(entity in desired.entities for entity in document.entities))
        profile.network_design.append(CranDesign(id="second-cran", cell_sites=0, upfs=1, gnbs=[]))
        blocked, desired = deployment_preview(profile, document, 4, 0)
        self.assertIn("one existing C-RAN", blocked["blockers"][0])
        self.assertIsNone(desired)
        self.assertNotEqual(preview["token"], blocked["token"])
