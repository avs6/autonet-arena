"""Batched live telemetry from managed containers and shared Open5GS NFs."""

import json
import re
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
# UERANSIM logs the owner of each tunnel when a PDU session comes up:
# [999700001000102|app] ... TUN interface[uesimtun0, 10.66.0.10] is up.
TUN_PATTERN = re.compile(
    r"\[(\d{15})\|app\].*TUN interface\[(uesimtun\d+), ([0-9.]+)\] is up")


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


def _tunnel_owners(container) -> dict[str, str]:
    """Map uesimtunN to IMSI from the UE's own PDU-session log lines.

    UERANSIM numbers tunnels in the order sessions come up, not by IMSI, so
    the probe order alone cannot identify a UE when one session is missing.
    The log line is emitted per successful session and names both the IMSI and
    the tunnel, which makes the join stable across partial failures.
    """
    try:
        lines = container.logs(tail=800).decode(errors="replace").splitlines()
    except Exception:
        return {}
    owners = {}
    for line in lines:
        match = TUN_PATTERN.search(line)
        if match:
            imsi, interface, _ = match.groups()
            owners[interface] = imsi
    return owners


def managed_blocks(sample: dict, stack: str) -> dict:
    """UE blocks from one managed stack that have probe evidence."""
    return {key: block for key, block in sample.get("ue_blocks", {}).items()
            if block.get("stack") == stack and block.get("probe", {}).get("probes")}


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
        probes_by_block = {container.labels.get("anl4.ue_block"): container
                           for container in managed.values()
                           if container.labels.get("anl4.role") == "probe"}
        for entity_id, container in managed.items():
            role = container.labels.get("anl4.role")
            if role == "gnb":
                last = _GNB_COUNTS.get(entity_id)
                if last is None or last[2] != container.id or time.monotonic() - last[0] >= 60:
                    last = (time.monotonic(), _gnb_ue_count(container), container.id)
                    _GNB_COUNTS[entity_id] = last
                gnbs[entity_id] = {"status": container.status, "ue_count": last[1]}
            elif role == "ue":
                probe = managed.get(f"probe-{entity_id}") or probes_by_block.get(entity_id)
                probe_data = _last_probe(probe) if probe else {"status": "unavailable", "probes": []}
                owners = _tunnel_owners(container)
                for item in probe_data.get("probes", []):
                    owner = owners.get(item.get("interface"))
                    if owner:
                        item["imsi"] = owner
                blocks[entity_id] = {
                    "status": container.status, "gnb_id": container.labels.get("anl4.gnb"),
                    "stack": container.labels.get("anl4.stack"),
                    "imsis": [value for value in container.labels.get("anl4.imsis", "").split(",") if value],
                    "expected_ues": len(container.labels.get("anl4.imsis", "").split(",")),
                    "probe": probe_data,
                }
        extended = sample_extended(driver, managed, services)
        try:
            n6 = n6_status()
        except RuntimeError:
            n6 = {"status": "unavailable", "detail": "the legacy Compose lab is not deployed"}
        return {
            "at": datetime.now(timezone.utc).isoformat(), "source": "live", "nfs": nfs,
            "gnbs": gnbs, "ue_blocks": blocks,
            "fronthaul": {name: {"status": "present", "subnet": network.attrs["IPAM"]["Config"][0]["Subnet"]}
                          for name, network in networks.items()},
            "n6": n6,
            **extended,
        }
    finally:
        driver.close()
