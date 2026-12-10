"""Batched live telemetry from managed containers and shared Open5GS NFs."""

import json
import time
from datetime import datetime, timezone

from anl4.orchestrator.docker_driver import CORE_NETWORK, DockerDriver, PROJECT
from anl4.network.lab import n6_status
from anl4.collectors.extended import sample_extended


NF_METRICS = {
    "amf": {"gnb", "ran_ue", "amf_session"},
    "smf": {"ues_active", "pfcp_sessions_active"},
    "upf": {"fivegs_upffunction_upf_sessionnbr", "pfcp_peers_active"},
}
_GNB_COUNTS: dict[str, tuple[float, int | None, str]] = {}


def _compose_service(driver: DockerDriver, service: str):
    matches = driver.client.containers.list(filters={"label": [
        f"com.docker.compose.project={PROJECT}", f"com.docker.compose.service={service}",
    ]})
    return matches[0] if len(matches) == 1 else None


def _metrics(container, keys: set[str]) -> dict:
    ip = container.attrs["NetworkSettings"]["Networks"][CORE_NETWORK]["IPAddress"]
    result = container.exec_run(["curl", "-fsS", "--max-time", "2", f"http://{ip}:9090/metrics"])
    if result.exit_code:
        return {"status": "unavailable"}
    values = {}
    for line in result.output.decode(errors="replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in keys:
            try:
                values[parts[0]] = float(parts[1])
            except ValueError:
                continue
    return {"status": "ok", "values": values}


def _gnb_ue_count(container) -> int | None:
    if container.status != "running":
        return None
    try:
        names = container.exec_run(["/UERANSIM/build/nr-cli", "--dump"])
    except Exception:
        return None
    if names.exit_code or not names.output.strip():
        return None
    name = names.output.decode().splitlines()[0].strip()
    try:
        count = container.exec_run(["/UERANSIM/build/nr-cli", name, "-e", "ue-count"])
    except Exception:
        return None
    try:
        return int(count.output.strip()) if count.exit_code == 0 else None
    except ValueError:
        return None


def _last_probe(container) -> dict:
    lines = container.logs(tail=1).decode(errors="replace").strip().splitlines()
    if not lines:
        return {"status": "unavailable", "probes": []}
    try:
        return {"status": "ok", **json.loads(lines[-1])}
    except ValueError:
        return {"status": "unavailable", "probes": []}


def sample() -> dict:
    driver = DockerDriver()
    try:
        managed = driver.managed_containers()
        networks = driver.managed_networks()
        nfs = {}
        services = {}
        for service, keys in NF_METRICS.items():
            container = _compose_service(driver, service)
            services[service] = container
            nfs[service] = _metrics(container, keys) if container else {"status": "unavailable"}
        gnbs = {}
        blocks = {}
        for entity_id, container in managed.items():
            role = container.labels.get("anl4.role")
            if role == "gnb":
                last = _GNB_COUNTS.get(entity_id)
                if last is None or last[2] != container.id or time.monotonic() - last[0] >= 60:
                    last = (time.monotonic(), _gnb_ue_count(container), container.id)
                    _GNB_COUNTS[entity_id] = last
                gnbs[entity_id] = {"status": container.status, "ue_count": last[1]}
            elif role == "ue":
                probe = managed.get(f"probe-{entity_id}")
                blocks[entity_id] = {
                    "status": container.status, "gnb_id": container.labels.get("anl4.gnb"),
                    "imsis": [value for value in container.labels.get("anl4.imsis", "").split(",") if value],
                    "expected_ues": len(container.labels.get("anl4.imsis", "").split(",")),
                    "probe": _last_probe(probe) if probe else {"status": "unavailable", "probes": []},
                }
        extended = sample_extended(driver, managed, services)
        return {
            "at": datetime.now(timezone.utc).isoformat(), "source": "live", "nfs": nfs,
            "gnbs": gnbs, "ue_blocks": blocks,
            "fronthaul": {name: {"status": "present", "subnet": network.attrs["IPAM"]["Config"][0]["Subnet"]}
                          for name, network in networks.items()},
            "n6": n6_status(),
            **extended,
        }
    finally:
        driver.close()
