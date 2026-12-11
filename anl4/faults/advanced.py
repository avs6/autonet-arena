"""Protocol, subscriber and resource fault checks for the isolated Docker lab."""

import json
import re
import tarfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from io import BytesIO

import yaml

from anl4.orchestrator.managed_core import CORE_NFS, PROBE_IMAGE, RAN_IMAGE, ROOT, address, archive, ng_setup_ready, wait_until
from anl4.orchestrator.render import provision_js, remove_js


ADVANCED = {
    "n2-sctp-loss", "n4-pfcp-loss", "n3-mtu-mismatch", "nrf-down", "udr-down", "ausf-down",
    "pcf-down", "subscriber-deprovisioned", "wrong-subscriber-key", "tac-not-served",
    "upf-cpu-starved", "n3-reorder-duplicate", "n3-reorder", "registration-storm", "ue-pool-exhausted",
}


def cell_path(core, site, target):
    """Return the cell's gNodeB, N3 addresses and UPF."""
    offset = next(index for index, cell in enumerate(site["cells"]) if cell["id"] == target)
    return core.get(f"{target}-gnb"), address(site["n3"], 20 + offset), address(site["n3"], 10), core.get(f"{site['id']}-upf")


def exec_output(container, argv):
    result = container.exec_run(argv)
    return result.exit_code, result.output.decode(errors="replace")


def ping(container, source, dest, size=56, count=1):
    return exec_output(container, ["ping", "-I", source, "-M", "do", "-s", str(size),
                                  "-c", str(count), "-W", "1", dest])


def interface(container, ip):
    for link in json.loads(exec_output(container, ["ip", "-j", "-4", "addr"])[1]):
        for addr in link.get("addr_info", []):
            if addr["local"] == ip:
                return link["ifname"], link["mtu"]
    raise RuntimeError(f"No interface owns {ip}")


def health_probe(core, nf):
    # A completed HTTP exchange shows SBI is reachable even when the root is 404.
    code, _ = exec_output(core.get("smf"), ["curl", "-sS", "--http2-prior-knowledge", "-o", "/dev/null",
                                          "--max-time", "2", f"http://{nf}:7777/"])
    return code == 0


def sctp_connect(core, gnb, ip):
    script = (
        "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_STREAM,132); "
        "s.settimeout(2); s.connect(('%s',38412)); s.close()" % ip
    )
    probe = core.client.containers.create(PROBE_IMAGE, ["python", "-c", script],
                                          network_mode=f"container:{gnb.id}")
    try:
        probe.start()
        return probe.wait(timeout=8)["StatusCode"] == 0
    finally:
        probe.remove(force=True)


def firewall(core, box, chain, spec, rollback):
    argv = ["iptables", "-w", "2"]
    core.execute(box, [*argv, "-I", chain, "1", *spec])
    rollback.callback(core.execute, box, [*argv, "-D", chain, *spec])


def copy_config(container, name):
    data, _ = container.get_archive(f"/tmp/{name}")
    with tarfile.open(fileobj=BytesIO(b"".join(data))) as contents:
        return contents.extractfile(name).read()


def set_config(container, name, content):
    if not container.put_archive("/", archive({f"/tmp/{name}": content})):
        raise RuntimeError(f"Could not update {name}")


def cell_probe_count(core, key):
    return next(cell for cell in core.sample()["cells"] if cell["id"] == key)["healthy"]


def repair_probes(core, baseline, cells):
    total = baseline["total"]
    try:
        wait_until(lambda: core.sample()["healthy"] == total, "recovery probes", timeout=16)
    except RuntimeError:
        for cell in core.sample()["cells"]:
            if cell["id"] in cells and cell["healthy"] < cell["expected"]:
                core.restart_ue(cell["id"])
        wait_until(lambda: core.sample()["healthy"] == total, "UE recovery after retry", timeout=45)


def ue_pool_check(core, site, rollback):
    """Cap an isolated lab allocation range, then offer one normal extra UE."""
    smf = core.get("smf")
    original = copy_config(smf, "arena-nf.yaml")
    design = core.design
    target_pool = design["pool"]
    total = core.sample_total()
    limited = yaml.safe_load(original)
    limited["smf"]["session"][0]["range"] = [
        f"{address(target_pool, 2)}-{address(target_pool, total + 1)}"]

    def reload_core(config):
        set_config(smf, "arena-nf.yaml", config)
        smf.restart(timeout=3)
        for index, candidate in enumerate(design["sites"]):
            upf = core.get(f"{candidate['id']}-upf")
            upf.restart(timeout=3)
            local = address(design["core"], 40 + index)
            wait_until(lambda: core.pfcp_ready(upf, local), f"PFCP ready for {candidate['id']}", timeout=25)
        core.get("amf").restart(timeout=3)
        for candidate in design["sites"]:
            for cell in candidate["cells"]:
                key = cell["id"]
                gnb = core.get(f"{key}-gnb")
                gnb.restart(timeout=2)
                wait_until(lambda: ng_setup_ready(gnb), f"NG Setup for {key}", timeout=25)
                core.restart_ue(key)
        wait_until(lambda: core.sample()["healthy"] == total, "UEs attached with configured pool", timeout=25)

    rollback.callback(reload_core, original)
    reload_core(yaml.safe_dump(limited).encode())
    imsi = "999700001999900"
    core.mongosh(provision_js([imsi]))
    rollback.callback(core.mongosh, remove_js([imsi]))
    settings = yaml.safe_load((ROOT / "lab/templates/ue.yaml").read_bytes())
    settings.update(supi=f"imsi-{imsi}", gnbSearchList=[address(site["fronthaul"], 20)])
    network = core.client.networks.get(core.name(f"{site['id']}-fronthaul"))
    since = int(time.time())
    box = core.start("pool-check-ue", RAN_IMAGE,
                     ["/UERANSIM/build/nr-ue", "-c", "/tmp/ran.yaml", "-n", "1"],
                     [(network, address(site["fronthaul"], 15), "pool-check-ue")],
                     {"/tmp/ran.yaml": yaml.safe_dump(settings).encode()},
                     {"cap_add": ["NET_ADMIN"], "devices": ["/dev/net/tun:/dev/net/tun:rwm"]})
    rollback.callback(box.remove, force=True)

    def rejected_for_capacity():
        logs = box.logs(tail=160).decode(errors="replace").lower()
        return ("registration is successful" in logs and "pdu session establishment reject" in logs and
                any(imsi in row and "No IP addresses available" in row
                    for row in smf.logs(since=since).decode(errors="replace").splitlines()))

    wait_until(rejected_for_capacity, "extra UE registration followed by PDU session rejection", timeout=25)
    if core.sample()["healthy"] != total:
        raise RuntimeError("Established sessions did not stay healthy during the capacity check")
    return f"An extra UE registered but its PDU request was rejected while all {total} allocated UE probes passed", None


def run_advanced(core, scenario, seed, resolved, baseline, notify):
    step, site, target, cells = resolved
    fault = step.fault
    if step.delay_s:
        time.sleep(step.delay_s)
    started = time.monotonic()

    def event(kind, **details):
        now = datetime.now(timezone.utc).isoformat()
        notify({"event": kind, "at": now, "fault": fault, "target": target, **details})
        return now

    injected = event("Applying fault")
    with ExitStack() as rollback:
        evidence, restored = exercise(core, fault, site, target, cells, rollback)
        if not evidence:
            raise RuntimeError("The expected fault signal was not observed")
        event("Fault detected", evidence=evidence)
        detected = time.monotonic() - started
    cleared = event("Fault cleared")
    if restored:
        wait_until(restored, "restored protocol or resource signal", timeout=45)
    repair_probes(core, baseline, cells)
    event("Recovery verified", healthy=baseline["total"])
    return {"scenario_id": scenario.id, "seed": seed, "passed": True,
            "evidence": evidence, "detect_s": detected,
            "recovered_ues": baseline["total"],
            "answer_key": [{"fault_id": "1", "fault": fault, "target": target,
                            "injected_at": injected, "cleared_at": cleared}]}


def exercise(core, fault, site, target, cells, rollback):
    if fault == "ue-pool-exhausted":
        return ue_pool_check(core, site, rollback)
    if fault == "registration-storm":
        amf = core.get("amf")
        since = int(time.time())
        with ThreadPoolExecutor(max_workers=len(cells)) as pool:
            list(pool.map(core.restart_ue, cells))
        observed = []

        def registration_burst():
            logs = amf.logs(since=since).decode(errors="replace")
            observed[:] = re.findall(r"Registration request", logs, re.IGNORECASE)
            return len(observed) >= len(cells)

        wait_until(registration_burst, "AMF registration burst", timeout=25)
        return f"AMF recorded {len(observed)} registration requests after concurrent restart", None

    if fault == "n4-pfcp-loss":
        upf = core.get(f"{target}-upf")
        smf = address(core.design["core"], 20 + CORE_NFS.index("smf"))
        local = address(core.design["core"], 40 + core.design["sites"].index(site))
        if not core.pfcp_ready(upf, local):
            raise RuntimeError("The UPF must have a PFCP peer before injection")
        spec = ["-s", smf, "-p", "udp", "--dport", "8805", "-m", "comment",
                "--comment", "arena-n4-loss", "-j", "DROP"]
        firewall(core, upf, "INPUT", spec, rollback)
        core.restart_ue(cells[0])

        def pfcp_drops():
            rows = core.execute(upf, ["iptables", "-w", "2", "-L", "INPUT", "-n", "-v", "-x"])
            return any(int(row.split()[0]) > 0 for row in rows.splitlines() if "arena-n4-loss" in row)

        wait_until(pfcp_drops, "PFCP packet drops on UDP 8805", timeout=35)
        return "UPF firewall observed dropped PFCP packets from its SMF", lambda: core.pfcp_ready(upf, local)

    if fault == "upf-cpu-starved":
        upf = core.get(f"{target}-upf")
        config = upf.attrs["HostConfig"]
        saved = config["CpuPeriod"] or 100000, config["CpuQuota"] or -1
        if config["NanoCpus"]:
            raise RuntimeError("The UPF already has a NanoCPUs limit")

        def counter():
            raw = core.execute(upf, ["cat", "/sys/fs/cgroup/cpu.stat"])
            return int(dict(row.split() for row in raw.splitlines())["nr_throttled"])

        baseline = counter()
        upf.update(cpu_period=100000, cpu_quota=1000)
        rollback.callback(upf.update, cpu_period=saved[0], cpu_quota=saved[1])
        exec_output(upf, ["timeout", "3", "sh", "-c", "while :; do :; done"])
        throttled = counter() - baseline
        if throttled <= 0:
            raise RuntimeError("CPU load did not produce throttling")
        expected = f"{saved[1]} {saved[0]}" if saved[1] > 0 else f"max {saved[0]}"
        return f"UPF cgroup recorded {throttled} throttled scheduling periods", lambda: (
            core.execute(upf, ["cat", "/sys/fs/cgroup/cpu.max"]).strip() == expected)

    if fault in {"nrf-down", "udr-down", "ausf-down", "pcf-down"}:
        nf = fault.removesuffix("-down")
        container = core.get(nf)
        if not health_probe(core, nf):
            raise RuntimeError(f"{nf.upper()} SBI was unavailable before injection")
        container.stop(timeout=2)
        rollback.callback(container.start)
        wait_until(lambda: not health_probe(core, nf), f"{nf.upper()} SBI outage", timeout=12)
        return f"Independent SBI request to {nf.upper()} failed while it was stopped", lambda: health_probe(core, nf)

    if fault in {"subscriber-deprovisioned", "wrong-subscriber-key"}:
        ue = core.get(f"{target}-ue")
        numbers = core.execute(ue, ["/UERANSIM/build/nr-cli", "--dump"]).splitlines()
        imsis = sorted(set(line.strip().removeprefix("imsi-") for line in numbers
                           if re.fullmatch(r"imsi-999700001\d{6}", line.strip())))
        expected = next(cell["expected"] for cell in core.sample()["cells"] if cell["id"] == target)
        if len(imsis) != expected:
            raise RuntimeError("Could not verify the target synthetic UE block")
        query = "{imsi:{$in:" + json.dumps(imsis) + "}}"
        backup = core.mongosh(f"print(EJSON.stringify(db.subscribers.find({query}).toArray(), {{relaxed:false}}))").strip()
        if len(json.loads(backup)) != expected:
            raise RuntimeError("Could not capture the synthetic subscriber records")
        originals = f"for (const entry of EJSON.parse({json.dumps(backup)}))"
        rollback.callback(core.restart_ue, target)
        since = int(time.time())
        if fault == "subscriber-deprovisioned":
            rollback.callback(core.mongosh, originals +
                              " db.subscribers.replaceOne({imsi:entry.imsi}, entry, {upsert:true})")
            core.mongosh(f"db.subscribers.deleteMany({query})")
        else:
            rollback.callback(core.mongosh, originals +
                              ' db.subscribers.updateOne({imsi:entry.imsi}, {$set:{"security.k":entry.security.k}})')
            core.mongosh(f'db.subscribers.updateMany({query}, {{$set:{{"security.k":"{"0" * 32}"}}}})')
        core.restart_ue(target)
        patterns = ("initial registration failed", "registration reject", "illegal ue") if fault == "subscriber-deprovisioned" else (
            "mac failure", "authentication reject", "authentication failure due to sqn out of range")

        def rejected():
            logs = ue.logs(since=since).decode(errors="replace").lower()
            return any(pattern in logs for pattern in patterns) and cell_probe_count(core, target) == 0

        wait_until(rejected, "subscriber rejection and lost probes", timeout=30)
        return "UE logs showed registration or authentication rejection and tunnel probes failed", None

    gnb, source, dest, upf = cell_path(core, site, target)
    if fault == "n2-sctp-loss":
        amf = address(core.design["core"], 20 + CORE_NFS.index("amf"))
        if not sctp_connect(core, gnb, amf):
            raise RuntimeError("N2 SCTP was unavailable before injection")
        spec = ["-d", amf, "-p", "sctp", "--dport", "38412", "-j", "DROP"]
        firewall(core, gnb, "OUTPUT", spec, rollback)
        if sctp_connect(core, gnb, amf):
            raise RuntimeError("N2 SCTP still accepted a connection")
        return "Active SCTP association attempt from the gNodeB namespace timed out", lambda: sctp_connect(core, gnb, amf)
    if fault == "n3-mtu-mismatch":
        dev, mtu = interface(gnb, source)
        if ping(gnb, source, dest, size=1300)[0]:
            raise RuntimeError("Large N3 packet failed before injection")
        core.execute(gnb, ["ip", "link", "set", "dev", dev, "mtu", "1200"])
        rollback.callback(core.execute, gnb, ["ip", "link", "set", "dev", dev, "mtu", str(mtu)])
        small, _ = ping(gnb, source, dest)
        large, error = ping(gnb, source, dest, size=1300)
        if small or not large or "message too long" not in error.lower():
            raise RuntimeError(f"Expected only the large DF packet to fail: {error}")
        return "Small N3 ping succeeded and a large DF ping exceeded the reduced MTU", lambda: (
            ping(gnb, source, dest, size=1300)[0] == 0)
    if fault in {"n3-reorder-duplicate", "n3-reorder"}:
        dev, _ = interface(upf, dest)
        profile = ["duplicate", "100%"] if fault == "n3-reorder-duplicate" else [
            "delay", "250ms", "reorder", "100%", "gap", "2"]
        core.execute(upf, ["tc", "qdisc", "add", "dev", dev, "root", "netem", *profile])
        rollback.callback(core.execute, upf, ["tc", "qdisc", "del", "dev", dev, "root"])
        if fault == "n3-reorder":
            def replies():
                code, output = exec_output(gnb, ["ping", "-I", source, "-c", "6", "-i", "0.1", "-W", "1", dest])
                if code:
                    return []
                return [int(seq) for seq in re.findall(r"icmp_seq=(\d+) ttl=", output)]

            packets = replies()
            if len(packets) != 6 or packets == sorted(packets):
                raise RuntimeError(f"Expected six N3 replies with reordering, observed {packets}")
            return f"N3 ping replies arrived out of order: {packets}", lambda: replies() == list(range(1, 7))
        _, reply = ping(gnb, source, dest, count=3)
        if "(DUP!)" not in reply:
            raise RuntimeError("No duplicate packet reached the N3 ping probe")
        return "N3 ping observed duplicate replies with netem enabled", lambda: (
            "(DUP!)" not in ping(gnb, source, dest, count=3)[1])
    if fault == "tac-not-served":
        original = copy_config(gnb, "ran.yaml")
        altered = yaml.safe_load(original)
        used = {site["tac"] for site in core.design["sites"]}
        altered["tac"] = next(tac for tac in range(1, 100) if tac not in used)

        def restore():
            set_config(gnb, "ran.yaml", original)
            gnb.restart(timeout=2)
            wait_until(lambda: ng_setup_ready(gnb), "NG Setup with the supported TAC", timeout=20)
            core.restart_ue(target)

        rollback.callback(restore)
        set_config(gnb, "ran.yaml", yaml.safe_dump(altered).encode())
        gnb.restart(timeout=2)
        core.restart_ue(target)
        wait_until(lambda: cell_probe_count(core, target) == 0, "unsupported TAC probe loss", timeout=20)
        gnb.reload()
        start = datetime.fromisoformat(gnb.attrs["State"]["StartedAt"])
        wait_until(lambda: b"ng setup procedure is failed" in gnb.logs(since=start).lower() or
                   b"initial registration failed" in core.get(f"{target}-ue").logs(since=start).lower(),
                   "explicit TAC rejection evidence", timeout=25)
        return f"The lab rejected TAC {altered['tac']} and the target UE probes failed", lambda: ng_setup_ready(gnb)
    raise ValueError(f"Unsupported operation: {fault}")
