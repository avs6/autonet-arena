"""The UE view includes Compose and managed subscribers without inventing state."""

import unittest

from anl4.api.ues import build_rows
from anl4.collectors.live import managed_blocks
from anl4.domain.scenario import generate, load_scenario
from anl4.orchestrator.expansion import expand


class UEViewTests(unittest.TestCase):
    def test_compose_and_managed_probe_mapping(self):
        document = expand(generate(load_scenario("dev-small")), "gnb-test", 2)
        managed = sorted((entity for entity in document.entities if entity.kind == "subscriber"
                          and entity.labels.get("anl4.managed") == "true"), key=lambda entity: entity.imsi)
        sample = {"at": "2026-12-09T00:00:00Z", "ue_blocks": {"block": {
            "gnb_id": "gnb-test",
            "imsis": [entity.imsi for entity in managed],
            "probe": {"at": "2026-12-09T00:00:00Z", "probes": [
                {"status": "healthy", "source_ip": "10.45.0.10", "http_status": 200},
                {"status": "timeout", "source_ip": "10.45.0.11"},
            ]}}}}
        observation = {"subscribers": [{"imsi": "999700000000001", "session": {"registered": True, "session_active": True},
                                        "probe": {"status": "healthy", "source_ip": "10.45.0.1"}}]}
        rows = build_rows(document, sample, observation)
        self.assertEqual(len(rows), 5)
        by_imsi = {row["imsi"]: row for row in rows}
        self.assertEqual(by_imsi[managed[0].imsi]["state"], "healthy")
        self.assertEqual(by_imsi[managed[1].imsi]["state"], "fault")
        self.assertTrue(by_imsi["999700000000001"]["registered"])
        self.assertEqual(by_imsi["999700000000002"]["state"], "pending")

    def test_missing_tunnel_does_not_shift_probe_owners(self):
        document = expand(generate(load_scenario("dev-small")), "gnb-test", 2)
        managed = sorted((entity for entity in document.entities if entity.kind == "subscriber"
                          and entity.labels.get("anl4.managed") == "true"), key=lambda entity: entity.imsi)
        # The first UE's tunnel is missing. The remaining probe names its
        # owner explicitly, so it must stay on the second UE.
        sample = {"at": "2026-12-09T00:00:00Z", "ue_blocks": {"block": {
            "gnb_id": "gnb-test",
            "imsis": [entity.imsi for entity in managed],
            "probe": {"at": "2026-12-09T00:00:00Z", "probes": [
                {"status": "healthy", "source_ip": "10.45.0.11", "imsi": managed[1].imsi},
            ]}}}}
        rows = build_rows(document, sample, None)
        by_imsi = {row["imsi"]: row for row in rows}
        self.assertEqual(by_imsi[managed[0].imsi]["state"], "pending")
        self.assertEqual(by_imsi[managed[1].imsi]["state"], "healthy")
        self.assertEqual(by_imsi[managed[1].imsi]["ue_ip"], "10.45.0.11")

    def test_managed_blocks_filter_by_stack_and_probe_evidence(self):
        sample = {"ue_blocks": {
            "inventory": {"stack": "anl4-inventory",
                          "probe": {"probes": [{"status": "healthy"}]}},
            "legacy": {"stack": None, "probe": {"probes": []}},
            "empty": {"stack": "anl4-inventory", "probe": {"probes": []}},
        }}
        self.assertEqual(set(managed_blocks(sample, "anl4-inventory")), {"inventory"})


if __name__ == "__main__":
    unittest.main()
