"""Sample the running lab into per-entity signals.

One `collect()` call reads every container state once, then in parallel: gNodeB NG state
(nr-cli), each UE block's latest probe line and recent UE log lines, and each UPF's PFCP
peers and routes. Every signal carries the time it was observed. Nothing here knows about
injected faults.
"""

from __future__ import annotations

import re
import statistics
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from anl4.lab.deployer import Lab
from anl4.topology.models import Topology

TUN_PATTERN = re.compile(r"\[(\d{15})\|app\].*TUN interface\[(uesimtun\d+), ([0-9.]+)\] is up")
REJECT_PATTERN = re.compile(r"(registration reject|registration failed|authentication reject|"
                            r"mac failure|authentication failure|illegal ue|"
                            r"pdu session establishment reject)", re.IGNORECASE)
HISTORY = 90  # samples kept per collector (~3 minutes at 2 s)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SignalStore:
    """Latest signals per entity plus a short history of whole samples."""

    def __init__(self):
        self.latest: dict[str, dict] = {}
        self.history: deque = deque(maxlen=HISTORY)
        self.at: str | None = None
        self.tick = 0

    def push(self, sample: dict[str, dict]):
        self.tick += 1
        self.at = now_iso()
        self.latest = sample
        self.history.append((time.time(), sample))

    def series(self, entity_id: str, samples: int = 3) -> list[dict]:
        return [sample.get(entity_id, {}) for _, sample in list(self.history)[-samples:]]


class Collector:
    def __init__(self):
        self._owners: dict[str, tuple[float, str, dict]] = {}  # ue container -> (t, id, iface->imsi)
        self._upf: dict[str, tuple[float, dict]] = {}

    def collect(self, lab: Lab, topology: Topology) -> dict[str, dict]:
        at = now_iso()
        containers = lab.containers()
        state = {key: container.status for key, container in containers.items()}
        sample: dict[str, dict] = {}

        def running(key):
            return state.get(key) == "running"

        for entity in topology.of_kind("nf", "upf", "router", "edge"):
            sample[entity.id] = {"as_of": at, "running": running(entity.attrs["container"]),
                                 "status": "up" if running(entity.attrs["container"]) else "down"}

        def gnb_signal(gnb):
            key = gnb.attrs["container"]
            if not running(key):
                return gnb.id, {"as_of": at, "running": False, "ng_up": False, "status": "down"}
            status = lab.cli_status(key)
            # No answer from nr-cli means NG state is unknown, not down.
            ng = None if status is None else status.get("is-ngap-up") == "true"
            return gnb.id, {"as_of": at, "running": True, "ng_up": ng,
                            "status": "degraded" if ng is False else "up"}

        def block_signal(block):
            return block.id, self._block(lab, block, containers, at)

        def upf_signal(upf):
            key = upf.attrs["container"]
            if not running(key):
                return upf.id, {}
            cached = self._upf.get(upf.id)
            if cached and time.monotonic() - cached[0] < 5:
                return upf.id, cached[1]
            container = containers[key]
            cran = topology.get(upf.parent)

            def read(*argv):
                try:
                    return lab.execute(container, list(argv))
                except Exception:  # noqa: BLE001 - a failed read is no evidence of a fault
                    return ""

            routes = read("ip", "route")
            metrics = read("curl", "-fsS", "--max-time", "2", f"http://{upf.attrs['pfcp_ip']}:9090/metrics")
            peers = sessions = None
            for line in metrics.splitlines():
                if line.startswith("pfcp_peers_active "):
                    peers = int(float(line.split()[-1]))
                if line.startswith("fivegs_upffunction_upf_sessionnbr "):
                    sessions = int(float(line.split()[-1]))
            # A UPF always has some routes, so an empty answer means unknown, not a missing route.
            data = {"route_ok": cran.attrs["edge"] in routes if routes.strip() else None,
                    "pfcp_peers": peers, "sessions": sessions}
            # Keep good readings only: a repeated bad one would count as several samples to the detectors.
            if data["route_ok"] and peers:
                self._upf[upf.id] = (time.monotonic(), data)
            else:
                self._upf.pop(upf.id, None)
            return upf.id, data

        jobs = ([(gnb_signal, gnb) for gnb in topology.of_kind("gnb")]
                + [(block_signal, block) for block in topology.of_kind("ue_block")]
                + [(upf_signal, upf) for upf in topology.of_kind("upf")])
        with ThreadPoolExecutor(max_workers=12) as pool:
            for entity_id, data in pool.map(lambda job: job[0](job[1]), jobs):
                sample.setdefault(entity_id, {}).update(data)
        for upf in topology.of_kind("upf"):
            signal = sample[upf.id]
            if signal.get("running") and (signal.get("pfcp_peers") == 0 or signal.get("route_ok") is False):
                signal["status"] = "degraded"
        return sample

    def _block(self, lab: Lab, block, containers, at) -> dict:
        expected = block.attrs["count"]
        ue = containers.get(block.attrs["container"])
        probe_container = containers.get(block.attrs["probe_container"])
        if ue is None or ue.status != "running":
            return {"as_of": at, "running": False, "expected": expected, "healthy": 0, "tunnels": 0,
                    "probes": [], "status": "down", "reject": None}
        owners = self._tunnel_owners(ue)
        sample = lab.probe_sample(block.attrs["probe_container"]) if probe_container else None
        probes = []
        for item in (sample or {}).get("probes", []):
            probes.append({"imsi": owners.get(item.get("interface")), "interface": item.get("interface"),
                           "ip": item.get("source_ip"), "status": item.get("status"),
                           "latency_ms": item.get("elapsed_ms"), "error": item.get("detail")})
        healthy = [probe for probe in probes if probe["status"] == "healthy"]
        latencies = [probe["latency_ms"] for probe in healthy if probe["latency_ms"] is not None]
        reject = None
        try:
            lines = ue.logs(tail=60).decode(errors="replace").splitlines() if len(probes) < expected else []
            for line in reversed(lines):
                match = REJECT_PATTERN.search(line)
                if match:
                    reject = line.strip()[-200:]
                    break
        except Exception:  # noqa: BLE001 - log read failure is just no evidence
            pass
        status = ("unknown" if sample is None else "healthy" if len(healthy) == expected else "degraded" if healthy else "down")
        return {"as_of": at, "running": True, "expected": expected, "healthy": len(healthy),
                "tunnels": len(probes), "probes": probes, "status": status,
                "latency_ms": round(statistics.median(latencies)) if latencies else None,
                "stale": sample is None, "reject": reject}

    def _tunnel_owners(self, ue) -> dict[str, str]:
        cached = self._owners.get(ue.name)
        if cached and cached[1] == ue.id and time.monotonic() - cached[0] < 10:
            return cached[2]
        owners = {}
        try:
            for line in ue.logs(tail=800).decode(errors="replace").splitlines():
                match = TUN_PATTERN.search(line)
                if match:
                    imsi, interface, _ = match.groups()
                    owners[interface] = imsi
        except Exception:  # noqa: BLE001
            pass
        self._owners[ue.name] = (time.monotonic(), ue.id, owners)
        return owners
