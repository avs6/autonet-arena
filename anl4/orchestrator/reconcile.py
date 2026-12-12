"""Bring labeled dev-small RAN inventory into line with actual Docker state."""

import hashlib
import json
import time
from collections import defaultdict
from urllib.parse import urlsplit

from anl4.domain.models import Deployment, EdgeApp, GNodeB, NetworkFunction, Subscriber, UE
from anl4.domain.store import InventoryStore
from anl4.orchestrator.docker_driver import CORE_NETWORK, RAN_IMAGE, DockerDriver
from anl4.orchestrator.render import gnb_config, provision_js, remove_js, ue_config


MANAGED = "anl4.managed"
fronthaul_ip = DockerDriver.fronthaul_ip


def managed(entity) -> bool:
    return entity.labels.get(MANAGED) == "true"


def _blocks(ues: list[UE], subscribers: dict[str, Subscriber], gnb_id: str, size: int = 100):
    ordered = sorted(ues, key=lambda ue: int(subscribers[ue.subscriber_id].imsi))
    result = []
    for ue in ordered:
        imsi = subscribers[ue.subscriber_id].imsi
        if not result or len(result[-1][2]) >= size or int(imsi) != int(result[-1][2][-1]) + 1:
            result.append((f"ue-block-{gnb_id}-{len(result) + 1}", [], []))
        result[-1][1].append(ue)
        result[-1][2].append(imsi)
    return result


def _state(container):
    container.reload()
    return container.status


def _wait_for(check, container, description: str, timeout: int = 45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _state(container) != "running":
            raise RuntimeError(f"{description} exited: {container.logs(tail=25).decode(errors='replace')[-700:]}")
        if check():
            return
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {description}: {container.logs(tail=25).decode(errors='replace')[-700:]}")


def _probe_once(probe_container) -> dict:
    result = probe_container.exec_run(["python", "/lab/probe-fleet.py", "--once"])
    if result.exit_code:
        raise RuntimeError(result.output.decode(errors="replace")[-500:])
    return json.loads(result.output.decode().strip().splitlines()[-1])


def _gnb_ngap_up(container) -> bool:
    names = container.exec_run(["/UERANSIM/build/nr-cli", "--dump"])
    if names.exit_code or not names.output.strip():
        return False
    name = names.output.decode().splitlines()[0].strip()
    status = container.exec_run(["/UERANSIM/build/nr-cli", name, "-e", "status"])
    return status.exit_code == 0 and b"is-ngap-up: true" in status.output


def collect(store: InventoryStore) -> dict:
    """Read one probe record per UE process, plus live Docker state."""
    driver = DockerDriver()
    try:
        containers = driver.legacy_managed_containers()
        blocks = []
        for key, container in sorted(containers.items()):
            if container.labels.get("anl4.role") != "ue":
                continue
            probe = containers.get(f"probe-{key}")
            observations = []
            if probe and _state(probe) == "running":
                try:
                    lines = probe.logs(tail=1).decode().strip().splitlines()
                    observations = json.loads(lines[-1]).get("probes", []) if lines else []
                except (ValueError, RuntimeError):
                    pass
            blocks.append({"id": key, "gnb_id": container.labels.get("anl4.gnb"),
                           "container_status": _state(container),
                           "expected_ues": len(container.labels.get("anl4.imsis", "").split(",")),
                           "probes": observations})
        return {"revision": store.revision(), "blocks": blocks,
                "total_ues": sum(block["expected_ues"] for block in blocks),
                "healthy_ues": sum(sum(p.get("status") == "healthy" for p in block["probes"]) for block in blocks)}
    finally:
        driver.close()


def summarize_sample(sample: dict, revision: int) -> dict:
    blocks = []
    for block_id, block in sorted(sample.get("ue_blocks", {}).items()):
        blocks.append({"id": block_id, "gnb_id": block["gnb_id"],
                       "container_status": block["status"],
                       "expected_ues": block["expected_ues"],
                       "probes": block["probe"].get("probes", [])})
    return {"revision": revision, "sampled_at": sample["at"], "blocks": blocks,
            "total_ues": sum(b["expected_ues"] for b in blocks),
            "healthy_ues": sum(sum(p.get("status") == "healthy" for p in b["probes"]) for b in blocks)}


def reconcile(store: InventoryStore, batch_size: int = 20) -> dict:
    """Converge managed gNodeBs and UEs; shared Compose core stays untouched."""
    document = store.document()
    if document.scenario != "us-dev-small":
        raise ValueError("The Docker driver currently deploys only the dev-small scenario")
    if any(isinstance(entity, NetworkFunction) and managed(entity) for entity in document.entities):
        raise ValueError("Managed AMF, SMF and UPF deployment is not implemented")
    revision = store.revision()
    by_id = {entity.id: entity for entity in document.entities}
    edge = by_id.get("edge-live")
    if not isinstance(edge, EdgeApp):
        raise ValueError("The shared live edge app is missing from inventory")
    endpoint = urlsplit(edge.endpoint)
    if not endpoint.hostname or not endpoint.port:
        raise ValueError("The live edge app needs a host and port")
    gnbs = sorted((entity for entity in document.entities if isinstance(entity, GNodeB) and managed(entity)),
                  key=lambda entity: entity.id)
    cran_gnbs = defaultdict(list)
    for gnb in gnbs:
        cran_gnbs[by_id[gnb.cell_site_id].cran_site_id].append(gnb.id)
    subscribers = {entity.id: entity for entity in document.entities if isinstance(entity, Subscriber)}
    ues_by_gnb: dict[str, list[UE]] = defaultdict(list)
    for entity in document.entities:
        if isinstance(entity, UE) and managed(entity):
            if entity.gnb_id not in {gnb.id for gnb in gnbs}:
                raise ValueError(f"Managed UE {entity.id} must reference a managed gNodeB")
            ues_by_gnb[entity.gnb_id].append(entity)
    if len(gnbs) > 60 or sum(map(len, ues_by_gnb.values())) > 2000:
        raise ValueError("The shared-core dev-small driver supports at most 60 gNodeBs and 2,000 UEs")
    desired_blocks = {block_id for gnb in gnbs for block_id, _, _ in
                      _blocks(ues_by_gnb.get(gnb.id, []), subscribers, gnb.id)}
    desired_ids = {gnb.id for gnb in gnbs} | desired_blocks | {f"probe-{block}" for block in desired_blocks}
    desired_networks = {f"anl4-fh-{cran_id}" for cran_id in cran_gnbs}
    desired_imsis = {subscribers[ue.subscriber_id].imsi for group in ues_by_gnb.values() for ue in group}
    actions = []
    failures = {}
    driver = DockerDriver()
    try:
        if gnbs:
            driver.shared_core_ready()
        containers = driver.legacy_managed_containers()
        for role in ("probe", "ue", "gnb"):
            for entity_id, container in list(containers.items()):
                if container.labels.get("anl4.role") == role and entity_id not in desired_ids:
                    driver.remove_container(container)
                    containers.pop(entity_id)
                    actions.append(f"removed {entity_id}")
                    if role == "ue":
                        old_imsis = set(container.labels.get("anl4.imsis", "").split(","))
                        retired = sorted(old_imsis - desired_imsis)
                        if retired:
                            driver.mongo_eval(remove_js(retired))
        # A shared C-RAN bridge can overlap older per-site subnets. Drain the
        # old endpoints before replacing those networks with the wider subnet.
        for gnb in gnbs:
            existing = containers.get(gnb.id)
            if not existing:
                continue
            existing.reload()
            cran_id = by_id[gnb.cell_site_id].cran_site_id
            desired_name = f"anl4-fh-{cran_id}"
            if desired_name in existing.attrs["NetworkSettings"]["Networks"]:
                continue
            for block_id, _, _ in _blocks(ues_by_gnb.get(gnb.id, []), subscribers, gnb.id):
                for child_id in (f"probe-{block_id}", block_id):
                    child = containers.pop(child_id, None)
                    if child:
                        driver.remove_container(child)
                        actions.append(f"removed {child_id} for fronthaul migration")
            driver.remove_container(existing)
            containers.pop(gnb.id)
            actions.append(f"removed {gnb.id} for fronthaul migration")
        for network_name, network in driver.legacy_managed_networks().items():
            if network_name not in desired_networks:
                network.remove()
                actions.append(f"removed {network_name}")
        link_ips = {}
        for cran_id, ids in cran_gnbs.items():
            name = f"anl4-fh-{cran_id}"
            subnet = document.address_plan[f"fh-{cran_id}"]
            for gnb_id in ids:
                container = containers.get(gnb_id)
                if container:
                    endpoint_info = container.attrs["NetworkSettings"]["Networks"].get(name, {})
                    ip = endpoint_info.get("IPAddress") or (endpoint_info.get("IPAMConfig") or {}).get("IPv4Address")
                    if ip:
                        link_ips[gnb_id] = ip
            used = set(link_ips[gnb_id] for gnb_id in ids if gnb_id in link_ips)
            index = 0
            for gnb_id in ids:
                if gnb_id not in link_ips:
                    while fronthaul_ip(subnet, index) in used:
                        index += 1
                    link_ips[gnb_id] = fronthaul_ip(subnet, index)
                    index += 1
        for wave_start in range(0, len(gnbs), batch_size):
            for gnb in gnbs[wave_start:wave_start + batch_size]:
                try:
                    site = by_id[gnb.cell_site_id]
                    cran_id = site.cran_site_id
                    subnet = document.address_plan[f"fh-{cran_id}"]
                    network = driver.ensure_fronthaul(cran_id, subnet)
                    link_ip = link_ips[gnb.id]
                    existing = containers.get(gnb.id)
                    if existing:
                        existing.reload()
                        core_ip = existing.attrs["NetworkSettings"]["Networks"].get(CORE_NETWORK, {}).get("IPAddress")
                        if not core_ip:
                            core_ip = driver.free_core_ip(document.address_plan["core-region-live"],
                                                          gnb.deployment.ip_addresses.get("core"))
                    else:
                        core_ip = driver.free_core_ip(document.address_plan["core-region-live"],
                                                      gnb.deployment.ip_addresses.get("core"))
                    config_path, config_hash = gnb_config(gnb, core_ip, link_ip)
                    if existing and (existing.labels.get("anl4.config_hash") != config_hash
                                     or _state(existing) != "running"
                                     or existing.attrs["NetworkSettings"]["Networks"].get(network.name, {}).get("IPAddress") != link_ip):
                        for block_id, _, _ in _blocks(ues_by_gnb.get(gnb.id, []), subscribers, gnb.id):
                            for child_id in (f"probe-{block_id}", block_id):
                                child = containers.pop(child_id, None)
                                if child:
                                    driver.remove_container(child)
                        driver.remove_container(existing)
                        existing = None
                        containers.pop(gnb.id, None)
                    if existing is None:
                        store.set_deployment(gnb.id, Deployment(status="starting"))
                        existing = driver.create_gnb(gnb.id, revision, config_path, config_hash, network, core_ip, link_ip)
                        containers[gnb.id] = existing
                        actions.append(f"created {gnb.id}")
                    _wait_for(lambda: _gnb_ngap_up(existing), existing,
                              f"NG Setup for {gnb.id}")
                    store.set_deployment(gnb.id, Deployment(container_id=existing.id, status="ready",
                                         image_digest=RAN_IMAGE, ip_addresses={"core": core_ip, "fronthaul": link_ip}))

                    for block_id, chunk, imsis in _blocks(ues_by_gnb.get(gnb.id, []), subscribers, gnb.id):
                        driver.mongo_eval(provision_js(imsis))
                        config_path, config_hash = ue_config(block_id, subscribers[chunk[0].subscriber_id], link_ip)
                        block = containers.get(block_id)
                        if block and (block.labels.get("anl4.config_hash") != config_hash
                                      or block.labels.get("anl4.imsis") != ",".join(imsis)
                                      or _state(block) != "running"):
                            child = containers.pop(f"probe-{block_id}", None)
                            if child:
                                driver.remove_container(child)
                            driver.remove_container(block)
                            retired = sorted(set(block.labels.get("anl4.imsis", "").split(",")) - desired_imsis - {""})
                            if retired:
                                driver.mongo_eval(remove_js(retired))
                            block = None
                            containers.pop(block_id, None)
                        if block is None:
                            for ue in chunk:
                                store.set_deployment(ue.id, Deployment(status="starting"))
                            block = driver.create_ue_block(block_id, revision, config_path, config_hash,
                                                           network.name, len(chunk), imsis, gnb.id)
                            containers[block_id] = block
                            actions.append(f"created {block_id}")
                        probe_id = f"probe-{block_id}"
                        probe = containers.get(probe_id)
                        if probe:
                            probe.reload()
                            if (_state(probe) != "running" or
                                probe.labels.get("anl4.edge") != f"{endpoint.hostname}:{endpoint.port}" or
                                probe.attrs["HostConfig"]["NetworkMode"] != f"container:{block.id}"):
                                driver.remove_container(probe)
                                probe = None
                                containers.pop(probe_id, None)
                        if probe is None:
                            probe = driver.create_probe(block_id, revision, block,
                                                        endpoint.hostname, endpoint.port)
                            containers[probe_id] = probe
                            actions.append(f"created {probe_id}")
                        _wait_for(lambda: (lambda result: len(result["probes"]) == len(chunk) and
                                   all(item["status"] == "healthy" for item in result["probes"]))(_probe_once(probe)),
                                  block, f"{len(chunk)} UE probes at {gnb.id}", timeout=90)
                        observations = _probe_once(probe)["probes"]
                        for ue, observation in zip(chunk, observations):
                            store.set_deployment(ue.id, Deployment(container_id=block.id, status="ready",
                                                 image_digest=RAN_IMAGE,
                                                 ip_addresses={"ue_tunnel": observation.get("source_ip", "")}))
                except Exception as error:
                    reason = str(error)[-500:] or type(error).__name__
                    failures[gnb.id] = reason
                    store.set_deployment(gnb.id, Deployment(status="failed", reason=reason))
                    for ue in ues_by_gnb.get(gnb.id, []):
                        store.set_deployment(ue.id, Deployment(status="failed", reason=reason))
                    actions.append(f"failed {gnb.id}: {reason}")
        for network_name, network in driver.legacy_managed_networks().items():
            if network_name not in desired_networks:
                network.remove()
                actions.append(f"removed {network_name}")
        return {"revision": revision, "actions": actions, "managed_gnbs": len(gnbs),
                "managed_ues": sum(map(len, ues_by_gnb.values())),
                "status": "failed" if failures else "ready", "failures": failures}
    finally:
        driver.close()
