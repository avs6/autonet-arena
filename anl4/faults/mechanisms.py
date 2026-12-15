"""How each catalog fault is applied to and cleared from the running lab.

Every mechanism has three functions: apply, clear and present. `clear` is idempotent and
does nothing when the fault is no longer present (for example after an operator action
already fixed it), so a TTL expiry never disturbs a recovered network.
"""

from __future__ import annotations

import json
import time

from anl4.lab.deployer import Lab, archive, asset, provision_js, wait_until
from anl4.topology.models import Topology

TAG = "anl4-impairment"


# ---- shared helpers ---------------------------------------------------------------------
def add_rule(lab: Lab, key: str, chain: str, spec: list[str]):
    lab.execute(lab.get(key), ["iptables", "-w", "2", "-I", chain, "1", *spec,
                               "-m", "comment", "--comment", TAG])


def tagged_rules(lab: Lab, key: str) -> list[list[str]]:
    container = lab.get(key)
    if container.status != "running":
        return []
    text = lab.execute(container, ["iptables-save"], check=False)
    return [line.split()[1:] for line in text.splitlines() if line.startswith("-A ") and TAG in line]


def remove_tagged_rules(lab: Lab, key: str) -> int:
    rules = tagged_rules(lab, key)
    for rule in rules:
        chain, spec = rule[0], rule[1:]
        lab.execute(lab.get(key), ["iptables", "-w", "2", "-D", chain, *spec], check=False)
    return len(rules)


def interface_for(lab: Lab, key: str, ip: str) -> str:
    text = lab.execute(lab.get(key), ["ip", "-o", "-4", "addr"])
    for line in text.splitlines():
        parts = line.split()
        if f"{ip}/" in line:
            return parts[1]
    raise RuntimeError(f"No interface in {key} owns {ip}")


def netem_present(lab: Lab, key: str, dev: str) -> bool:
    return "netem" in lab.execute(lab.get(key), ["tc", "qdisc", "show", "dev", dev], check=False)


def restart_block(lab: Lab, block) -> None:
    lab.restart_ue(block.attrs["container"], block.attrs["probe_container"])


def reattach_stragglers(lab: Lab, topology: Topology) -> None:
    """When every UE re-attaches at once, one can end up with a session the UPF never learned the gNodeB's
    tunnel for: attached, but no traffic. Re-attach blocks where only some UEs work. A block where none
    work has another cause, which is not this function's to hide."""
    def healthy(block):
        return lab.probe_healthy(block.attrs["probe_container"])

    blocks = topology.of_kind("ue_block")
    try:
        wait_until(lambda: all(healthy(block) == block.attrs["count"] for block in blocks), "UE traffic", 15)
    except RuntimeError:
        for block in blocks:
            if 0 < healthy(block) < block.attrs["count"]:
                restart_block(lab, block)


def recover_gnb(lab: Lab, topology: Topology, gnb_id: str) -> None:
    """Bring a gNodeB back to NG up and re-attach its UEs."""
    gnb = topology.get(gnb_id)
    if not lab.ng_up(gnb.attrs["container"]):
        lab.restart_gnb(gnb.attrs["container"])
        wait_until(lambda: lab.ng_up(gnb.attrs["container"]), f"NG Setup for {gnb_id}", 45)
    for block in topology.children(gnb_id, "ue_block"):
        restart_block(lab, block)


def running(lab: Lab, key: str) -> bool:
    container = lab.get(key)
    container.reload()
    return container.status == "running"


def fronthaul_attached(lab: Lab, topology: Topology, gnb) -> bool:
    cran = topology.get(gnb.parent)
    container = lab.get(gnb.attrs["container"])
    container.reload()
    return lab.name(f"{cran.id}-fronthaul") in container.attrs["NetworkSettings"]["Networks"]


def upf_ues(topology: Topology, upf_id: str):
    cran = topology.get(upf_id).parent
    return [block for gnb in topology.children(cran, "gnb") for block in topology.children(gnb.id, "ue_block")]


# ---- mechanisms -------------------------------------------------------------------------
class Mechanism:
    def apply(self, lab: Lab, topology: Topology, target: str) -> None: ...
    def clear(self, lab: Lab, topology: Topology, target: str) -> None: ...
    def present(self, lab: Lab, topology: Topology, target: str) -> bool: ...


class GnbDown(Mechanism):
    def apply(self, lab, topology, target):
        lab.get(topology.get(target).attrs["container"]).stop(timeout=2)

    def present(self, lab, topology, target):
        return not running(lab, topology.get(target).attrs["container"])

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            lab.get(topology.get(target).attrs["container"]).start()
            recover_gnb(lab, topology, target)


class N2SctpLoss(Mechanism):
    def apply(self, lab, topology, target):
        gnb = topology.get(target)
        key = gnb.attrs["container"]
        add_rule(lab, key, "OUTPUT", ["-p", "sctp", "-d", gnb.attrs["amf_ip"], "-j", "DROP"])
        add_rule(lab, key, "INPUT", ["-p", "sctp", "-s", gnb.attrs["amf_ip"], "-j", "DROP"])
        lab.restart_gnb(key)  # the restarted gNodeB cannot set NG up through the blocked path

    def present(self, lab, topology, target):
        return any("sctp" in rule for rule in tagged_rules(lab, topology.get(target).attrs["container"]))

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            remove_tagged_rules(lab, topology.get(target).attrs["container"])
            recover_gnb(lab, topology, target)


class N3Blackhole(Mechanism):
    def apply(self, lab, topology, target):
        # Drop what arrives, not what is sent: a dropped send fails with EPERM, which crashes nr-gnb.
        add_rule(lab, topology.get(target).attrs["container"], "INPUT",
                 ["-p", "udp", "--dport", "2152", "-j", "DROP"])

    def present(self, lab, topology, target):
        return any("2152" in rule for rule in tagged_rules(lab, topology.get(target).attrs["container"]))

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            remove_tagged_rules(lab, topology.get(target).attrs["container"])


class SessionLoss(Mechanism):
    """Freeze the gNodeB and its UEs, as a sleeping host does. On waking, the gNodeB ignores the UEs'
    reconnects, so they stay registered with no path for their data until they attach again."""
    FREEZE_S = 8

    def apply(self, lab, topology, target):
        gnb = lab.get(topology.get(target).attrs["container"])
        # nr-ue is its container's PID 1, which ignores stop signals from inside: pause the container.
        ues = [lab.get(block.attrs["container"]) for block in topology.children(target, "ue_block")]
        lab.execute(gnb, ["pkill", "-STOP", "-x", "nr-gnb"])
        paused = []
        try:
            for ue in ues:
                ue.pause()
                paused.append(ue)
            time.sleep(self.FREEZE_S)
        finally:
            lab.execute(gnb, ["pkill", "-CONT", "-x", "nr-gnb"], check=False)
            for ue in paused:
                ue.unpause()
        wait_until(lambda: self.present(lab, topology, target), f"lost sessions on {target}", 20)

    def present(self, lab, topology, target):
        key = topology.get(target).attrs["container"]
        return running(lab, key) and (lab.lost_session_errors(key) > 0 or any(
            lab.idle_ues(block.attrs["container"]) for block in topology.children(target, "ue_block")))

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            # The gNodeB still holds the old UE entries, so re-attaching the UEs alone is not enough.
            key = topology.get(target).attrs["container"]
            lab.restart_gnb(key)
            wait_until(lambda: lab.ng_up(key), f"NG Setup for {target}", 45)
            recover_gnb(lab, topology, target)


class FiberCut(Mechanism):
    def apply(self, lab, topology, target):
        network = lab.net(f"{target}-fronthaul")
        for gnb in topology.children(target, "gnb"):
            network.disconnect(lab.get(gnb.attrs["container"]), force=True)

    def present(self, lab, topology, target):
        return any(not fronthaul_attached(lab, topology, gnb) for gnb in topology.children(target, "gnb"))

    def clear(self, lab, topology, target):
        if not self.present(lab, topology, target):
            return
        reconnect_fronthaul(lab, topology, target)


def reconnect_fronthaul(lab: Lab, topology: Topology, cran_id: str) -> None:
    network = lab.net(f"{cran_id}-fronthaul")
    for gnb in topology.children(cran_id, "gnb"):
        if not fronthaul_attached(lab, topology, gnb):
            network.connect(lab.get(gnb.attrs["container"]), ipv4_address=gnb.attrs["fh_ip"],
                            aliases=[gnb.id])
            lab.restart_gnb(gnb.attrs["container"])
            wait_until(lambda: lab.ng_up(gnb.attrs["container"]), f"NG Setup for {gnb.id}", 45)
            for block in topology.children(gnb.id, "ue_block"):
                restart_block(lab, block)


class UpfDown(Mechanism):
    def apply(self, lab, topology, target):
        lab.get(topology.get(target).attrs["container"]).stop(timeout=2)

    def present(self, lab, topology, target):
        return not running(lab, topology.get(target).attrs["container"])

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            restart_upf(lab, topology, target)


def restart_upf(lab: Lab, topology: Topology, upf_id: str) -> None:
    key = topology.get(upf_id).attrs["container"]
    container = lab.get(key)
    container.reload()
    container.restart(timeout=3) if container.status == "running" else container.start()
    wait_until(lambda: lab.pfcp_ready(key), f"PFCP association for {upf_id}", 60)
    for block in upf_ues(topology, upf_id):
        restart_block(lab, block)


class N4PfcpLoss(Mechanism):
    def apply(self, lab, topology, target):
        upf = topology.get(target)
        smf_ip = topology.core_nf("smf").attrs["ip"]
        key = upf.attrs["container"]
        add_rule(lab, key, "INPUT", ["-p", "udp", "-s", smf_ip, "--dport", "8805", "-j", "DROP"])
        add_rule(lab, key, "OUTPUT", ["-p", "udp", "-d", smf_ip, "--dport", "8805", "-j", "DROP"])
        # New sessions are what fail first: re-attach one block so the loss is visible.
        restart_block(lab, upf_ues(topology, target)[0])

    def present(self, lab, topology, target):
        return any("8805" in rule for rule in tagged_rules(lab, topology.get(target).attrs["container"]))

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            remove_tagged_rules(lab, topology.get(target).attrs["container"])
            restart_upf(lab, topology, target)


class N6RouteLost(Mechanism):
    def _route(self, topology, target):
        cran = topology.get(topology.get(target).parent)
        return cran.attrs["edge"], topology.get(f"{cran.id}-router").attrs["n6_ip"]

    def apply(self, lab, topology, target):
        subnet, via = self._route(topology, target)
        lab.execute(lab.get(topology.get(target).attrs["container"]), ["ip", "route", "del", subnet, "via", via])

    def present(self, lab, topology, target):
        subnet, _ = self._route(topology, target)
        upf = lab.get(topology.get(target).attrs["container"])
        return running(lab, upf.labels["anl4.key"]) and subnet not in lab.execute(upf, ["ip", "route"], check=False)

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            restore_route(lab, topology, target)


def restore_route(lab: Lab, topology: Topology, upf_id: str) -> None:
    cran = topology.get(topology.get(upf_id).parent)
    via = topology.get(f"{cran.id}-router").attrs["n6_ip"]
    lab.execute(lab.get(topology.get(upf_id).attrs["container"]),
                ["ip", "route", "replace", cran.attrs["edge"], "via", via])


class EdgeDown(Mechanism):
    def apply(self, lab, topology, target):
        lab.get(topology.get(target).attrs["container"]).stop(timeout=2)

    def present(self, lab, topology, target):
        return not running(lab, topology.get(target).attrs["container"])

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            lab.get(topology.get(target).attrs["container"]).start()


class N3Latency(Mechanism):
    def _dev(self, lab, topology, target):
        gnb = topology.get(target)
        return gnb.attrs["container"], interface_for(lab, gnb.attrs["container"], gnb.attrs["n3_ip"])

    def apply(self, lab, topology, target):
        key, dev = self._dev(lab, topology, target)
        lab.execute(lab.get(key), ["tc", "qdisc", "replace", "dev", dev, "root", "netem", "delay", "250ms"])

    def present(self, lab, topology, target):
        key, dev = self._dev(lab, topology, target)
        return netem_present(lab, key, dev)

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            key, dev = self._dev(lab, topology, target)
            lab.execute(lab.get(key), ["tc", "qdisc", "del", "dev", dev, "root"], check=False)


class AmfDown(Mechanism):
    def apply(self, lab, topology, target):
        lab.get("amf").stop(timeout=2)

    def present(self, lab, topology, target):
        return not running(lab, "amf")

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            restart_amf(lab, topology)


def restart_amf(lab: Lab, topology: Topology) -> None:
    """Restart the AMF, wait until it is registered with the NRF, then re-attach the RAN."""
    amf = lab.get("amf")
    amf.reload()
    amf.restart(timeout=3) if amf.status == "running" else amf.start()
    amf.put_archive("/", archive({"/tmp/arena-core-ready.sh": asset("core-ready.sh")}))
    wait_until(lambda: lab.execute(lab.get("amf"), ["/bin/sh", "/tmp/arena-core-ready.sh"]) is not None,
               "AMF registration with the NRF", 60)
    for gnb in topology.of_kind("gnb"):
        # The old NG association is dead even if the gNodeB has not noticed yet.
        lab.restart_gnb(gnb.attrs["container"])
    for gnb in topology.of_kind("gnb"):
        wait_until(lambda: lab.ng_up(gnb.attrs["container"]), f"NG Setup for {gnb.id}", 60)
        for block in topology.children(gnb.id, "ue_block"):
            restart_block(lab, block)
    reattach_stragglers(lab, topology)


class SubscriberFault(Mechanism):
    def __init__(self, mode: str):
        self.mode = mode

    def _imsis(self, topology, target):
        return topology.get(target).attrs["imsis"]

    def apply(self, lab, topology, target):
        query = json.dumps({"imsi": {"$in": self._imsis(topology, target)}})
        if self.mode == "delete":
            lab.mongosh(f"db.subscribers.deleteMany({query})")
        else:
            lab.mongosh(f'db.subscribers.updateMany({query}, {{$set: {{"security.k": "{"0" * 32}"}}}})')
        restart_block(lab, topology.get(target))

    def present(self, lab, topology, target):
        imsis = self._imsis(topology, target)
        query = json.dumps({"imsi": {"$in": imsis}})
        if self.mode == "delete":
            count = lab.mongosh(f"print(db.subscribers.countDocuments({query}))").strip()
            return count != str(len(imsis))
        zeros = json.dumps({"imsi": {"$in": imsis}, "security.k": "0" * 32})
        return lab.mongosh(f"print(db.subscribers.countDocuments({zeros}))").strip() != "0"

    def clear(self, lab, topology, target):
        if self.present(lab, topology, target):
            reprovision(lab, topology, target)


def reprovision(lab: Lab, topology: Topology, block_id: str) -> None:
    block = topology.get(block_id)
    lab.mongosh(provision_js(block.attrs["imsis"]))
    restart_block(lab, block)


MECHANISMS: dict[str, Mechanism] = {
    "gnb-down": GnbDown(),
    "n2-sctp-loss": N2SctpLoss(),
    "n3-blackhole": N3Blackhole(),
    "session-loss": SessionLoss(),
    "fiber-cut": FiberCut(),
    "upf-down": UpfDown(),
    "n4-pfcp-loss": N4PfcpLoss(),
    "n6-route-lost": N6RouteLost(),
    "edge-down": EdgeDown(),
    "n3-latency": N3Latency(),
    "amf-down": AmfDown(),
    "subscriber-deprovisioned": SubscriberFault("delete"),
    "wrong-subscriber-key": SubscriberFault("key"),
}

TARGET_KINDS = {"gnb": ("gnb",), "cran": ("cran",), "upf": ("upf",), "edge": ("edge",),
                "amf": ("nf",), "ue_block": ("ue_block",)}


def valid_targets(topology: Topology, fault: str) -> list[str]:
    from anl4.faults.catalog import CATALOG
    kind = CATALOG[fault].target_kind
    if kind == "amf":
        return [topology.core_nf("amf").id]
    return [entity.id for entity in topology.of_kind(*TARGET_KINDS[kind])]


def clear_impairments(lab: Lab, topology: Topology, entity_id: str) -> list[str]:
    """Remove transport impairments on an entity's paths: the lab's protection switch.

    This is what the `clear_link_impairment` action does. It acts on every gNodeB and UPF
    under the entity, without knowing which fault (if any) was applied.
    """
    done = []
    entity = topology.get(entity_id)
    cran = topology.cran_of(entity_id)
    gnbs = ([entity] if entity.kind == "gnb" else topology.children(cran.id, "gnb") if cran else [])
    upfs = [topology.get(f"{cran.id}-upf")] if cran and entity.kind in {"cran", "upf"} else []
    if cran and entity.kind == "cran" and FiberCut().present(lab, topology, cran.id):
        reconnect_fronthaul(lab, topology, cran.id)
        done.append(f"reconnected fronthaul in {cran.id}")
    for gnb in gnbs:
        key = gnb.attrs["container"]
        if not running(lab, key):
            continue
        removed = remove_tagged_rules(lab, key)
        dev = interface_for(lab, key, gnb.attrs["n3_ip"])
        if netem_present(lab, key, dev):
            lab.execute(lab.get(key), ["tc", "qdisc", "del", "dev", dev, "root"], check=False)
            done.append(f"removed delay on {gnb.id}")
        if removed:
            done.append(f"removed {removed} filter(s) on {gnb.id}")
            recover_gnb(lab, topology, gnb.id)
    for upf in upfs:
        key = upf.attrs["container"]
        if running(lab, key) and remove_tagged_rules(lab, key):
            done.append(f"removed filters on {upf.id}")
            restart_upf(lab, topology, upf.id)
    return done
