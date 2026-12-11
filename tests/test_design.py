"""The managed scenario generates an inventory and a deployer design that match."""
import unittest
from collections import Counter
from ipaddress import IPv4Network

from anl4.domain.models import InventoryDocument, Region
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario
from anl4.orchestrator.design import design_from_inventory
from anl4.orchestrator.placement import place


class ManagedDesignTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile("laptop")
        self.document = generate(load_scenario("dev-managed"),
                                 pools=self.profile.pools.pool_map())

    def test_managed_inventory_shape_and_pools(self):
        counts = Counter(entity.kind for entity in self.document.entities)
        self.assertEqual(counts["region"], 1)
        self.assertEqual(counts["cran_site"], 2)
        self.assertEqual(counts["gnb"], 3)
        self.assertEqual(counts["ue"], 8)
        self.assertEqual(counts["ue_block"], 3)
        self.assertEqual(self.document.address_plan["core-region-lab"], "10.70.0.0/24")
        self.assertIn("fh-cran-west", self.document.address_plan)
        self.assertIn("ue-nf-upf-cran-west-dnn-internet", self.document.address_plan)
        again = generate(load_scenario("dev-managed"), pools=self.profile.pools.pool_map())
        self.assertEqual([entity.id for entity in self.document.entities],
                         [entity.id for entity in again.entities])

    def test_design_matches_the_inventory(self):
        placed, report = place(self.document, self.profile)
        design = design_from_inventory(placed)
        self.assertEqual(len(design.sites), 2)
        self.assertEqual(sorted(site.tac for site in design.sites), [1, 2])
        self.assertEqual(sum(cell.ues for site in design.sites for cell in site.cells), 8)
        self.assertEqual(design.core, IPv4Network("10.70.0.0/24"))
        self.assertEqual(design.pool, IPv4Network("10.128.0.0/24"))
        self.assertEqual(len({str(site.edge) for site in design.sites}), 2)
        imsis = {imsi for site in design.sites for cell in site.cells for imsi in cell.imsis}
        expected = {entity.imsi for entity in self.document.entities if entity.kind == "subscriber"}
        self.assertEqual(imsis, expected)
        self.assertEqual(report["hosts"]["local"]["cpu_budget"], 16)

    def test_design_rejects_more_than_one_region(self):
        extra = Region(id="region-other", name="Other region")
        document = InventoryDocument(scenario=self.document.scenario,
                                     entities=[*self.document.entities, extra],
                                     address_plan=self.document.address_plan)
        with self.assertRaises(ValueError):
            design_from_inventory(document)


if __name__ == "__main__":
    unittest.main()