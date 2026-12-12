"""Docker SDK operations for the isolated dev-small 5G lab."""

import json
from ipaddress import IPv4Network, ip_address

import docker
import yaml
from docker.errors import NotFound
from docker.types import IPAMConfig, IPAMPool

from anl4.network.lab import ROOT


COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
PROJECT = COMPOSE["name"]
CORE_NETWORK = f"{PROJECT}_core"
RAN_IMAGE = COMPOSE["services"]["gnb"]["image"]
PROBE_IMAGE = COMPOSE["services"]["probe"]["image"]


class DockerDriver:
    def __init__(self, client=None):
        self.client = client or docker.from_env(timeout=30)

    def close(self):
        self.client.close()

    def shared_core_ready(self):
        self.client.networks.get(CORE_NETWORK)
        for service in ("db", "amf", "smf", "upf", "edge"):
            containers = self.client.containers.list(filters={"label": [
                f"com.docker.compose.project={PROJECT}", f"com.docker.compose.service={service}",
            ]})
            if len(containers) != 1:
                raise RuntimeError(f"Shared Compose service {service} is not running")

    def managed_containers(self):
        return {container.labels["anl4.entity"]: container for container in
                self.client.containers.list(all=True, filters={"label": "anl4.managed=true"})}

    def managed_networks(self):
        return {network.name: network for network in
                self.client.networks.list(filters={"label": "anl4.managed=true"})}

    def legacy_managed_containers(self):
        """Only the legacy expansion containers; stack-labelled labs are separate."""
        return {key: container for key, container in self.managed_containers().items()
                if "anl4.stack" not in container.labels}

    def legacy_managed_networks(self):
        return {name: network for name, network in self.managed_networks().items()
                if "anl4.stack" not in network.attrs.get("Labels", {})}

    def ensure_fronthaul(self, cran_id: str, subnet: str):
        name = f"anl4-fh-{cran_id}"
        try:
            network = self.client.networks.get(name)
            if network.attrs.get("Labels", {}).get("anl4.managed") != "true":
                raise RuntimeError(f"Network name {name} is already in use")
            actual = network.attrs["IPAM"]["Config"][0]["Subnet"]
            if actual != subnet:
                raise RuntimeError(f"Fronthaul subnet changed for {cran_id}: {actual} != {subnet}")
            return network
        except NotFound:
            return self.client.networks.create(
                name, driver="bridge", internal=True,
                ipam=IPAMConfig(pool_configs=[IPAMPool(subnet=subnet)]),
                labels={"anl4.managed": "true", "anl4.cran": cran_id},
            )

    def free_core_ip(self, subnet: str, preferred: str | None = None) -> str:
        network = self.client.networks.get(CORE_NETWORK)
        network.reload()
        used = {entry["IPv4Address"].partition("/")[0] for entry in network.attrs["Containers"].values()}
        planned = IPv4Network(subnet)
        if preferred and preferred not in used and ip_address(preferred) in planned:
            return preferred
        for offset in range(160, min(240, planned.num_addresses - 1)):
            candidate = str(planned.network_address + offset)
            if candidate not in used:
                return candidate
        raise RuntimeError(f"No free dev-small gNodeB address in {subnet} offset 160-239")

    def create_gnb(self, entity_id: str, revision: int, config_path, config_hash: str,
                   network, core_ip: str, fronthaul_ip: str):
        name = f"anl4-{entity_id}"
        container = self.client.containers.create(
            RAN_IMAGE, ["/UERANSIM/build/nr-gnb", "-c", "/config/gnb.yaml"],
            name=name, detach=True, network=network.name,
            volumes={str(config_path.resolve()): {"bind": "/config/gnb.yaml", "mode": "ro"}},
            restart_policy={"Name": "unless-stopped"},
            labels={"anl4.managed": "true", "anl4.entity": entity_id, "anl4.role": "gnb",
                    "anl4.revision": str(revision), "anl4.config_hash": config_hash},
        )
        try:
            # High-level create assigns a DHCP address even with an endpoint
            # config. Reconnect before start to reserve the requested IP.
            network.disconnect(container)
            network.connect(container, ipv4_address=fronthaul_ip)
            self.client.networks.get(CORE_NETWORK).connect(container, ipv4_address=core_ip)
            container.start()
        except Exception:
            container.remove(force=True)
            raise
        return container

    def create_ue_block(self, block_id: str, revision: int, config_path, config_hash: str,
                        network_name: str, count: int, imsis: list[str], gnb_id: str):
        container = self.client.containers.create(
            RAN_IMAGE, ["/UERANSIM/build/nr-ue", "-c", "/config/ue.yaml", "-n", str(count)],
            name=f"anl4-{block_id}", detach=True, network=network_name,
            volumes={str(config_path.resolve()): {"bind": "/config/ue.yaml", "mode": "ro"}},
            cap_add=["NET_ADMIN"], devices=["/dev/net/tun:/dev/net/tun:rwm"],
            restart_policy={"Name": "unless-stopped"},
            labels={"anl4.managed": "true", "anl4.entity": block_id, "anl4.role": "ue",
                    "anl4.gnb": gnb_id, "anl4.revision": str(revision),
                    "anl4.config_hash": config_hash, "anl4.imsis": ",".join(imsis)},
        )
        container.start()
        return container

    def create_probe(self, block_id: str, revision: int, ue_container, edge_host: str, edge_port: int):
        name = f"probe-{block_id}"
        container = self.client.containers.create(
            PROBE_IMAGE, ["python", "-u", "/lab/probe-fleet.py", "--interval", "5"],
            name=f"anl4-{name}", detach=True, network_mode=f"container:{ue_container.id}",
            volumes={str((ROOT / "lab").resolve()): {"bind": "/lab", "mode": "ro"}},
            environment={"ANL4_EDGE_IP": edge_host, "ANL4_EDGE_PORT": str(edge_port)},
            restart_policy={"Name": "unless-stopped"},
            labels={"anl4.managed": "true", "anl4.entity": name, "anl4.role": "probe",
                    "anl4.ue_block": block_id, "anl4.revision": str(revision),
                    "anl4.edge": f"{edge_host}:{edge_port}"},
        )
        container.start()
        return container

    def mongo_eval(self, script: str) -> dict:
        containers = self.client.containers.list(filters={"label": [
            f"com.docker.compose.project={PROJECT}", "com.docker.compose.service=db",
        ]})
        if len(containers) != 1:
            raise RuntimeError("Shared MongoDB is unavailable")
        result = containers[0].exec_run(["mongosh", "mongodb://db/open5gs", "--quiet", "--eval", script],
                                        demux=True)
        stdout, stderr = result.output
        if result.exit_code:
            raise RuntimeError((stderr or stdout or b"MongoDB command failed").decode(errors="replace")[-500:])
        lines = (stdout or b"").decode(errors="replace").strip().splitlines()
        return json.loads(lines[-1]) if lines else {}

    @staticmethod
    def remove_container(container):
        container.reload()
        if container.status == "running":
            container.stop(timeout=5)
        container.remove(force=True)

    @staticmethod
    def fronthaul_ip(subnet: str, index: int = 0) -> str:
        network = IPv4Network(subnet)
        # Keep gNodeBs above Docker's DHCP range for UE process containers.
        offset = max(192, network.num_addresses // 2 - 12)
        if index < 0 or index + offset >= network.num_addresses - 1:
            raise ValueError(f"Fronthaul address capacity exceeded in {subnet}")
        return str(network.network_address + index + offset)
