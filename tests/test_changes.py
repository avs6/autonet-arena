"""Pure inventory changes keep IMSIs contiguous and the design re-derivable."""
import unittest
from collections import Counter

from anl4.domain.models import Subscriber, UeBlock
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario
from anl4.network.changes import add_gnb, append_ues, remove_gnb
from anl4.orchestrator.design import design_from_inventory
from anl4.orchestrator.placement import place


class InventoryChangeTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile("laptop")
        self.pools = self.profile.pools.pool_map()
        self.document = generate(load_scenario("dev-managed"), pools=self.pools)

    def _design(self, document):
        placed, _ = place(document, self.profile)
        return design_from_inventory(placed)

    def test_add_gnb_adds_a_contiguous_block(self):
        updated = add_gnb(self.document, "demo-1", "cran-west", 2, pools=self.pools)
        counts = Counter(entity.kind for entity in updated.entities)
        self.assertEqual(counts["gnb"], 4)
        self.assertEqual(counts["ue"], 10)
        self.assertEqual(counts["ue_block"], 4)
        block = next(entity for entity in updated.entities
                     if isinstance(entity, UeBlock) and entity.gnb_id == "gnb-demo-1")
        self.assertEqual(block.count, 2)
        design = self._design(updated)
        self.assertEqual(sum(cell.ues for site in design.sites for cell in site.cells), 10)
        self.assertIn("gnb-demo-1", {cell.id for site in design.sites for cell in site.cells})

    def test_append_ues_extends_the_block_without_gaps(self):
        updated = append_ues(self.document, "gnb-west-1", 2, pools=self.pools)
        block = next(entity for entity in updated.entities
                     if isinstance(entity, UeBlock) and entity.gnb_id == "gnb-west-1")
        self.assertEqual(block.count, 5)
        imsis = sorted(entity.imsi for entity in updated.entities
                       if isinstance(entity, Subscriber) and entity.imsi.startswith("9997000010001"))
        self.assertEqual(imsis, ["999700001000100", "999700001000101", "999700001000102",
                                 "999700001000103", "999700001000104"])
        design = self._design(updated)
        west = next(site for site in design.sites if site.id == "cran-west")
        cell = next(item for item in west.cells if item.id == "gnb-west-1")
        self.assertEqual(cell.ues, 5)

    def test_remove_gnb_takes_its_ues_and_subscribers(self):
        added = add_gnb(self.document, "demo-1", "cran-west", 2, pools=self.pools)
        removed = remove_gnb(added, "gnb-demo-1", pools=self.pools)
        counts = Counter(entity.kind for entity in removed.entities)
        self.assertEqual(counts["gnb"], 3)
        self.assertEqual(counts["ue"], 8)
        self.assertEqual(counts["subscriber"], 8)
        design = self._design(removed)
        self.assertEqual(sum(cell.ues for site in design.sites for cell in site.cells), 8)

    def test_append_beyond_a_block_limit_fails(self):
        with self.assertRaises(ValueError):
            append_ues(self.document, "gnb-west-1", 100, pools=self.pools)

    def test_unknown_targets_fail(self):
        with self.assertRaises(ValueError):
            add_gnb(self.document, "demo-1", "cran-missing", 1, pools=self.pools)
        with self.assertRaises(ValueError):
            append_ues(self.document, "gnb-missing", 1, pools=self.pools)
        with self.assertRaises(ValueError):
            remove_gnb(self.document, "gnb-missing", pools=self.pools)

    def test_ue_count_variants_split_across_three_gnbs(self):
        for total, counts in ((6, [2, 2, 2]), (8, [3, 3, 2]), (10, [4, 3, 3])):
            scenario = load_scenario("dev-managed").model_copy(
                update={"ues": load_scenario("dev-managed").ues.model_copy(
                    update={"count": total})})
            document = generate(scenario, pools=self.pools)
            blocks = sorted(entity.count for entity in document.entities
                            if isinstance(entity, UeBlock))
            self.assertEqual(blocks, sorted(counts), total)
            self.assertEqual(sum(blocks), total)


if __name__ == "__main__":
    unittest.main()