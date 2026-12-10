"""Managed incidents require sustained real probe failure and recovery."""

import unittest

from anl4.assurance.managed import ManagedIncidentTracker


def observation(healthy: int):
    return {"gnbs": {"gnb-test": {"status": "running"}},
            "ue_blocks": {"block-test": {"gnb_id": "gnb-test", "status": "running",
                                          "expected_ues": 3,
                                          "probe": {"probes": [{"status": "healthy"} for _ in range(healthy)]}}}}


class ManagedAssuranceTest(unittest.TestCase):
    def test_fault_and_recovery_thresholds(self):
        tracker = ManagedIncidentTracker(failure_threshold=3)
        self.assertEqual(tracker.observe(observation(0), ready=False), [])
        self.assertEqual(tracker.observe(observation(2)), [])
        self.assertEqual(tracker.observe(observation(2)), [])
        opened = tracker.observe(observation(2))
        self.assertEqual(len(opened), 1)
        self.assertEqual(opened[0]["impact"]["affected"], 1)
        self.assertEqual(tracker.observe(observation(3)), [])
        closed = tracker.observe(observation(3))
        self.assertEqual(closed[0]["status"], "recovered")


if __name__ == "__main__":
    unittest.main()
