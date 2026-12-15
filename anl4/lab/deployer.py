"""Deploy a Topology onto one Docker Engine: Open5GS core, a UPF per C-RAN, UERANSIM RAN.

`desired(topology)` turns the topology into container and network specs. `plan()` compares
them with what is running (pure). `Lab.apply()` reconciles: it creates, recreates or removes
only what changed, then waits for readiness from the lab itself (NRF registrations, PFCP
association, NG Setup, UE probes).
"""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from ipaddress import IPv4Network
from pathlib import Path

import docker
import yaml
from docker.errors import APIError, NotFound
from docker.types import IPAMConfig, IPAMPool

from anl4.config import CONFIG
from anl4.lab.images import CORE_IMAGE, DB_IMAGE, EDGE_IMAGE, PROBE_IMAGE, RAN_IMAGE
from anl4.topology.generator import CORE_NFS
from anl4.topology.models import Topology

ASSETS = Path(__file__).parent / "assets"
LABEL = "anl4.stack"


def asset(name: str) -> bytes:
    return (ASSETS / name).read_bytes().replace(b"\r\n", b"\n")


def provision_js(imsis: list[str]) -> str:
    return f"globalThis.ANL4_IMSIS = {json.dumps(imsis)};\n" + asset("subscriber.js").decode()


def archive(files: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as bundle:
        for path, data in files.items():
            item = tarfile.TarInfo(path.lstrip("/"))
            item.size = len(data)
            item.mode = 0o755 if path.endswith(".sh") else 0o644
            bundle.addfile(item, io.BytesIO(data))
    return buffer.getvalue()


def wait_until(check, description: str, timeout: float = 90, interval: float = 1):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except (APIError, NotFound, RuntimeError):
            pass
        time.sleep(interval)
    raise RuntimeError(f"Timed out waiting for {description}")


@dataclass
class NetSpec:
    key: str
    cidr: str
    internal: bool = True


@dataclass
class ContainerSpec:
    key: str
    entity: str
    role: str
    image: str
    command: list[str]
    attachments: list[tuple[str, str, str]] = field(default_factory=list)  # (net key, ip, alias)
    files: dict[str, bytes] = field(default_factory=dict)
    options: dict = field(default_factory=dict)
    stock: tuple[str, dict] | None = None  # (nf, render inputs) for Open5GS configs
    labels: dict = field(default_factory=dict)
    needs: list[str] = field(default_factory=list)  # keys of the containers that have to start first

    def compose_labels(self, stack: str) -> dict:
        """Make Docker Desktop and `docker compose -p <stack>` treat the lab as one group, started in order."""
        return {"com.docker.compose.project": stack, "com.docker.compose.service": self.key,
                "com.docker.compose.container-number": "1", "com.docker.compose.oneoff": "False",
                "com.docker.compose.depends_on": ",".join(f"{key}:service_started:false" for key in self.needs)}

    @property
    def fingerprint(self) -> str:
        spec = json.dumps([self.image, self.command, self.attachments, self.options,
                           self.stock, sorted(self.labels.items()), self.compose_labels("")], sort_keys=True, default=str)
        return hashlib.sha256(spec.encode() + archive(dict(sorted(self.files.items())))).hexdigest()[:16]


def desired(topology: Topology) -> tuple[list[NetSpec], list[ContainerSpec]]:
    region = topology.region.attrs
    core_net = region["core_net"]
    pool, gateway = region["ue_pool"], region["ue_gateway"]
    crans = topology.of_kind("cran")
    upfs = {cran.id: topology.get(f"{cran.id}-upf") for cran in crans}
    nets = [NetSpec("core", core_net)]
    for cran in crans:
        for key in ("fronthaul", "n3", "n6", "edge"):
            # Internal bridges drop routed off-subnet traffic; N6 and edge need routing.
            nets.append(NetSpec(f"{cran.id}-{key}", cran.attrs[key], internal=key not in {"n6", "edge"}))
    specs: list[ContainerSpec] = []
    db = topology.core_nf("db")
    specs.append(ContainerSpec("db", db.id, "db", DB_IMAGE, ["mongod", "--bind_ip_all"],
                               [("core", db.attrs["ip"], "db")]))
    session = [{"subnet": pool, "gateway": gateway, "dnn": "internet"}]
    for nf in CORE_NFS:
        entity = topology.core_nf(nf)
        inputs: dict = {"ip": entity.attrs["ip"]}
        if nf == "amf":
            inputs["tacs"] = [cran.attrs["tac"] for cran in crans]
            inputs["plmn"] = [topology.spec.mcc, topology.spec.mnc]
        if nf == "smf":
            inputs["session"] = session
            inputs["upfs"] = [{"address": upfs[cran.id].attrs["pfcp_ip"], "tac": cran.attrs["tac"]}
                              for cran in crans]
        specs.append(_nf(nf, nf, entity.id, [("core", entity.attrs["ip"], nf)], inputs, needs=[specs[-1].key]))
    for cran in crans:
        upf, router, edge = upfs[cran.id], topology.get(f"{cran.id}-router"), topology.get(f"{cran.id}-edge")
        specs.append(ContainerSpec(
            router.attrs["container"], router.id, "router", EDGE_IMAGE,
            ["sh", "-ec", f"ip route del default || true; ip route replace {pool} via {upf.attrs['n6_ip']}; "
                          "exec sleep infinity"],
            [(f"{cran.id}-n6", router.attrs["n6_ip"], "router"),
             (f"{cran.id}-edge", router.attrs["edge_ip"], "router")],
            options={"cap_add": ["NET_ADMIN"], "sysctls": {"net.ipv4.ip_forward": "1"}}))
        specs.append(ContainerSpec(
            edge.attrs["container"], edge.id, "edge", EDGE_IMAGE,
            ["sh", "-ec", f"ip route del default || true; ip route replace {pool} via {router.attrs['edge_ip']}; "
                          f"ip route replace {cran.attrs['n6']} via {router.attrs['edge_ip']}; "
                          "exec httpd -f -p 8080 -h /tmp"],
            [(f"{cran.id}-edge", edge.attrs["ip"], "edge")], {"/tmp/health": b"anl4-edge-ok\n"},
            {"cap_add": ["NET_ADMIN"]}))
        setup = (f"ip route del default || true; ip tuntap add name ogstun mode tun; "
                 f"ip addr add {gateway}/{IPv4Network(pool).prefixlen} dev ogstun; ip link set ogstun up; "
                 f"ip route replace {cran.attrs['edge']} via {router.attrs['n6_ip']}; ")
        specs.append(_nf(
            upf.attrs["container"], "upf", upf.id,
            [("core", upf.attrs["pfcp_ip"], upf.id), (f"{cran.id}-n3", upf.attrs["n3_ip"], "upf"),
             (f"{cran.id}-n6", upf.attrs["n6_ip"], "upf")],
            {"pfcp": upf.attrs["pfcp_ip"], "gtpu": upf.attrs["n3_ip"], "session": session},
            setup, {"user": "root", "cap_add": ["NET_ADMIN"], "devices": ["/dev/net/tun:/dev/net/tun:rwm"],
                    "sysctls": {"net.ipv4.ip_forward": "1"}},
            needs=["smf", router.attrs["container"], edge.attrs["container"]]))
        for gnb in topology.children(cran.id, "gnb"):
            block = topology.children(gnb.id, "ue_block")[0]
            config = yaml.safe_load(asset("gnb.yaml"))
            config.update(mcc=topology.spec.mcc, mnc=topology.spec.mnc, tac=gnb.attrs["tac"],
                          nci=f"0x{gnb.attrs['nci']:09x}", linkIp=gnb.attrs["fh_ip"],
                          ngapIp=gnb.attrs["n2_ip"], gtpIp=gnb.attrs["n3_ip"],
                          amfConfigs=[{"address": gnb.attrs["amf_ip"], "port": 38412}])
            specs.append(ContainerSpec(
                gnb.attrs["container"], gnb.id, "gnb", RAN_IMAGE,
                ["sh", "/tmp/gnb.sh"],
                [("core", gnb.attrs["n2_ip"], gnb.id), (f"{cran.id}-fronthaul", gnb.attrs["fh_ip"], gnb.id),
                 (f"{cran.id}-n3", gnb.attrs["n3_ip"], gnb.id)],
                {"/tmp/ran.yaml": yaml.safe_dump(config).encode(), "/tmp/gnb.sh": asset("gnb.sh")},
                {"cap_add": ["NET_ADMIN"]}, needs=["amf", upf.attrs["container"]]))
            ue = yaml.safe_load(asset("ue.yaml"))
            ue.update(supi=f"imsi-{block.attrs['imsis'][0]}", mcc=topology.spec.mcc, mnc=topology.spec.mnc,
                      gnbSearchList=[gnb.attrs["fh_ip"]])
            ue_spec = ContainerSpec(
                block.attrs["container"], block.id, "ue", RAN_IMAGE,
                ["/UERANSIM/build/nr-ue", "-c", "/tmp/ran.yaml", "-n", str(block.attrs["count"])],
                [(f"{cran.id}-fronthaul", block.attrs["fh_ip"], block.id)],
                {"/tmp/ran.yaml": yaml.safe_dump(ue).encode()},
                {"cap_add": ["NET_ADMIN"], "devices": ["/dev/net/tun:/dev/net/tun:rwm"]},
                labels={"anl4.imsis": ",".join(block.attrs["imsis"])}, needs=[gnb.attrs["container"]])
            specs.append(ue_spec)
            edge_ip = topology.get(f"{cran.id}-edge").attrs["ip"]
            specs.append(ContainerSpec(
                block.attrs["probe_container"], block.id, "probe", PROBE_IMAGE,
                ["python", "-u", "/tmp/probe-fleet.py", "--interval", "2"],
                files={"/tmp/probe.py": asset("probe.py"), "/tmp/probe-fleet.py": asset("probe-fleet.py")},
                options={"network_mode": f"container:{block.attrs['container']}",
                         "environment": {"ANL4_EDGE_IP": edge_ip}},
                # Docker pins container:<name> to the UE container's ID, so a new UE needs a new probe.
                labels={"anl4.netns": ue_spec.fingerprint}, needs=[ue_spec.key]))
    return nets, specs


def _nf(key, nf, entity, attachments, inputs, setup="", options=None, needs=()) -> ContainerSpec:
    start = f"{setup}exec /opt/open5gs/bin/open5gs-{nf}d -c /tmp/arena-nf.yaml"
    return ContainerSpec(key, entity, nf, CORE_IMAGE, [], attachments, options={
        "entrypoint": ["/bin/sh", "-ec", start], "environment": {"DB_URI": "mongodb://db/open5gs"},
        **(options or {})}, stock=(nf, inputs), needs=list(needs))


def render_nf(nf: str, config: dict, inputs: dict) -> dict:
    """Adjust the image's stock Open5GS config for this lab."""
    if nf in {"udr", "pcf"} or "db_uri" in config:
        config["db_uri"] = "mongodb://db/open5gs"
    section = config[nf]
    if nf == "amf":
        section["ngap"]["server"] = [{"address": inputs["ip"]}]
        mcc, mnc = inputs["plmn"]
        section["tai"] = [{"plmn_id": {"mcc": mcc, "mnc": mnc}, "tac": inputs["tacs"]}]
    if nf == "smf":
        section.pop("freeDiameter", None)
        section["session"] = inputs["session"]
        section["pfcp"]["client"]["upf"] = inputs["upfs"]
    if nf == "upf":
        section.update(pfcp={"server": [{"address": inputs["pfcp"]}]},
                       gtpu={"server": [{"address": inputs["gtpu"]}]}, session=inputs["session"],
                       metrics={"server": [{"address": inputs["pfcp"], "port": 9090}]})
    return config


def plan(nets: list[NetSpec], specs: list[ContainerSpec], running: dict[str, str],
         running_nets: dict[str, str]) -> dict:
    """Pure diff. `running` maps container key -> fingerprint; `running_nets` key -> cidr."""
    wanted = {spec.key: spec.fingerprint for spec in specs}
    wanted_nets = {net.key: net.cidr for net in nets}
    return {
        "create": sorted(key for key in wanted if key not in running),
        "recreate": sorted(key for key in wanted if key in running and running[key] != wanted[key]),
        "remove": sorted(key for key in running if key not in wanted),
        "keep": sorted(key for key in wanted if running.get(key) == wanted[key]),
        "networks_create": sorted(key for key in wanted_nets if key not in running_nets),
        "networks_remove": sorted(key for key in running_nets
                                  if key not in wanted_nets or running_nets[key] != wanted_nets[key]),
    }


class Lab:
    """A handle on the running lab. All Docker access for the lab goes through here."""

    def __init__(self, stack: str | None = None):
        self.stack = stack or CONFIG.stack
        self.client = docker.from_env(timeout=20)

    def close(self):
        self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    # ---- naming and lookup -------------------------------------------------------------
    def name(self, key: str) -> str:
        return f"{self.stack}-{key}"

    def get(self, key: str):
        container = self.client.containers.get(self.name(key))
        if container.labels.get(LABEL) != self.stack:
            raise ValueError(f"{container.name} is not part of {self.stack}")
        return container

    def net(self, key: str):
        return self.client.networks.get(self.name(key))

    def containers(self) -> dict:
        found = self.client.containers.list(all=True, filters={"label": f"{LABEL}={self.stack}"})
        return {container.labels.get("anl4.key"): container for container in found}

    def networks(self) -> dict:
        found = self.client.networks.list(filters={"label": f"{LABEL}={self.stack}"})
        return {network.attrs["Labels"].get("anl4.key"): network for network in found}

    @staticmethod
    def execute(container, argv, check=True) -> str:
        code, out = container.exec_run(argv)
        text = out.decode(errors="replace")
        if check and code:
            raise RuntimeError(f"{container.name}: {text[-400:]}")
        return text

    def mongosh(self, script: str) -> str:
        return self.execute(self.get("db"), ["mongosh", "mongodb://localhost/open5gs", "--quiet",
                                             "--eval", script])

    # ---- planning ----------------------------------------------------------------------
    def plan(self, topology: Topology | None) -> dict:
        nets, specs = desired(topology) if topology else ([], [])
        running = {key: container.labels.get("anl4.fingerprint", "")
                   for key, container in self.containers().items()}
        running_nets = {key: network.attrs["IPAM"]["Config"][0]["Subnet"]
                        for key, network in self.networks().items()}
        return plan(nets, specs, running, running_nets)

    # ---- reconcile ---------------------------------------------------------------------
    def apply(self, topology: Topology, on_event=lambda message: None) -> dict:
        nets, specs = desired(topology)
        steps = self.plan(topology)
        on_event(f"Plan: {len(steps['create'])} create, {len(steps['recreate'])} recreate, "
                 f"{len(steps['remove'])} remove, {len(steps['keep'])} unchanged")
        existing = self.containers()
        for key in steps["remove"]:
            on_event(f"Removing {key}")
            existing[key].remove(force=True)
        for key in steps["networks_remove"]:
            self._remove_network(key)
        networks = {net.key: self._network(net) for net in nets}
        by_key = {spec.key: spec for spec in specs}
        changed = set(steps["create"]) | set(steps["recreate"])

        self._ensure(by_key["db"], networks, changed, on_event)
        wait_until(lambda: "1" in self.mongosh("print(db.runCommand({ping:1}).ok)"), "MongoDB", 60)
        for nf in CORE_NFS:
            self._ensure(by_key[nf], networks, changed, on_event)
        amf = self.get("amf")
        amf.put_archive("/", archive({"/tmp/arena-core-ready.sh": asset("core-ready.sh")}))
        wait_until(lambda: self.execute(amf, ["/bin/sh", "/tmp/arena-core-ready.sh"]) is not None,
                   "NRF registrations", 90)
        core_changed = bool({"amf", "smf"} & changed)

        for cran in topology.of_kind("cran"):
            upf = topology.get(f"{cran.id}-upf")
            for key in (f"{cran.id}-router", f"{cran.id}-edge", upf.attrs["container"]):
                self._ensure(by_key[key], networks, changed, on_event)
            if core_changed and upf.attrs["container"] not in changed:
                on_event(f"Restarting {upf.id} for the new SMF")
                self.get(upf.attrs["container"]).restart(timeout=3)
            wait_until(lambda: self.pfcp_ready(upf.attrs["container"]), f"PFCP association for {cran.id}", 60)

        def bring_up(gnb):
            block = topology.children(gnb.id, "ue_block")[0]
            gnb_key = gnb.attrs["container"]
            self._ensure(by_key[gnb_key], networks, changed, on_event)
            if core_changed and gnb_key not in changed:
                self.get(gnb_key).restart(timeout=2)
            wait_until(lambda: self.ng_up(gnb_key), f"NG Setup for {gnb.id}", 60)
            self.mongosh(provision_js(block.attrs["imsis"]))
            ue_key, probe_key = block.attrs["container"], block.attrs["probe_container"]
            restart_ues = gnb_key in changed or core_changed
            if ue_key in changed:
                changed.add(probe_key)  # the probe joins the UE container's network namespace
            self._ensure(by_key[ue_key], networks, changed, on_event)
            self._ensure(by_key[probe_key], networks, changed, on_event)
            if restart_ues and ue_key not in changed:
                self.restart_ue(ue_key, probe_key)
            on_event(f"{gnb.id} is up with {block.attrs['count']} UEs")

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(bring_up, topology.of_kind("gnb")))
        self.wait_probes(topology, on_event)
        return self.plan(topology)

    def wait_probes(self, topology: Topology, on_event=lambda message: None, timeout: float = 60):
        blocks = topology.of_kind("ue_block")

        def unhealthy():
            return [block for block in blocks
                    if self.probe_healthy(block.attrs["probe_container"]) < block.attrs["count"]]

        try:
            wait_until(lambda: not unhealthy(), "UE probes", 20)
        except RuntimeError:
            for block in unhealthy():
                on_event(f"Restarting {block.id}: probes not yet healthy")
                self.restart_ue(block.attrs["container"], block.attrs["probe_container"])
            wait_until(lambda: not unhealthy(), "UE probes after restart", timeout)
        on_event("All UE probes are healthy")

    def down(self, on_event=lambda message: None):
        for key, container in self.containers().items():
            on_event(f"Removing {key}")
            container.remove(force=True)
        for key in list(self.networks()):
            self._remove_network(key)

    # ---- container helpers -------------------------------------------------------------
    def _network(self, net: NetSpec):
        try:
            network = self.net(net.key)
        except NotFound:
            return self.client.networks.create(
                self.name(net.key), driver="bridge", internal=net.internal, check_duplicate=True,
                options={"com.docker.network.bridge.enable_ip_masquerade": "false"},
                labels={LABEL: self.stack, "anl4.key": net.key},
                ipam=IPAMConfig(pool_configs=[IPAMPool(subnet=net.cidr)]))
        if network.attrs["IPAM"]["Config"][0]["Subnet"] != net.cidr:
            raise RuntimeError(f"Network {network.name} exists with another subnet")
        return network

    def _remove_network(self, key):
        try:
            network = self.net(key)
            network.reload()
            for container in network.containers:
                network.disconnect(container, force=True)
            network.remove()
        except NotFound:
            pass

    def _ensure(self, spec: ContainerSpec, networks: dict, changed: set, on_event):
        if spec.key not in changed:
            container = self.get(spec.key)
            if container.status != "running":
                container.start()
            return container
        on_event(f"Starting {spec.key}")
        try:
            self.get(spec.key).remove(force=True)
        except NotFound:
            pass
        options = dict(spec.options)
        if str(options.get("network_mode", "")).startswith("container:"):
            options["network_mode"] = f"container:{self.name(options['network_mode'].split(':', 1)[1])}"
        if spec.attachments:
            options["network"] = networks[spec.attachments[0][0]].name
        container = self.client.containers.create(
            spec.image, spec.command, name=self.name(spec.key), detach=True,
            labels={LABEL: self.stack, "anl4.key": spec.key, "anl4.entity": spec.entity,
                    "anl4.role": spec.role, "anl4.fingerprint": spec.fingerprint,
                    # Compose ignores a container that has no config-hash.
                    "com.docker.compose.config-hash": spec.fingerprint,
                    **spec.compose_labels(self.stack), **spec.labels},
            restart_policy={"Name": "unless-stopped"}, **options)
        try:
            if spec.attachments:
                networks[spec.attachments[0][0]].disconnect(container)
            for net_key, ip, alias in spec.attachments:
                networks[net_key].connect(container, ipv4_address=ip, aliases=[alias])
            files = dict(spec.files)
            if spec.stock:
                nf, inputs = spec.stock
                data, _ = container.get_archive(f"/opt/open5gs/etc/open5gs/{nf}.yaml")
                with tarfile.open(fileobj=io.BytesIO(b"".join(data))) as bundle:
                    config = yaml.safe_load(bundle.extractfile(f"{nf}.yaml"))
                files["/tmp/arena-nf.yaml"] = yaml.safe_dump(render_nf(nf, config, inputs)).encode()
            if files and not container.put_archive("/", archive(files)):
                raise RuntimeError(f"Could not copy configuration for {spec.key}")
            container.start()
        except Exception:
            container.remove(force=True)
            raise
        return container

    # ---- readiness and small operations used by faults, actions and telemetry -----------
    def cli_status(self, key: str) -> dict | None:
        """`nr-cli <node> -e status` for the first UERANSIM node in a container, as a dict."""
        container = self.get(key)
        if container.status != "running":
            return None
        command = ["timeout", "3", "sh", "-c", "N=$(/UERANSIM/build/nr-cli --dump | head -1); "
                                               "[ -n \"$N\" ] && /UERANSIM/build/nr-cli \"$N\" -e status"]
        code, out = container.exec_run(command)
        if code == 124:  # nr-cli occasionally stalls under load; one retry, then "unknown"
            code, out = container.exec_run(command)
        if code:
            return None
        status = {}
        for line in out.decode(errors="replace").splitlines():
            if ":" in line and not line.startswith(" "):
                name, value = line.split(":", 1)
                status[name.strip()] = value.strip()
        return status

    def idle_ues(self, ue_key: str) -> int:
        """UEs in CM-IDLE. Every UE is probed all the time, so an idle one has data it cannot send."""
        out = self.execute(self.get(ue_key), ["timeout", "8", "sh", "-c",
                           "for n in $(/UERANSIM/build/nr-cli --dump); do /UERANSIM/build/nr-cli $n -e status; done"],
                           check=False)
        return out.count("CM-IDLE")

    def lost_session_errors(self, gnb_key: str, seconds: int = 15) -> int:
        """Uplink packets the gNodeB recently dropped because it holds no PDU session for the UE."""
        text = self.get(gnb_key).logs(since=int(time.time()) - seconds).decode(errors="replace")
        return text.count("PDU session not found")

    def ng_up(self, gnb_key: str) -> bool:
        status = self.cli_status(gnb_key)
        return bool(status) and status.get("is-ngap-up") == "true"

    def restart_gnb(self, gnb_key: str):
        """Restart the gNodeB software. A stopped container is started instead."""
        container = self.get(gnb_key)
        container.reload()
        if container.status != "running":
            container.start()
        else:
            self.execute(container, ["pkill", "-x", "nr-gnb"], check=False)

    def pfcp_ready(self, upf_key: str) -> bool:
        upf = self.get(upf_key)
        ip = upf.labels.get("anl4.pfcp") or self._pfcp_ip(upf)
        metrics = self.execute(upf, ["curl", "-fsS", "--max-time", "2", f"http://{ip}:9090/metrics"])
        return any(line.startswith("pfcp_peers_active ") and float(line.split()[-1]) > 0
                   for line in metrics.splitlines())

    def _pfcp_ip(self, container) -> str:
        return container.attrs["NetworkSettings"]["Networks"][self.name("core")]["IPAddress"]

    def restart_ue(self, ue_key: str, probe_key: str):
        probe = self.get(probe_key)
        probe.stop(timeout=1)
        self.get(ue_key).restart(timeout=3)
        probe.start()

    def probe_sample(self, probe_key: str) -> dict | None:
        """The probe's latest JSON line, or None if stale or missing."""
        container = self.get(probe_key)
        if container.status != "running":
            return None
        lines = container.logs(tail=1).decode(errors="replace").strip().splitlines()
        if not lines:
            return None
        try:
            sample = json.loads(lines[-1])
        except ValueError:
            return None
        sampled = datetime.fromisoformat(sample["at"])
        started = datetime.fromisoformat(container.attrs["State"]["StartedAt"])
        age = (datetime.now(timezone.utc) - sampled).total_seconds()
        return sample if sampled >= started and 0 <= age <= 12 else None

    def probe_healthy(self, probe_key: str) -> int:
        sample = self.probe_sample(probe_key)
        return sum(probe["status"] == "healthy" for probe in sample["probes"]) if sample else 0
