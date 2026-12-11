import os
import unittest

from anl4.faults.scenarios import read_library, resolve, run_scenario
from anl4.faults.advanced import ADVANCED
from anl4.orchestrator.managed_core import ManagedCore, load_design


class FaultLibraryTests(unittest.TestCase):
    def test_every_shipped_scenario_has_valid_targets(self):
        library = read_library()
        design = load_design()
        self.assertGreaterEqual(len(library), 20)
        for scenario in library.values():
            with self.subTest(scenario=scenario.id):
                first = resolve(scenario, design, 42)
                self.assertEqual(first, resolve(scenario, design, 42))
        self.assertLessEqual(ADVANCED, {step.fault for scenario in library.values() for step in scenario.faults})

    def test_combined_west_faults_share_only_their_own_cells(self):
        scenario = read_library()["west-fibre-upf"]
        design = load_design()
        resolved = resolve(scenario, design, 42, "cran-west")
        self.assertEqual([step.fault for step, *_ in resolved], ["fiber-cut", "upf-down"])
        self.assertTrue(all(set(affected) == {"west-1", "west-2"} for *_, affected in resolved))
        with self.assertRaises(ValueError):
            resolve(scenario, design, 42, "cran-east")


@unittest.skipUnless(os.environ.get("ANL4_MANAGED_FAULT_TESTS") == "1", "runs Docker lab faults")
class ManagedFaultIntegration(unittest.TestCase):
    def test_faults_clear_and_recover_the_ue_baseline(self):
        core = ManagedCore()
        try:
            baseline = core.deploy()
            self.assertEqual(baseline["total"], baseline["healthy"])
            library = read_library()
            representative = ("west-fibre", "east-upf", "west-cell", "west-n3", "west-n6",
                              "east-return", "dual-edge", "west-fibre-upf")
            advanced = tuple(key for key, scenario in library.items() if scenario.faults[0].fault in ADVANCED)
            for key in (*representative, *advanced):
                with self.subTest(scenario=key):
                    result = run_scenario(core, library[key], 42, None, lambda event: None)
                    self.assertTrue(result["passed"], (key, result))
                    self.assertEqual(result["recovered_ues"], baseline["total"])
        finally:
            core.close()
