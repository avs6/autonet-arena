"""A live sample is available in memory and as a readable Parquet batch."""

import tempfile
import unittest
from pathlib import Path

import pyarrow.parquet as pq

from anl4.telemetry.bus import TelemetryBus


class TelemetryTest(unittest.TestCase):
    def test_sample_fanout_and_parquet_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            bus = TelemetryBus(Path(folder), run_id="test-run")
            batch = bus.publish_sample({
                "at": "2026-12-09T12:00:00+00:00",
                "nfs": {"amf": {"status": "ok", "values": {"ran_ue": 23}}},
                "gnbs": {"gnb-test": {"status": "running", "ue_count": 20}},
                "ue_blocks": {"ue-block-gnb-test-1": {"gnb_id": "gnb-test", "probe": {"probes": []}}},
                "fronthaul": {}, "n6": {"upf_http_healthy": True},
            })
            self.assertEqual(len(batch), 4)
            self.assertEqual(len(bus.memory.events), 4)
            path = next(Path(folder).rglob("*.parquet"))
            rows = pq.read_table(path).to_pylist()
            self.assertEqual(len(rows), 4)
            self.assertEqual({row["run_id"] for row in rows}, {"test-run"})
            self.assertEqual({row["event_type"] for row in rows}, {"metric", "probe"})
            self.assertTrue(all(row["entity_id"] and row["site_id"] for row in rows))


if __name__ == "__main__":
    unittest.main()
