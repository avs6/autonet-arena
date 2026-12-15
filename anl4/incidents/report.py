"""A root-cause report for one finished incident, as Markdown that reads without the console.

Built only from what the incident, its harness runs and its fixes recorded. It knows nothing
about injected faults.
"""

from __future__ import annotations

from datetime import datetime, timezone

from anl4.faults.catalog import CATALOG
from anl4.topology.models import Topology

FIX_STATE = {"verified": "worked, confirmed by telemetry", "unverified": "ran, but the symptoms stayed",
             "failed": "failed to run", "declined": "declined by a person", "rejected": "refused by policy",
             "awaiting_approval": "never approved", "proposed": "never run", "executing": "still running"}


def _time(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def _clock(iso: str | None) -> str:
    return f"{_time(iso):%H:%M:%S}" if iso else "never"


def _took(start: str, end: str | None) -> str:
    if not end:
        return "not reached"
    seconds = (_time(end) - _time(start)).total_seconds()
    return f"{seconds:.0f} s" if seconds < 120 else f"{int(seconds // 60)} min {int(seconds % 60)} s"


def _cell(text) -> str:
    return " ".join(str(text).replace("|", "/").split()) or "-"


def _table(head: list[str], rows: list[list]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(_cell(cell) for cell in row) + " |" for row in rows), ""]


def incident_report(incident: dict, proposals: list[dict], harness_runs: list[dict],
                    topology: Topology | None) -> str:
    """`incident`, `proposals` and `harness_runs` are plain dicts (as stored)."""
    def name(entity_id: str) -> str:
        known = topology.get(entity_id).name if topology and topology.has(entity_id) else None
        return f"{known} ({entity_id})" if known and known != entity_id else entity_id

    finding = incident.get("finding")
    fault = CATALOG.get(finding["fault_class"]) if finding else None
    cause = fault.name if fault else finding["fault_class"] if finding else None
    worked = next((item for item in proposals if item["state"] == "verified"), None)
    ended = incident.get("resolved_at") or incident.get("closed_at")

    if cause:
        outcome = f"The cause was **{cause}** on **{name(finding['root_entity'])}**."
    else:
        outcome = "No harness found the cause."
    if worked:
        outcome += f" The fix `{worked['action']}` on {name(worked['target'])} worked."
    elif incident.get("resolved_at"):
        outcome += " The symptoms cleared without a confirmed fix."
    else:
        outcome += " A person closed the incident before the symptoms cleared."

    lines = [f"# Root-cause report: {name(incident['scope'])}", "",
             f"Incident `{incident['id']}`, {_time(incident['opened_at']):%d %B %Y}. All times are UTC.", "",
             "## Summary", "", outcome, "",
             *_table(["Milestone", "Time", "After opening"], [
                 ["Opened by telemetry", _clock(incident["opened_at"]), "0 s"],
                 ["Diagnosed", _clock(incident.get("diagnosed_at")), _took(incident["opened_at"], incident.get("diagnosed_at"))],
                 *([["Fix started", _clock(worked["executed_at"]), _took(incident["opened_at"], worked["executed_at"])]]
                   if worked and worked.get("executed_at") else []),
                 ["Resolved" if incident.get("resolved_at") else "Closed by a person", _clock(ended),
                  _took(incident["opened_at"], ended)]]),
             "## Root cause", ""]
    if finding:
        lines += [f"{finding['summary']} The `{finding['harness']}` harness concluded this with "
                  f"{round(finding['confidence'] * 100)}% confidence.", ""]
        if fault:
            lines += [f"What this fault means: {fault.description}", ""]
    else:
        lines += ["No harness reached a diagnosis.", ""]

    symptoms = sorted(incident["symptoms"], key=lambda item: item["first_seen"])
    lines += ["## What telemetry saw", "", *_table(
        ["First seen", "Symptom", "Equipment", "Detail"],
        [[_clock(item["first_seen"]), item["type"].replace("_", " "), name(item["entity_id"]), item["detail"]]
         for item in symptoms])]

    cited = set((finding or {}).get("evidence_refs") or [])
    checks = [(run["harness"], event) for run in harness_runs for event in run.get("events", []) if event["type"] == "tool"]
    lines += ["## Evidence", ""]
    if checks:
        lines += ["The checks the harnesses made. Cited means the diagnosis relies on it.", "", *_table(
            ["Time", "Harness", "Check", "On", "Result", "Cited"],
            [[_clock(event["at"]), harness, event["data"]["tool"].replace("_", " "),
              ", ".join(name(str(value)) for value in (event["data"].get("params") or {}).values()),
              event["data"]["status"], "yes" if event["data"].get("evidence_id") in cited else "no"]
             for harness, event in checks])]
    else:
        lines += ["The harness run records are no longer stored.", ""]

    lines += ["## Action taken", ""]
    if proposals:
        def approval(item):
            if item.get("approvals"):
                return ", ".join(item["approvals"])
            return "not needed at this autonomy level" if item.get("executed_at") else "none"

        lines += _table(["Fix", "On", "Proposed by", "Approved by", "Outcome"], [
            [f"`{item['action']}`", name(item["target"]), item["source"], approval(item),
             FIX_STATE.get(item["state"], item["state"])] for item in proposals])
    else:
        lines += ["No fix was proposed.", ""]

    lines += ["## Timeline", "", *_table(["Time", "What happened"], [
        [_clock(event["at"]), text] for event in incident["timeline"] if (text := _event(event, name))])]
    return "\n".join(lines)


def _event(event: dict, name) -> str | None:
    """One line per event. Tool calls are left out: the evidence table has them."""
    kind = event["kind"]
    target = f"{event.get('action')} on {name(event['target'])}" if event.get("target") else ""
    detail = f": {event['detail']}" if event.get("detail") else ""
    person = event.get("user") or event.get("by") or "a person"
    return {
        "opened": "Incident opened",
        "symptom": f"{str(event.get('type')).replace('_', ' ')} on {name(event.get('entity_id', ''))} ({event.get('state')}){detail}",
        "scope": f"Scope widened to {name(event.get('scope', ''))}",
        "harness_started": f"Harness {event.get('harness')} started",
        "harness_done": f"Harness {event.get('harness')} finished without a diagnosis: {event.get('summary')}",
        "harness_failed": f"Harness {event.get('harness')} failed: {event.get('error')}",
        "finding": f"Harness {event.get('harness')} diagnosed: {event.get('summary')}",
        "proposal": f"{event.get('source')} proposed {target}",
        "proposal_rejected": f"Proposal refused: {event.get('error')}",
        "approval": f"{person} approved {target}",
        "declined": f"{person} declined {target}",
        "action": f"{target} {event.get('state')}{detail}",
        "verify": f"Check after {target}: {event.get('state')}{detail}",
        "alarm": f"{person} changed the {event.get('type')} alarm to {str(event.get('state')).replace('_', ' ')}",
        "alert": f"Approval alert {event.get('state')}{detail}",
        "note": f"Note from {person}: {event.get('text')}",
        "resolved": "All symptoms cleared, incident resolved",
        "closed": f"Incident closed{': ' + event['resolution'] if event.get('resolution') else ''}",
    }.get(kind)
