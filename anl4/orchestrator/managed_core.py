"""Deploy a separate Open5GS core and RAN on one Docker Engine."""

import hashlib
import io
import json
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from ipaddress import IPv4Network

import docker
import yaml
from docker.errors import NotFound
from docker.types import IPAMConfig, IPAMPool
from pydantic import BaseModel, ConfigDict, Field, model_validator

from anl4.domain.models import Slug

from anl4.orchestrator.docker_driver import COMPOSE, PROBE_IMAGE, RAN_IMAGE, ROOT
from anl4.orchestrator.render import provision_js


STACK = "anl4-managed-core"
LABEL = "anl4.stack"
SERVICES = COMPOSE["services"]
CORE_IMAGE = SERVICES["amf"]["image"]
DB_IMAGE = SERVICES["db"]["image"]
EDGE_IMAGE = SERVICES["edge"]["image"]
CORE_NFS = ("nrf", "scp", "ausf", "udm", "udr", "nssf", "bsf", "pcf", "amf", "smf")
CONFIG = ROOT / "scenarios" / "deployments" / "managed-laptop.yaml"


class ManagedCell(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Slug
    ues: int = Field(ge=1, le=100)
    imsis: list[str] = Field(default_factory=list)
    nci: int | None = Field(default=None, ge=1, lt=1 << 36)

    @model_validator(mode="after")
    def valid_imsis(self):
        if self.imsis and len(self.imsis) != self.ues:
            raise ValueError(f"{self.id} needs exactly {self.ues} IMSIs")
        if any(len(imsi) != 15 or not imsi.isdigit() for imsi in self.imsis):
            raise ValueError(f"{self.id} IMSIs must be 15 digits")
        return self


class ManagedSite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Slug
    tac: int = Field(ge=1, le=16_777_215)
    fronthaul: IPv4Network
    n3: IPv4Network
    n6: IPv4Network
    edge: IPv4Network
    cells: list[ManagedCell] = Field(min_length=1, max_length=20)


class ManagedDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    core: IPv4Network
    pool: IPv4Network
    sites: list[ManagedSite] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_layout(self):
        addresses = [self.core, self.pool]
        site_ids = {site.id for site in self.sites}
        cell_ids = [cell.id for site in self.sites for cell in site.cells]
        if len(site_ids) != len(self.sites) or len(set(cell_ids)) != len(cell_ids):
            raise ValueError("Managed site and cell IDs must be unique")
        if len({site.tac for site in self.sites}) != len(self.sites):
            raise ValueError("Each managed site needs its own TAC")
        if self.core.num_addresses <= 102 + len(cell_ids):
            raise ValueError("Managed core subnet is too small for its static assignments")
        if self.pool.num_addresses - 3 < sum(cell.ues for site in self.sites for cell in site.cells):
            raise ValueError("Managed UE pool is too small")
        for site in self.sites:
            if site.fronthaul.num_addresses <= 101 + len(site.cells) or site.n3.num_addresses <= 21 + len(site.cells):
                raise ValueError(f"Fronthaul or N3 subnet is too small for {site.id}")
            if min(site.n6.num_addresses, site.edge.num_addresses) <= 11:
                raise ValueError(f"N6 or edge subnet is too small for {site.id}")
            addresses.extend((site.fronthaul, site.n3, site.n6, site.edge))
        if any(left.overlaps(right) for index, left in enumerate(addresses) for right in addresses[index + 1:]):
            raise ValueError("Managed core networks overlap")
        return self


def address(cidr, offset):
    return str(IPv4Network(cidr).network_address + offset)


def load_design():
    data = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    return ManagedDesign.model_validate(data).model_dump(mode="json")


def archive(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as bundle:
        for path, data in files.items():
            item = tarfile.TarInfo(path.lstrip("/"))
            item.size = len(data)
            item.mode = 0o644
            bundle.addfile(item, io.BytesIO(data))
    return buffer.getvalue()


def wait_until(check, description, timeout=90):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {description}")


def ng_setup_ready(container):
    container.reload()
    if container.status != "running":
        return False
    started = datetime.fromisoformat(container.attrs["State"]["StartedAt"])
    return b"NG Setup procedure is successful" in container.logs(since=started)


class ManagedCore:
    def __init__(self, design=None, stack: str = STACK):
        self.client = docker.from_env(timeout=15)
        self.stack = stack
        self.design = (ManagedDesign.model_validate(design).model_dump(mode="json")
                       if design is not None else load_design())

    def close(self):
        self.client.close()

    def name(self, key):
        return f"{self.stack}-{key}"

    def get(self, key):
        container = self.client.containers.get(self.name(key))
        if container.labels.get(LABEL) != self.stack:
            raise ValueError(f"{container.name} is outside the managed core stack")
        return container

    def network(self, key, cidr, internal=True):
        name = self.name(key)
        try:
            network = self.client.networks.get(name)
        except NotFound:
            return self.client.networks.create(name, driver="bridge", internal=internal, check_duplicate=True,
                options={"com.docker.network.bridge.enable_ip_masquerade": "false"},
                labels={LABEL: self.stack}, ipam=IPAMConfig(pool_configs=[IPAMPool(subnet=cidr)]))
        if (network.attrs.get("Labels", {}).get(LABEL) != self.stack
                or network.attrs["IPAM"]["Config"][0]["Subnet"] != cidr
                or network.attrs.get("Internal") != internal):
            raise RuntimeError(f"Network name or subnet conflict for {name}")
        return network

    def start(self, key, image, command, attachments=(), files=None, options=None, stock=None,
              labels=None):
        options = options or {}
        files = files or {}
        spec = json.dumps([image, command, [(net.name, ip, alias) for net, ip, alias in attachments],
                           options, self.design], sort_keys=True).encode()
        fingerprint = hashlib.sha256(spec + archive(files)).hexdigest()
        try:
            container = self.get(key)
        except NotFound:
            container = None
        if container and container.labels.get("anl4.config_hash") == fingerprint:
            attached = container.attrs["NetworkSettings"]["Networks"]
            restored_link = False
            for network, ip, alias in attachments:
                if network.name not in attached:
                    network.connect(container, ipv4_address=ip, aliases=[alias])
                    restored_link = True
            if container.status != "running":
                container.start()
            elif restored_link:
                container.restart(timeout=3)
            return container
        if container:
            container.remove(force=True)
        create_options = dict(options)
        if attachments:
            create_options["network"] = attachments[0][0].name
        container = self.client.containers.create(image, command, name=self.name(key), detach=True,
            labels={LABEL: self.stack, "anl4.entity": key, "anl4.config_hash": fingerprint,
                    **(labels or {})},
            restart_policy={"Name": "unless-stopped"}, **create_options)
        try:
            if attachments:
                attachments[0][0].disconnect(container)
            for network, ip, alias in attachments:
                network.connect(container, ipv4_address=ip, aliases=[alias])
            if stock:
                nf, render = stock
                data, _ = container.get_archive(f"/opt/open5gs/etc/open5gs/{nf}.yaml")
                with tarfile.open(fileobj=io.BytesIO(b"".join(data))) as bundle:
                    config = yaml.safe_load(bundle.extractfile(f"{nf}.yaml"))
                files = {**files, "/tmp/arena-nf.yaml": yaml.safe_dump(render(config)).encode()}
            if files and not container.put_archive("/", archive(files)):
                raise RuntimeError(f"Could not copy configuration for {key}")
            container.start()
        except Exception:
            container.remove(force=True)
            raise
        return container

    @staticmethod
    def execute(container, command):
        code, out = container.exec_run(command)
        if code:
            raise RuntimeError(f"{container.name}: {out.decode(errors='replace')[-400:]}")
        return out.decode()

    def mongosh(self, script):
        return self.execute(self.get("db"), ["mongosh", "mongodb://db/open5gs", "--quiet", "--eval", script])

    def deploy(self):
        core_cidr = self.design["core"]
        core = self.network("core", core_cidr)
        pool = self.design["pool"]
        gateway = address(pool, 1)
        self.start("db", DB_IMAGE, ["mongod", "--bind_ip_all"], [(core, address(core_cidr, 10), "db")],
                   labels={"anl4.managed": "true", "anl4.role": "db", "anl4.kind": "db"})

        def db_ready():
            try:
                return "1" in self.mongosh("print(db.runCommand({ping:1}).ok)")
            except RuntimeError:
                return False

        wait_until(db_ready, "managed MongoDB")
        stations = []
        for index, site in enumerate(self.design["sites"]):
            # Internal bridges reject traffic routed through a container to an
            # off-subnet destination. N6 bridges have no masquerade or default routes.
            networks = {key: self.network(f"{site['id']}-{key}", site[key], internal=key not in {"n6", "edge"})
                        for key in ("fronthaul", "n3", "n6", "edge")}
            stations.append((site, networks, address(core_cidr, 40 + index)))

        def session():
            return [{"subnet": pool, "gateway": gateway, "dnn": "internet"}]

        def render(nf, ip):
            def transform(config):
                if nf in {"udr", "pcf"} or "db_uri" in config:
                    config["db_uri"] = "mongodb://db/open5gs"
                section = config[nf]
                if nf == "amf":
                    section["ngap"]["server"] = [{"address": ip}]
                    section["tai"][0]["tac"] = [site["tac"] for site, _, _ in stations]
                if nf == "smf":
                    section.pop("freeDiameter", None)
                    section["session"] = session()
                    section["pfcp"]["client"]["upf"] = [{"address": upf, "tac": site["tac"]}
                                                        for site, _, upf in stations]
                return config
            return transform

        def boot_nf(key, nf, interfaces, transform, setup="", options=None):
            start = f"{setup}exec /opt/open5gs/bin/open5gs-{nf}d -c /tmp/arena-nf.yaml # rendered config v2"
            return self.start(key, CORE_IMAGE, [], interfaces, options={
                "entrypoint": ["/bin/sh", "-ec", start],
                "environment": {"DB_URI": "mongodb://db/open5gs"}, **(options or {}),
            }, stock=(nf, transform),
            labels={"anl4.managed": "true", "anl4.role": nf, "anl4.kind": "network_function"})

        for index, nf in enumerate(CORE_NFS):
            ip = address(core_cidr, 20 + index)
            boot_nf(nf, nf, [(core, ip, nf)], render(nf, ip))

        def registered():
            try:
                self.execute(self.get("amf"), ["/bin/sh", "/tmp/arena-core-ready.sh"])
                return True
            except RuntimeError:
                return False

        self.get("amf").put_archive("/", archive({
            "/tmp/arena-core-ready.sh": (ROOT / "lab/core-ready.sh").read_bytes().replace(b"\r\n", b"\n")
        }))
        wait_until(registered, "NRF registrations")
        for site, net, pfcp_ip in stations:
            site_id = site["id"]
            upf_n6 = address(site["n6"], 10)
            router_n6 = address(site["n6"], 2)
            router_edge = address(site["edge"], 2)
            upf_n3 = address(site["n3"], 10)
            edge_ip = address(site["edge"], 10)

            def upf_config(config):
                config["upf"].update(pfcp={"server": [{"address": pfcp_ip}]},
                    gtpu={"server": [{"address": upf_n3}]}, session=session(),
                    metrics={"server": [{"address": pfcp_ip, "port": 9090}]})
                return config

            self.start(f"{site_id}-router", EDGE_IMAGE,
                ["sh", "-ec", f"ip route del default || true; ip route replace {pool} via {upf_n6}; exec sleep infinity"],
                [(net["n6"], router_n6, "router"), (net["edge"], router_edge, "router")],
                options={"cap_add": ["NET_ADMIN"], "sysctls": {"net.ipv4.ip_forward": "1"}},
                labels={"anl4.managed": "true", "anl4.role": "router", "anl4.kind": "router"})
            self.start(f"{site_id}-edge", EDGE_IMAGE,
                ["sh", "-ec", f"ip route del default || true; ip route replace {pool} via {router_edge}; "
                 f"ip route replace {site['n6']} via {router_edge}; exec httpd -f -p 8080 -h /tmp"],
                [(net["edge"], edge_ip, "edge")], {"/tmp/health": b"anl4-edge-ok\n"},
                {"cap_add": ["NET_ADMIN"]},
                labels={"anl4.managed": "true", "anl4.role": "edge", "anl4.kind": "edge"})
            setup = (f"ip route del default || true; ip tuntap add name ogstun mode tun; ip addr add {gateway}/{IPv4Network(pool).prefixlen} "
                     f"dev ogstun; ip link set ogstun up; ip route replace {site['edge']} via {router_n6}; ")
            upf = boot_nf(f"{site_id}-upf", "upf",
                [(core, pfcp_ip, f"{site_id}-upf"), (net["n3"], upf_n3, "upf"), (net["n6"], upf_n6, "upf")],
                upf_config, setup, {"user": "root", "cap_add": ["NET_ADMIN"], "devices": ["/dev/net/tun:/dev/net/tun:rwm"],
                                    "sysctls": {"net.ipv4.ip_forward": "1"}})
            wait_until(lambda: self.pfcp_ready(upf, pfcp_ip), f"PFCP association for {site_id}")

        ordinal = 0
        for site, net, _ in stations:
            for offset, cell in enumerate(site["cells"]):
                ordinal += 1
                self.start_cell(site, net, offset, ordinal, address(core_cidr, 20 + CORE_NFS.index("amf")))
        def probes_ready():
            return self.sample()["healthy"] == self.sample_total()

        try:
            wait_until(probes_ready, "initial managed UE probes", timeout=15)
        except RuntimeError:
            for cell in self.sample()["cells"]:
                if cell["healthy"] < cell["expected"]:
                    self.restart_ue(cell["id"])
            wait_until(probes_ready, "all managed UE probes", timeout=45)
        return self.sample()

    def pfcp_ready(self, upf, ip):
        try:
            metrics = self.execute(upf, ["curl", "-fsS", "--max-time", "2", f"http://{ip}:9090/metrics"])
            return any(line.startswith("pfcp_peers_active ") and float(line.split()[-1]) > 0
                       for line in metrics.splitlines())
        except RuntimeError:
            return False

    def start_cell(self, site, net, offset, ordinal, amf):
        cell = site["cells"][offset]
        key = cell["id"]
        fh = address(site["fronthaul"], 20 + offset)
        n3 = address(site["n3"], 20 + offset)
        core = self.client.networks.get(self.name("core"))
        n2 = address(self.design["core"], 100 + ordinal)
        config = yaml.safe_load((ROOT / "lab/templates/gnb.yaml").read_bytes())
        nci = cell.get("nci") or (ordinal << 4)
        config.update(tac=site["tac"], nci=f"0x{nci:09x}", linkIp=fh, ngapIp=n2,
                      gtpIp=n3, amfConfigs=[{"address": amf, "port": 38412}])
        gnb = self.start(f"{key}-gnb", RAN_IMAGE, ["/UERANSIM/build/nr-gnb", "-c", "/tmp/ran.yaml"],
            [(core, n2, key), (net["fronthaul"], fh, key), (net["n3"], n3, key)],
            {"/tmp/ran.yaml": yaml.safe_dump(config).encode()}, {"cap_add": ["NET_ADMIN"]},
            labels={"anl4.managed": "true", "anl4.role": "gnb", "anl4.gnb": key,
                    "anl4.kind": "gnb"})
        wait_until(lambda: ng_setup_ready(gnb), f"NG Setup for {key}")
        imsis = list(cell.get("imsis") or
                     [str(999700001000000 + ordinal * 100 + i) for i in range(cell["ues"])])
        if len(imsis) != cell["ues"]:
            raise RuntimeError(f"{key} needs {cell['ues']} IMSIs, got {len(imsis)}")
        self.mongosh(provision_js(imsis))
        config = yaml.safe_load((ROOT / "lab/templates/ue.yaml").read_bytes())
        config.update(supi=f"imsi-{imsis[0]}", gnbSearchList=[fh])
        ue = self.start(f"{key}-ue", RAN_IMAGE, ["/UERANSIM/build/nr-ue", "-c", "/tmp/ran.yaml", "-n", str(cell["ues"])],
            [(net["fronthaul"], address(site["fronthaul"], 100 + offset), f"{key}-ue")],
            {"/tmp/ran.yaml": yaml.safe_dump(config).encode()},
            {"cap_add": ["NET_ADMIN"], "devices": ["/dev/net/tun:/dev/net/tun:rwm"]},
            labels={"anl4.managed": "true", "anl4.role": "ue", "anl4.gnb": key,
                    "anl4.imsis": ",".join(imsis), "anl4.kind": "ue_block"})
        self.start(f"{key}-probe", PROBE_IMAGE, ["python", "-u", "/tmp/probe-fleet.py", "--interval", "2"],
            files={f"/tmp/{name}": (ROOT / "lab" / name).read_bytes() for name in ("probe.py", "probe-fleet.py")},
            options={"network_mode": f"container:{ue.id}",
                     "environment": {"ANL4_EDGE_IP": address(site["edge"], 10)}},
            labels={"anl4.managed": "true", "anl4.role": "probe", "anl4.ue_block": f"{key}-ue",
                    "anl4.kind": "probe"})

    def sample_total(self):
        return sum(cell["ues"] for site in self.design["sites"] for cell in site["cells"])

    def restart_ue(self, key):
        probe = self.get(f"{key}-probe")
        probe.stop(timeout=1)
        self.get(f"{key}-ue").restart(timeout=3)
        probe.start()

    def sample(self):
        def read(site, cell):
            probes = []
            try:
                container = self.get(f"{cell['id']}-probe")
                latest = container.logs(tail=1).decode().strip()
                if container.status == "running" and latest:
                    sample = json.loads(latest)
                    sampled = datetime.fromisoformat(sample["at"])
                    started = datetime.fromisoformat(container.attrs["State"]["StartedAt"])
                    age = (datetime.now(timezone.utc) - sampled).total_seconds()
                    if sampled >= started and 0 <= age <= 12:
                        probes = sample["probes"]
            except (NotFound, ValueError):
                pass
            return {"site": site["id"], "id": cell["id"], "expected": cell["ues"],
                    "healthy": sum(p["status"] == "healthy" for p in probes), "probes": probes}

        cells = [(site, cell) for site in self.design["sites"] for cell in site["cells"]]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda pair: read(*pair), cells))
        return {"healthy": sum(cell["healthy"] for cell in results), "total": self.sample_total(), "cells": results}
