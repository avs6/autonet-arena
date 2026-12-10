"""Turn live samples into portable events and persist them as Parquet batches."""

import json
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, Field


class TelemetryEvent(BaseModel):
    event_type: Literal["metric", "event", "log", "probe", "topology_change", "incident_event", "action_audit"]
    entity_id: str
    entity_kind: str
    site_id: str
    ts: datetime
    run_id: str
    source: str
    payload: dict = Field(default_factory=dict)


SCHEMA = pa.schema([
    ("event_type", pa.string()), ("entity_id", pa.string()),
    ("entity_kind", pa.string()), ("site_id", pa.string()),
    ("ts", pa.timestamp("us")), ("run_id", pa.string()),
    ("source", pa.string()), ("payload_json", pa.string()),
])


class MemorySink:
    def __init__(self, capacity: int = 5000):
        self.events = deque(maxlen=capacity)

    def write(self, batch: list[TelemetryEvent]):
        self.events.extend(batch)


class ParquetSink:
    def __init__(self, root: Path):
        self.root = root

    def write(self, batch: list[TelemetryEvent]):
        if not batch:
            return
        day = batch[0].ts.astimezone(timezone.utc).strftime("%Y-%m-%d")
        folder = self.root / day
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{batch[0].ts.strftime('%H%M%S%f')}-{uuid4().hex}.parquet"
        target = folder / name
        temporary = folder / f".{name}.tmp"
        data = [
            {"event_type": event.event_type, "entity_id": event.entity_id,
             "entity_kind": event.entity_kind, "site_id": event.site_id,
             "ts": event.ts.astimezone(timezone.utc).replace(tzinfo=None),
             "run_id": event.run_id, "source": event.source,
             "payload_json": json.dumps(event.payload, separators=(",", ":"))}
            for event in batch
        ]
        pq.write_table(pa.Table.from_pylist(data, schema=SCHEMA), temporary, compression="zstd")
        temporary.replace(target)


class TelemetryBus:
    def __init__(self, root: Path, run_id: str | None = None):
        self.run_id = run_id or uuid4().hex
        self.memory = MemorySink()
        self.sinks = [self.memory, ParquetSink(root)]

    def publish_sample(self, sample: dict):
        ts = datetime.fromisoformat(sample["at"])
        batch = []

        def add(event_type, entity_id, entity_kind, site_id, source, payload):
            batch.append(TelemetryEvent(event_type=event_type, entity_id=entity_id,
                                        entity_kind=entity_kind, site_id=site_id, ts=ts,
                                        run_id=self.run_id, source=source, payload=payload))

        for nf, values in sample.get("nfs", {}).items():
            add("metric", f"nf-{nf}-live", "network_function",
                "cran-live" if nf == "upf" else "core-live", "open5gs-prometheus", values)
        for gnb, values in sample.get("gnbs", {}).items():
            add("metric", gnb, "gnb", f"site-{gnb}", "ueransim-nr-cli", values)
        for block, values in sample.get("ue_blocks", {}).items():
            add("probe", block, "ue_block", f"site-{values.get('gnb_id', '')}",
                "probe-fleet", values)
        for name, values in sample.get("fronthaul", {}).items():
            add("topology_change", name, "link", name.removeprefix("anl4-fh-"),
                "docker-network", values)
        if "n6" in sample:
            add("metric", "link-n6-compose", "link", "cran-live", "n6-route", sample["n6"])
        for event in sample.get("docker_events", {}).get("events", []):
            entity_id = event["entity_id"]
            add("event", entity_id, "container",
                f"site-{entity_id}" if entity_id.startswith("gnb-") else "core-live",
                "docker-events", event)
        for log in sample.get("nf_logs", []):
            service = log["service"]
            add("log", f"nf-{service}-live", "network_function",
                "cran-live" if service == "upf" else "core-live", "open5gs-log", log)
        for entity_id, values in sample.get("container_resources", {}).items():
            add("metric", entity_id, "container", "core-live", "docker-stats", values)
        if sample.get("link_state"):
            add("metric", "link-n6-compose", "link", "cran-live",
                "upf-link-state", sample["link_state"])
        for incident in sample.get("managed_incident_events", []):
            add("incident_event", incident["gnb_id"], "gnb",
                f"site-{incident['gnb_id']}", "managed-probe-detector", incident)
        # Persist before updating the memory view so sinks agree on a sample.
        self.sinks[1].write(batch)
        self.sinks[0].write(batch)
        return batch
