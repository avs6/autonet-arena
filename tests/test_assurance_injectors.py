"""Live injector commands and per-fault-class chaos targets."""
import unittest
from unittest.mock import patch

from anl4.assurance.injectors import ManagedInjector
from anl4.assurance.state import chaos_targets


DESIGN = {"core": "10.0.0.0/24", "sites": [
    {"id": "cran-west", "n6": "10.0.2.0/24", "edge": "10.0.3.0/24",
     "cells": [{"id": "gnb-west-1", "ues": 3}, {"id": "gnb-west-2", "ues": 2}]},
    {"id": "cran-east", "n6": "10.0.6.0/24", "edge": "10.0.7.0/24",
     "cells": [{"id": "gnb-east-1", "ues": 2}]},
]}


class FakeContainer:
    def __init__(self, name):
        self.name = name
        self.status = "running"

    def stop(self, timeout=2):
        self.status = "exited"

    def start(self):
        self.status = "running"


class FakeCore:
    def __init__(self):
        self.containers = {}
        self.commands = []
        self.restarted = []

    def get(self, key):
        return self.containers.setdefault(key, FakeContainer(key))

    def execute(self, container, argv):
        self.commands.append((container.name, argv))

    def restart_ue(self, key):
        self.restarted.append(key)

    def pfcp_ready(self, container, ip):
        return True

    def close(self):
        pass


class InjectorTests(unittest.TestCase):
    def setUp(self):
        self.core = FakeCore()
        self.injector = ManagedInjector(DESIGN)
        self.injector._core = lambda: self.core
        patcher = patch("anl4.assurance.injectors.ng_setup_ready", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_gnb_down_stops_and_restores(self):
        self.injector.apply("gnb-down", "gnb-west-1")
        self.assertEqual(self.core.get("gnb-west-1-gnb").status, "exited")
        self.injector.clear("gnb-down", "gnb-west-1")
        self.assertEqual(self.core.get("gnb-west-1-gnb").status, "running")
        self.assertEqual(self.core.restarted, ["gnb-west-1"])

    def test_upf_down_restarts_the_site_ues(self):
        self.injector.apply("upf-down", "cran-west-upf")
        self.assertEqual(self.core.get("cran-west-upf").status, "exited")
        self.injector.clear("upf-down", "cran-west-upf")
        self.assertEqual(self.core.get("cran-west-upf").status, "running")
        self.assertEqual(self.core.restarted, ["gnb-west-1", "gnb-west-2"])

    def test_edge_down(self):
        self.injector.apply("edge-down", "cran-east-edge")
        self.assertEqual(self.core.get("cran-east-edge").status, "exited")
        self.injector.clear("edge-down", "cran-east-edge")
        self.assertEqual(self.core.get("cran-east-edge").status, "running")

    def test_n3_blackhole_adds_and_removes_the_drop_rule(self):
        self.injector.apply("n3-blackhole", "gnb-west-1")
        name, argv = self.core.commands[-1]
        self.assertEqual(name, "gnb-west-1-gnb")
        self.assertIn("DROP", argv)
        self.assertIn("2152", argv)
        self.injector.clear("n3-blackhole", "gnb-west-1")
        self.assertIn("-D", self.core.commands[-1][1])

    def test_n6_route_lost_deletes_and_restores_the_route(self):
        self.injector.apply("n6-route-lost", "cran-west")
        name, argv = self.core.commands[-1]
        self.assertEqual(name, "cran-west-upf")
        self.assertIn("del", argv)
        self.assertIn("10.0.3.0/24", argv)
        self.injector.clear("n6-route-lost", "cran-west")
        self.assertIn("replace", self.core.commands[-1][1])


class TargetTests(unittest.TestCase):
    def test_targets_are_selected_per_fault_class(self):
        self.assertEqual(chaos_targets(DESIGN, ["gnb-down"]),
                         {"gnb-west-1": 3, "gnb-west-2": 2, "gnb-east-1": 2})
        self.assertEqual(chaos_targets(DESIGN, ["upf-down"]),
                         {"cran-west-upf": 0, "cran-east-upf": 0})
        self.assertEqual(chaos_targets(DESIGN, ["edge-down"]),
                         {"cran-west-edge": 0, "cran-east-edge": 0})
        self.assertEqual(chaos_targets(DESIGN, ["n6-route-lost"]),
                         {"cran-west": 5, "cran-east": 2})

    def test_mixed_classes_are_rejected(self):
        with self.assertRaises(ValueError):
            chaos_targets(DESIGN, ["gnb-down", "upf-down"])


if __name__ == "__main__":
    unittest.main()