"""Deployment profiles validate hosts, drivers and pools before any Docker work."""
import copy
import unittest

from anl4.domain.profile import DeploymentProfile, host_entities, load_profile, profile_names


BASE = {
    "name": "test",
    "hosts": [{"name": "local", "cpu": 4, "memory_gb": 8, "roles": ["control", "core", "ran"]}],
    "pools": {
        "core": "10.64.0.0/16", "n3": "10.65.0.0/16", "n6": "10.66.0.0/16",
        "fronthaul": "10.96.0.0/11", "ue": "10.80.0.0/12",
    },
}


def profile(**overrides):
    data = copy.deepcopy(BASE)
    data.update(overrides)
    return DeploymentProfile.model_validate(data)


class ProfileTests(unittest.TestCase):
    def test_shipped_profiles_load(self):
        self.assertIn("laptop", profile_names())
        for name in ("laptop", "laptop-overlay", "laptop-2vm"):
            self.assertTrue(load_profile(name).hosts)

    def test_laptop_is_one_host_with_all_roles(self):
        laptop = load_profile("laptop")
        self.assertEqual(len(laptop.hosts), 1)
        self.assertEqual(set(laptop.hosts[0].roles), {"control", "core", "ran"})
        self.assertEqual(laptop.network.multi_host_driver, "none")

    def test_two_vm_profile_uses_ipvlan_with_a_trunk_nic(self):
        two_vm = load_profile("laptop-2vm")
        self.assertEqual(two_vm.network.multi_host_driver, "ipvlan-l2")
        self.assertTrue(all(host.lab_nic for host in two_vm.hosts))
        self.assertEqual(two_vm.placement, "spread-cran-pods")

    def test_duplicate_host_names_are_rejected(self):
        hosts = copy.deepcopy(BASE["hosts"]) * 2
        with self.assertRaises(ValueError):
            profile(hosts=hosts)

    def test_every_role_must_be_present(self):
        with self.assertRaises(ValueError):
            profile(hosts=[{"name": "local", "cpu": 4, "memory_gb": 8, "roles": ["control", "core"]}])

    def test_ipvlan_requires_lab_nic(self):
        with self.assertRaises(ValueError):
            profile(network={"multi_host_driver": "ipvlan-l2"})

    def test_overlay_is_allowed_on_one_host(self):
        self.assertEqual(profile(network={"multi_host_driver": "overlay"}).network.multi_host_driver,
                         "overlay")

    def test_overlapping_pools_are_rejected(self):
        pools = copy.deepcopy(BASE["pools"])
        pools["n3"] = "10.64.1.0/24"
        with self.assertRaises(ValueError):
            profile(pools=pools)

    def test_pinned_placement_needs_a_map_and_known_hosts(self):
        with self.assertRaises(ValueError):
            profile(placement="pinned")
        with self.assertRaises(ValueError):
            profile(placement="pinned", pinned={"control": "missing"})
        self.assertTrue(profile(placement="pinned", pinned={"control": "local"}).pinned)

    def test_host_entities_come_from_the_profile(self):
        hosts = host_entities(load_profile("laptop-2vm"))
        self.assertEqual([host.id for host in hosts], ["hv1", "hv2"])
        self.assertEqual(hosts[0].docker_endpoint, "ssh://lab@hv1")
        self.assertIn("core", hosts[0].roles)


if __name__ == "__main__":
    unittest.main()