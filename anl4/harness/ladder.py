"""The signalling around an incident, read back from the network functions' own logs.

Each rule turns one log line into one message between UE, gNodeB, AMF, SMF and UPF. Every message
is taken from one log only, so it appears once. A request whose answer never shows up is "missing".
Only lines the software wrote are used: what no log mentions (a silently dropped packet, say) can
show up as a missing answer, but never as a message of its own.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from anl4.harness.tools import ANSI
from anl4.topology.models import Topology

BEFORE_S, AFTER_S = 25, 5     # telemetry notices a fault some seconds after the messages fail
LONGEST_S = 600               # of an incident that stays open
ANSWER_S = 5                  # a request this close to the end may still be answered
MERGE_S = 2                   # the same message from several UEs within this time is one row
FIRST_ROWS, LAST_ROWS = 120, 80

PFCP_TYPES = {"1": "Heartbeat Request", "5": "Association Setup Request", "50": "Session Establishment Request",
              "52": "Session Modification Request", "54": "Session Deletion Request"}
PFCP_SILENT = r"No Re\w+\. Give up! for step \d+ type (?P<pfcp>\d+) peer \[(?P<peer>[\d.]+)\]"
STARTED, STOPPED = r"initialize\.\.\.done", r"SIGTERM received"

# log -> (pattern, protocol, from, to, message, state); a `detail` group explains a failure.
# from == to is something that happened inside one function.
RULES = {
    "gnb": [
        (r"^UERANSIM v", "", "gnb", "gnb", "gNodeB software started", "ok"),
        (r"what\(\):\s+(?P<detail>.+)", "", "gnb", "gnb", "gNodeB software crashed", "failed"),
        (r"Trying to establish SCTP", "SCTP", "gnb", "amf", "SCTP connect", "ok"),
        (r"SCTP connection established", "SCTP", "amf", "gnb", "SCTP connected", "ok"),
        (r"SCTP could not connect: (?P<detail>.+)", "SCTP", "amf", "gnb", "SCTP connect failed", "failed"),
        (r"Sending NG Setup Request", "NGAP", "gnb", "amf", "NG Setup Request", "ok"),
        (r"NG Setup Response received", "NGAP", "amf", "gnb", "NG Setup Response", "ok"),
        (r"NG Setup Failure received", "NGAP", "amf", "gnb", "NG Setup Failure", "failed"),
        (r"Initial Context Setup Request received", "NGAP", "amf", "gnb", "Initial Context Setup Request", "ok"),
        (r"PDU session resource\(s\) setup", "NGAP", "amf", "gnb", "PDU Session Resource Setup", "ok"),
        (r"UE Context Release Command received", "NGAP", "amf", "gnb", "UE Context Release Command", "ok"),
        (r"Discarding RRC Setup Request, (?P<detail>.+)", "RRC", "gnb", "ue", "RRC Setup Request ignored", "failed"),
        (r"(?P<detail>PDU session not found)", "GTP-U", "gnb", "upf", "Uplink data dropped", "failed"),
    ],
    "ue": [
        (r"Radio link failure detected", "RRC", "gnb", "ue", "Radio link lost", "failed"),
        (r"Sending RRC Setup Request", "RRC", "ue", "gnb", "RRC Setup Request", "ok"),
        (r"RRC connection established", "RRC", "gnb", "ue", "RRC Setup", "ok"),
        (r"Sending Initial Registration", "NAS", "ue", "amf", "Registration Request", "ok"),
        (r"Authentication Request received", "NAS", "amf", "ue", "Authentication Request", "ok"),
        (r"Security Mode Command received", "NAS", "amf", "ue", "Security Mode Command", "ok"),
        (r"Registration accept received", "NAS", "amf", "ue", "Registration Accept", "ok"),
        (r"Initial Registration failed \[(?P<detail>[^\]]+)\]", "NAS", "amf", "ue", "Registration Reject", "failed"),
        (r"Sending Service Request", "NAS", "ue", "amf", "Service Request", "ok"),
        (r"Service Accept received", "NAS", "amf", "ue", "Service Accept", "ok"),
        (r"Service Reject received(?: \[(?P<detail>[^\]]+)\])?", "NAS", "amf", "ue", "Service Reject", "failed"),
        (r"(?:Sending|Retransmitting) PDU Session Establishment Request", "NAS", "ue", "smf",
         "PDU Session Establishment Request", "ok"),
        (r"PDU Session Establishment Accept received", "NAS", "smf", "ue", "PDU Session Establishment Accept", "ok"),
        (r"PDU Session Establishment Reject received(?: \[(?P<detail>[^\]]+)\])?", "NAS", "smf", "ue",
         "PDU Session Establishment Reject", "failed"),
    ],
    "amf": [
        (STARTED, "", "amf", "amf", "AMF started", "ok"),
        (STOPPED, "", "amf", "amf", "AMF stopped", "failed"),
        # Open5GS says "refused" here for any gNodeB whose association ends.
        (r"gNB-N2\[(?P<peer>[\d.]+)\] connection refused!!!", "SCTP", "gnb", "amf", "N2 association lost", "failed"),
    ],
    "smf": [
        (STARTED, "", "smf", "smf", "SMF started", "ok"),
        (STOPPED, "", "smf", "smf", "SMF stopped", "failed"),
        (PFCP_SILENT, "PFCP", "smf", "upf", "", "missing"),
    ],
    "upf": [
        (STARTED, "", "upf", "upf", "UPF started", "ok"),
        (STOPPED, "", "upf", "upf", "UPF stopped", "failed"),
        (r"PFCP associated", "PFCP", "smf", "upf", "PFCP Association Setup", "ok"),
        (r"PFCP de-associated", "PFCP", "smf", "upf", "PFCP association lost", "failed"),
        (r"\[Added\] Number of UPF-[Ss]essions", "PFCP", "smf", "upf", "PFCP Session Establishment", "ok"),
        (r"\[Removed\] Number of UPF-[Ss]essions", "PFCP", "smf", "upf", "PFCP Session Deletion", "ok"),
        (PFCP_SILENT, "PFCP", "upf", "smf", "", "missing"),
    ],
}
RULES = {log: [(re.compile(rule[0]), *rule[1:]) for rule in rules] for log, rules in RULES.items()}
ANSWERS = {
    "SCTP connect": {"SCTP connected", "SCTP connect failed"},
    "NG Setup Request": {"NG Setup Response", "NG Setup Failure"},
    "RRC Setup Request": {"RRC Setup"},
    "Registration Request": {"Authentication Request", "Registration Accept", "Registration Reject"},
    "Service Request": {"Service Accept", "Service Reject"},
    "PDU Session Establishment Request": {"PDU Session Establishment Accept", "PDU Session Establishment Reject"},
}
UE = re.compile(r"\[(\d{10,})\|")


def _time(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def parse(log: str, entity: str, text: str, peers: dict[str, str]) -> list[dict]:
    """Messages in one log written with Docker timestamps. `peers` maps the addresses that matter to their
    entity; lines about any other peer are left out."""
    found = []
    for line in text.splitlines():
        stamp, _, line = line.partition(" ")
        line = ANSI.sub("", line)
        for pattern, protocol, source, target, name, state in RULES[log]:
            match = pattern.search(line)
            if not match:
                continue
            groups = match.groupdict()
            peer = groups.get("peer")
            if peer and peer not in peers:
                break
            if groups.get("pfcp"):
                name = "PFCP " + PFCP_TYPES.get(groups["pfcp"], f"message type {groups['pfcp']}")
            ue = UE.search(line)
            # Docker writes nanoseconds; datetime reads microseconds.
            found.append({"at": f"{stamp[:26].rstrip('Z')}+00:00", "protocol": protocol, "from": source, "to": target,
                          "name": name, "state": state, "detail": (groups.get("detail") or "").strip(),
                          "entity": peers[peer] if peer and log != "upf" else entity, "who": ue.group(1) if ue else entity})
            break
    return found


def ladder(messages: list[dict], notes: list[dict], end: datetime) -> dict:
    """Mark unanswered requests, merge repeats into one row with a count, and put incident notes in between."""
    messages = sorted(messages, key=lambda item: item["at"])
    waiting: dict[tuple, dict] = {}
    for item in messages:
        for request, answers in ANSWERS.items():
            if item["name"] in answers:
                waiting.pop((item["who"], request), None)
        if item["name"] in ANSWERS:
            unanswered = waiting.get((item["who"], item["name"]))
            if unanswered:
                unanswered["state"] = "missing"
            waiting[(item["who"], item["name"])] = item
    for item in waiting.values():
        if (end - _time(item["at"])).total_seconds() > ANSWER_S:
            item["state"] = "missing"

    rows: list[dict] = []
    latest: dict[tuple, dict] = {}
    for item in messages:
        key = tuple(item[part] for part in ("name", "from", "to", "state", "detail", "entity"))
        row = latest.get(key)
        if row and (_time(item["at"]) - _time(row["last_at"])).total_seconds() <= MERGE_S:
            row["count"] += 1
            row["last_at"] = item["at"]
            continue
        row = {**{part: value for part, value in item.items() if part != "who"}, "count": 1, "last_at": item["at"]}
        latest[key] = row
        rows.append(row)
    left_out = max(0, len(rows) - FIRST_ROWS - LAST_ROWS)
    if left_out:
        rows = rows[:FIRST_ROWS] + rows[-LAST_ROWS:]
    return {"rows": sorted(rows + notes, key=lambda row: _time(row["at"])), "left_out": left_out,
            "left_out_after": rows[FIRST_ROWS - 1]["at"] if left_out else None}


def _notes(incident) -> list[dict]:
    """What telemetry, the harness and the executor did, to read next to the messages."""
    notes = []
    for event in incident.timeline:
        kind, where = event["kind"], event.get("entity_id") or event.get("target")
        text = {"symptom": f"Telemetry: {str(event.get('type')).replace('_', ' ')} on {where}, {event.get('state')}",
                "finding": f"{event.get('harness')} diagnosis: {event.get('summary')}",
                "verify": f"Fix {event.get('action')} on {where}: {event.get('state')}",
                "resolved": "Incident resolved"}.get(kind)
        if kind == "action" and event.get("state") == "executing":
            text = f"Fix {event.get('action')} on {where} started"
        if text:
            notes.append({"at": event["at"], "note": text, "kind": kind})
    return notes


def _sources(topology: Topology, scope: str) -> list[tuple[str, str, str]]:
    """(log, entity id, container) for everything that signals for the incident's scope."""
    cran = topology.cran_of(scope)
    entities = topology.subtree(cran.id) if cran else topology.entities
    gnbs = {entity.id for entity in entities if entity.kind == "gnb"}
    if cran and scope != cran.id:
        near = {entity.id for entity in topology.subtree(scope)} | set(topology.ancestors(scope))
        gnbs = gnbs & near or gnbs  # a UPF or edge fault concerns every gNodeB of the site
    found = [(entity.kind, entity.id, entity.attrs["container"]) for entity in entities
             if entity.kind == "upf" or entity.id in gnbs]
    found += [("ue", entity.parent, entity.attrs["container"]) for entity in entities
              if entity.kind == "ue_block" and entity.parent in gnbs]
    for name in ("amf", "smf"):
        core = topology.core_nf(name)
        found.append((name, core.id, core.attrs["container"]))
    return found


def build(lab_factory, topology: Topology | None, incident) -> dict:
    """The ladder for one incident, from the logs the containers still hold."""
    if topology is None or not topology.has(incident.scope):
        return {"rows": [], "left_out": 0, "left_out_after": None, "gnbs": [], "unreadable": []}
    start = _time(incident.opened_at) - timedelta(seconds=BEFORE_S)
    now = datetime.now(start.tzinfo)
    end = min(_time(incident.resolved_at or incident.closed_at or now.isoformat()) + timedelta(seconds=AFTER_S),
              start + timedelta(seconds=LONGEST_S), now)
    sources = _sources(topology, incident.scope)
    ids = {entity for _, entity, _ in sources}
    peers = {entity.attrs[address]: entity.id for entity in topology.entities if entity.id in ids
             for address in ("n2_ip", "pfcp_ip") if address in entity.attrs}
    smf = topology.core_nf("smf")
    peers[smf.attrs["ip"]] = smf.id
    unreadable = []

    with lab_factory() as lab:
        def read(source):
            log, entity, container = source
            try:
                text = lab.get(container).logs(timestamps=True, since=start.timestamp(), until=end.timestamp())
            except Exception:  # noqa: BLE001 - a missing container leaves a gap, not an error
                unreadable.append(container)
                return []
            return parse(log, entity, text.decode(errors="replace"), peers)

        with ThreadPoolExecutor(6) as pool:
            messages = [item for items in pool.map(read, sources) for item in items]
    return {**ladder(messages, _notes(incident), end), "unreadable": sorted(unreadable),
            "gnbs": sorted(entity for log, entity, _ in sources if log == "gnb")}

