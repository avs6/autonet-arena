"""Read-only investigation tools a harness may call through the gateway.

Every tool reads the topology, the signal store or the lab. None reads the fault engine or
its answer key. Each takes one dict of params and returns a dict.
"""

from __future__ import annotations

import re
import time

from anl4.harness.contract.v1 import ToolSpec
from anl4.lab.deployer import Lab
from anl4.topology.models import Topology

ANSI = re.compile(r"\x1b\[[0-9;]*m")
N2_ATTEMPT = re.compile(r"Trying to establish SCTP|SCTP connection established|SCTP could not connect: (.+)")
ENTITY = {"type": "string", "description": "Entity id from the topology"}


def _spec(name, description, properties, required=()):
    return ToolSpec(name=name, description=description,
                    input_schema={"type": "object", "properties": properties, "required": list(required)})


SPECS = [
    _spec("topology", "The topology subtree under an entity: ids, kinds, names, parents, addresses.",
          {"entity_id": ENTITY}, ["entity_id"]),
    _spec("probe_status", "Per-UE HTTP probe results for every UE block under an entity, last 3 samples.",
          {"entity_id": ENTITY}, ["entity_id"]),
    _spec("ue_state", "Sessions up versus expected for a UE block, idle_ues (registered but idle with data waiting), and recent error log lines.",
          {"entity_id": ENTITY}, ["entity_id"]),
    _spec("gnb_state", "A gNodeB's container state, NG (N2) state, recent warnings, lost_session_errors (packets it "
          "just dropped because it holds no PDU session for the UE), and n2_attempt: how its last SCTP "
          "connection to the AMF ended. 'Connection refused' means the path works but the AMF was not "
          "listening; 'no answer yet' or a timeout means nothing came back.",
          {"entity_id": ENTITY}, ["entity_id"]),
    _spec("nf_status", "Container state, restarts and key metrics of a network function, UPF, router or edge app.",
          {"entity_id": ENTITY}, ["entity_id"]),
    _spec("nf_logs", "Recent log lines of an entity's container, optionally filtered by a substring.",
          {"entity_id": ENTITY, "grep": {"type": "string"}, "tail": {"type": "integer", "maximum": 200}},
          ["entity_id"]),
    _spec("pfcp_sessions", "A UPF's PFCP peer count and session count.", {"entity_id": ENTITY}, ["entity_id"]),
    _spec("routes", "The IP routing table inside a UPF, router, edge app or gNodeB.", {"entity_id": ENTITY},
          ["entity_id"]),
    _spec("ping", "ICMP reachability between two entities on their shared network. From a UE block, "
                  "to='gateway' pings the UPF through the UE's GTP tunnel; to=<gnb id> pings over fronthaul.",
          {"from_id": ENTITY, "to": {"type": "string"}}, ["from_id", "to"]),
    _spec("recent_changes", "Operator actions and topology revisions in the last 15 minutes.",
          {"entity_id": ENTITY}, ["entity_id"]),
]


def n2_attempt(lines: list[str]) -> str | None:
    """How the gNodeB's latest SCTP connection attempt ended, from its log; None if no attempt is in it."""
    for line in reversed(lines):
        match = N2_ATTEMPT.search(line)
        if match:
            return (match.group(1) or "").strip() or ("established" if "established" in match.group() else "no answer yet")
    return None


class Tools:
    def __init__(self, topology_provider, signals, lab_factory, audit=None, revisions=None):
        self.topology_provider = topology_provider
        self.signals = signals
        self.lab_factory = lab_factory
        self.audit = audit or (lambda: [])
        self.revisions = revisions or (lambda: [])

    def handlers(self) -> dict:
        return {spec.name: getattr(self, spec.name) for spec in SPECS}

    def _t(self) -> Topology:
        topology = self.topology_provider()
        if topology is None:
            raise RuntimeError("no topology is deployed")
        return topology

    def _entity(self, params, key="entity_id"):
        topology = self._t()
        entity_id = params.get(key)
        if not entity_id or not topology.has(entity_id):
            raise KeyError(entity_id)
        return topology, topology.get(entity_id)

    # ---- tools ------------------------------------------------------------------------
    def topology(self, params):
        topology, entity = self._entity(params)
        rows = []
        for item in topology.subtree(entity.id):
            attrs = {key: value for key, value in item.attrs.items() if key != "imsis"}
            if "imsis" in item.attrs:
                attrs["imsi_range"] = [item.attrs["imsis"][0], item.attrs["imsis"][-1]]
            rows.append({"id": item.id, "kind": item.kind, "name": item.name, "parent": item.parent,
                         "attrs": attrs})
        return {"root": entity.id, "entities": rows}

    def probe_status(self, params):
        topology, entity = self._entity(params)
        blocks = [item for item in topology.subtree(entity.id) if item.kind == "ue_block"]
        result = []
        for block in blocks:
            samples = [sample for sample in self.signals.series(block.id, 3) if sample]
            latest = samples[-1] if samples else {}
            errors: dict[str, int] = {}
            for probe in latest.get("probes", []):
                if probe["status"] != "healthy":
                    errors[probe.get("error") or probe["status"]] = errors.get(probe.get("error") or probe["status"], 0) + 1
            result.append({"ue_block": block.id, "gnb": block.parent, "expected": block.attrs["count"],
                           "sessions": latest.get("tunnels"), "healthy": latest.get("healthy"),
                           "median_latency_ms": latest.get("latency_ms"), "errors": errors,
                           "history_healthy": [sample.get("healthy") for sample in samples]})
        return {"ue_blocks": result}

    def ue_state(self, params):
        topology, block = self._entity(params)
        if block.kind != "ue_block":
            raise ValueError("ue_state needs a ue_block id")
        signal = self.signals.latest.get(block.id, {})
        with self.lab_factory() as lab:
            container = lab.get(block.attrs["container"])
            lines = container.logs(tail=150).decode(errors="replace").splitlines()
            idle = lab.idle_ues(block.attrs["container"]) if container.status == "running" else None
        errors = [line[-160:] for line in lines if "[error]" in line or "reject" in line.lower()][-6:]
        return {"ue_block": block.id, "expected": block.attrs["count"], "sessions_up": signal.get("tunnels"),
                "probes_healthy": signal.get("healthy"), "idle_ues": idle, "recent_errors": errors}

    def gnb_state(self, params):
        topology, gnb = self._entity(params)
        if gnb.kind != "gnb":
            raise ValueError("gnb_state needs a gnb id")
        with self.lab_factory() as lab:
            container = lab.get(gnb.attrs["container"])
            status = lab.cli_status(gnb.attrs["container"]) if container.status == "running" else None
            lines = [ANSI.sub("", line) for line in container.logs(tail=2000).decode(errors="replace").splitlines()]
            lost = lab.lost_session_errors(gnb.attrs["container"])
        warnings = [line[-160:] for line in lines[-200:] if "[error]" in line or "[warning]" in line][-6:]
        attempt, note = n2_attempt(lines), ""
        ng_up = None if status is None else status.get("is-ngap-up") == "true"
        if status is None and container.status == "running":
            # nr-cli hangs while a connection attempt is blocked, but an attempt that has not
            # succeeded already says NG is down.
            ng_up = False if attempt not in {None, "established"} else None
            note = "nr-cli gave no answer; NG state " + ("read from the gNodeB log" if ng_up is False else "unknown")
        return {"gnb": gnb.id, "container": container.status, "ng_up": ng_up, "ng_note": note,
                "n2_attempt": attempt, "lost_session_errors": lost, "recent_warnings": warnings}

    def nf_status(self, params):
        topology, entity = self._entity(params)
        if "container" not in entity.attrs or entity.kind in {"gnb", "ue_block"}:
            raise ValueError("nf_status needs a network function, UPF, router or edge id")
        with self.lab_factory() as lab:
            container = lab.get(entity.attrs["container"])
            container.reload()
            state = container.attrs["State"]
        result = {"entity": entity.id, "state": container.status, "started_at": state.get("StartedAt"),
                  "finished_at": state.get("FinishedAt"), "restart_count": container.attrs.get("RestartCount")}
        if entity.kind == "upf" and container.status == "running":
            try:
                result.update(self.pfcp_sessions(params))
            except Exception as error:  # noqa: BLE001 - metrics are extra, not the answer
                result["metrics_error"] = str(error)[:200]
        return result

    def nf_logs(self, params):
        topology, entity = self._entity(params)
        if "container" not in entity.attrs:
            raise ValueError("this entity has no container")
        tail = max(1, min(int(params.get("tail") or 80), 200))
        grep = (params.get("grep") or "").lower()
        with self.lab_factory() as lab:
            lines = lab.get(entity.attrs["container"]).logs(tail=tail * 4).decode(errors="replace").splitlines()
        lines = [ANSI.sub("", line)[-200:] for line in lines]
        if grep:
            lines = [line for line in lines if grep in line.lower()]
        return {"entity": entity.id, "lines": lines[-tail:]}

    def pfcp_sessions(self, params):
        topology, upf = self._entity(params)
        if upf.kind != "upf":
            raise ValueError("pfcp_sessions needs a upf id")
        with self.lab_factory() as lab:
            text = lab.execute(lab.get(upf.attrs["container"]),
                               ["curl", "-fsS", "--max-time", "2", f"http://{upf.attrs['pfcp_ip']}:9090/metrics"])
        values = {}
        for line in text.splitlines():
            for metric, key in (("pfcp_peers_active ", "pfcp_peers"),
                                ("fivegs_upffunction_upf_sessionnbr ", "sessions")):
                if line.startswith(metric):
                    values[key] = int(float(line.split()[-1]))
        return values

    def routes(self, params):
        topology, entity = self._entity(params)
        if entity.kind not in {"upf", "router", "edge", "gnb"}:
            raise ValueError("routes needs a upf, router, edge or gnb id")
        with self.lab_factory() as lab:
            text = lab.execute(lab.get(entity.attrs["container"]), ["ip", "route"])
        if not text.strip():
            raise RuntimeError("the route table could not be read")
        return {"entity": entity.id, "routes": text.strip().splitlines()}

    def ping(self, params):
        topology, source = self._entity(params, "from_id")
        to = params.get("to", "")
        argv = None
        if source.kind == "ue_block":
            if to == "gateway":
                argv = ["ping", "-I", "uesimtun0", "-c", "2", "-W", "1", topology.region.attrs["ue_gateway"]]
            elif topology.has(to) and topology.get(to).kind == "gnb":
                argv = ["ping", "-c", "2", "-W", "1", topology.get(to).attrs["fh_ip"]]
        elif source.kind == "gnb" and topology.has(to):
            target = topology.get(to)
            ip = {"nf": target.attrs.get("ip"), "upf": target.attrs.get("n3_ip")}.get(target.kind)
            argv = ["ping", "-c", "2", "-W", "1", ip] if ip else None
        elif source.kind == "upf" and topology.has(to):
            target = topology.get(to)
            ip = {"edge": target.attrs.get("ip"), "nf": target.attrs.get("ip")}.get(target.kind)
            argv = ["ping", "-c", "2", "-W", "1", ip] if ip else None
        if not argv:
            raise ValueError("unsupported ping: use ue_block->gateway|gnb, gnb->nf-amf|upf, upf->edge|nf")
        started = time.monotonic()
        with self.lab_factory() as lab:
            container = lab.get(source.attrs["container"])
            code, out = container.exec_run(["timeout", "5", *argv])
        text = out.decode(errors="replace")
        received = re.search(r"(\d+) received", text)
        return {"from": source.id, "to": to, "reachable": code == 0,
                "received": int(received.group(1)) if received else 0, "sent": 2,
                "elapsed_ms": round((time.monotonic() - started) * 1000)}

    def recent_changes(self, params):
        topology, entity = self._entity(params)
        cutoff = time.time() - 900
        # Only changes that actually happened. Proposals and approvals are not changes, and
        # showing them would let one harness read another's answer.
        done = {"verified", "unverified", "failed"}
        actions = [{key: entry.get(key) for key in ("at", "actor", "action", "target", "what")}
                   for entry in self.audit() if entry.get("ts", 0) >= cutoff and entry.get("what") in done]
        return {"actions": actions[-20:], "topology_revisions": self.revisions()[-3:]}
