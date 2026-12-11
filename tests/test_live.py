"""The live hub emits keyed deltas, not per-client snapshots."""
import unittest

from anl4.api.live import delta
from anl4.collectors.live import _tunnel_owners


class TunnelOwnerTests(unittest.TestCase):
    def test_parses_ueransim_session_lines(self):
        class FakeContainer:
            def logs(self, tail):
                return (
                    "[2026-12-11 22:44:29.941] [999700001000101|app] [info] Connection setup "
                    "for PDU session[1] is successful, TUN interface[uesimtun1, 10.66.0.11] is up.\n"
                    "[2026-12-11 22:44:29.948] [999700001000100|app] [info] Connection setup "
                    "for PDU session[1] is successful, TUN interface[uesimtun2, 10.66.0.12] is up.\n"
                ).encode()

        self.assertEqual(_tunnel_owners(FakeContainer()),
                         {"uesimtun1": "999700001000101", "uesimtun2": "999700001000100"})

    def test_last_session_for_a_reused_tunnel_wins(self):
        class FakeContainer:
            def logs(self, tail):
                return (
                    "[999700001000001|app] TUN interface[uesimtun0, 10.66.0.10] is up.\n"
                    "[999700001000002|app] TUN interface[uesimtun0, 10.66.0.11] is up.\n"
                ).encode()

        self.assertEqual(_tunnel_owners(FakeContainer()), {"uesimtun0": "999700001000002"})


class LiveDeltaTests(unittest.TestCase):
    def test_upsert_remove_and_scalar_changes(self):
        previous = {
            "ues": {"a": {"id": "a", "state": "pending"}, "b": {"id": "b", "state": "healthy"}},
            "summary": {"ues": 2},
        }
        current = {
            "ues": {"a": {"id": "a", "state": "healthy"}, "c": {"id": "c", "state": "pending"}},
            "summary": {"ues": 2},
            "revision": 7,
        }
        changes = delta(previous, current)
        self.assertEqual([item["id"] for item in changes["ues"]["upsert"]], ["a", "c"])
        self.assertEqual(changes["ues"]["remove"], ["b"])
        self.assertEqual(changes["revision"], 7)
        self.assertNotIn("summary", changes)

    def test_unchanged_collections_are_omitted(self):
        previous = {"ues": {"a": {"id": "a", "state": "healthy"}}}
        current = {"ues": {"a": {"id": "a", "state": "healthy"}}}
        self.assertEqual(delta(previous, current), {})


if __name__ == "__main__":
    unittest.main()