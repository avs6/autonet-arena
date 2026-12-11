"""Driver selection is pure; the Docker driver only adds the engine calls."""
import unittest

from anl4.domain.profile import HostSpec, load_profile
from anl4.orchestrator.drivers import (
    ContainerSpec, FakeHostDriver, MultiHostNetwork, NetworkSpec, network_driver,
)


class NetworkDriverTests(unittest.TestCase):
    def test_single_host_uses_a_bridge(self):
        profile = load_profile("laptop")
        spec = network_driver(profile).spec_for("core-r1", "10.64.0.0/16", profile.hosts[0])
        self.assertEqual(spec.driver, "bridge")
        self.assertTrue(spec.internal)
        self.assertEqual(spec.mtu, 1500)

    def test_overlay_profile_forces_spanning_networks(self):
        profile = load_profile("laptop-overlay")
        spec = network_driver(profile).spec_for("core-r1", "10.64.0.0/16", profile.hosts[0])
        self.assertEqual(spec.driver, "overlay")
        self.assertTrue(spec.attachable)
        self.assertFalse(spec.internal)
        self.assertEqual(spec.mtu, 1450)

    def test_ipvlan_uses_the_trunk_nic_and_l2_mode(self):
        profile = load_profile("laptop-2vm")
        spec = network_driver(profile, multi_host=True).spec_for(
            "n3-cran-a", "10.65.0.0/16", profile.hosts[1])
        self.assertEqual(spec.driver, "ipvlan")
        self.assertEqual(spec.parent, "eth1")
        self.assertEqual(spec.options["ipvlan_mode"], "l2")

    def test_vlan_sub_interface_is_the_parent(self):
        driver = MultiHostNetwork("ipvlan-l2", "eth1", vlan=100)
        host = HostSpec(name="h", cpu=1, memory_gb=1, roles=["ran"])
        spec = driver.spec_for("n3-cran-a", "10.65.0.0/16", host)
        self.assertEqual(spec.parent, "eth1.100")

    def test_ipvlan_without_a_nic_fails(self):
        driver = MultiHostNetwork("ipvlan-l2", None)
        host = HostSpec(name="h", cpu=1, memory_gb=1, roles=["ran"])
        with self.assertRaises(ValueError):
            driver.spec_for("n3-cran-a", "10.65.0.0/16", host)

    def test_spanning_network_without_a_driver_fails(self):
        with self.assertRaises(ValueError):
            network_driver(load_profile("laptop"), multi_host=True)


class FakeDriverTests(unittest.TestCase):
    def test_records_networks_containers_files_and_starts(self):
        driver = FakeHostDriver()
        driver.ensure_network(NetworkSpec(name="net", subnet="10.64.0.0/24"))
        container_id = driver.create_container(ContainerSpec(
            name="c", image="img", command=["true"], labels={"anl4.stack": "s"}))
        driver.copy_files(container_id, {"/tmp/a": b"x"})
        driver.start(container_id)
        self.assertEqual(driver.started, [container_id])
        self.assertEqual(driver.list_managed("s")[0]["name"], "c")
        self.assertEqual(driver.containers[container_id]["files"]["/tmp/a"], b"x")

    def test_network_subnet_change_is_rejected(self):
        driver = FakeHostDriver()
        driver.ensure_network(NetworkSpec(name="net", subnet="10.64.0.0/24"))
        with self.assertRaises(RuntimeError):
            driver.ensure_network(NetworkSpec(name="net", subnet="10.64.1.0/24"))


if __name__ == "__main__":
    unittest.main()