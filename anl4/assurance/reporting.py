"""Post-incident reports: evidence, actions, scorecard, runbook and a digest."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

FAULT_CAUSES = {
    "gnb-down": ("gNodeB unavailable",
                 "The gNodeB stopped serving; its cells and UE tunnels dropped."),
    "upf-down": ("UPF unavailable",
                 "The user-plane function stopped; N3/N6 traffic for the site dropped."),
    "edge-down": ("Edge application unavailable",
                  "The edge workload stopped answering; application probes failed."),
    "n6-route-lost": ("N6 route missing",
                      "The UPF lost its route to the edge network."),
    "n3-blackhole": ("N3 GTP-U blackhole",
                     "GTP-U packets were dropped on the N3 path."),
    "fiber-cut": ("Fronthaul cut",
                  "The fronthaul network between the C-RAN and its cells was cut."),
}

ACTION_LABELS = {
    "restart_gnb": "Restart gNodeB",
    "restart_nf": "Restart network function",
    "restore_route": "Restore N6 route",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _seconds(value) -> float | None:
    try:
        return round(float(value), 2) if value is not None else None
    except (TypeError, ValueError):
        return None


def fault_class(incident) -> str:
    for symptom in incident.symptoms:
        detail = (symptom.detail or "").strip()
        if detail in FAULT_CAUSES:
            return detail
    return "unknown"


def _target_kind(action: str) -> str:
    return {"restart_gnb": "gnb", "restore_route": "site",
            "restart_nf": "network_function"}.get(action, "unknown")


def build_report(incident, proposals, runbooks, *, signed_by: str | None = None,
                 scope_name: str | None = None) -> dict:
    fault = fault_class(incident)
    title, cause = FAULT_CAUSES.get(fault, ("Unknown fault", "The fault class was not recorded."))
    actions = []
    for proposal in sorted(proposals, key=lambda item: item.created_at):
        if proposal.incident_id != incident.id:
            continue
        actions.append({"proposal": proposal.id, "action": proposal.action,
                        "label": ACTION_LABELS.get(proposal.action, proposal.action),
                        "target": proposal.target or proposal.params.get("target", ""),
                        "state": proposal.state, "approved_by": proposal.approved_by,
                        "created_at": proposal.created_at,
                        "executed_at": proposal.executed_at,
                        "detail": proposal.detail})
    scorecard = dict(incident.scorecard or {})
    matches = runbooks.match(fault)
    runbook = matches[0] if matches else None
    recommendations = _recommendations(incident, scorecard, actions, runbook, fault)

    payload = {
        "incident_id": incident.id,
        "scope": incident.scope,
        "scope_name": scope_name or incident.scope,
        "scope_ids": list(incident.scope_ids),
        "status": incident.status,
        "opened_at": incident.opened_at,
        "closed_at": incident.closed_at,
        "resolution": incident.resolution,
        "duration_s": _duration(incident.opened_at, incident.closed_at),
        "fault_class": fault,
        "root_cause": {"title": title, "summary": cause,
                       "rca_correct": scorecard.get("rca_correct")},
        "symptoms": [{"type": symptom.type, "entity_id": symptom.entity_id,
                      "detail": symptom.detail, "count": symptom.count,
                      "first_seen": symptom.first_seen}
                     for symptom in incident.symptoms],
        "timeline": list(incident.timeline),
        "actions": actions,
        "scorecard": scorecard,
        "runbook": ({"id": runbook["id"], "title": runbook["title"],
                     "source": runbook["source"], "uses": runbook["uses"],
                     "summary": runbook["summary"], "actions": runbook["actions"]}
                    if runbook else None),
        "recommendations": recommendations,
        "generated_at": _now(),
    }

    learned = None
    if signed_by and scorecard.get("rca_correct") and scorecard.get("action_correct") and actions:
        learned = runbooks.learn(
            fault, [{"action": entry["action"], "target_kind": _target_kind(entry["action"])}
                    for entry in actions],
            title=f"{ACTION_LABELS.get(actions[0]['action'], actions[0]['action'])} for {fault}",
            summary=f"Learned from incident {incident.id} at {incident.scope}.")
    if learned is not None:
        payload["learned_runbook"] = {"id": learned.id, "uses": learned.uses,
                                      "source": learned.source}

    digest = hashlib.sha256(_canonical(payload)).hexdigest()
    payload["integrity"] = {"algorithm": "sha256", "digest": digest}
    if signed_by:
        payload["signed"] = {"by": signed_by, "at": _now()}
    return payload


def _canonical(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      default=str).encode("utf-8")


def _duration(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    try:
        return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 2)
    except ValueError:
        return None


def _recommendations(incident, scorecard, actions, runbook, fault) -> list[str]:
    notes: list[str] = []
    if scorecard.get("action_correct") is False:
        notes.append("No expected action was proposed; review the harness evidence and the runbook.")
    if scorecard.get("rca_correct") is False:
        notes.append("The root cause was not localised to the injected target; check correlation.")
    if scorecard.get("human_touches", 0) >= 1 and scorecard.get("action_correct"):
        action = actions[0]["action"] if actions else "this action"
        notes.append(f"Certify `{action}` for fault class `{fault}` so L4 can execute it without approval.")
    if runbook is None:
        notes.append("No runbook matched this fault; sign the report to save one for next time.")
    elif runbook.get("source") == "learned":
        notes.append(f"Reused the learned runbook `{runbook['id']}` ({runbook['uses']} uses).")
    detect = scorecard.get("detect_s")
    if isinstance(detect, (int, float)) and detect > 5:
        notes.append("Detection took longer than five seconds; consider a shorter probe interval.")
    mttr = scorecard.get("mttr_s")
    if isinstance(mttr, (int, float)) and mttr > 60:
        notes.append("MTTR is above one minute; review the verification timeout and restart path.")
    if not notes:
        notes.append("No follow-up required; the incident was detected, diagnosed and repaired within policy.")
    return notes


def render_markdown(report: dict) -> str:
    score = report.get("scorecard") or {}
    lines = [
        f"# Incident report — {report.get('scope_name', report['scope'])}",
        "",
        f"- **Incident:** `{report['incident_id']}`",
        f"- **Status:** {report['status']}",
        f"- **Opened:** {report['opened_at']}",
        f"- **Closed:** {report['closed_at'] or '—'}",
        f"- **Duration:** {report['duration_s'] if report['duration_s'] is not None else '—'} s",
        f"- **Fault class:** `{report['fault_class']}`",
        f"- **Root cause:** {report['root_cause']['title']} — {report['root_cause']['summary']}",
        "",
        "## Scorecard",
        "",
        "| Detect | RCA | Action | MTTR | Human touches |",
        "| --- | --- | --- | --- | --- |",
        f"| {_fmt(score.get('detect_s'), 's')} | {_ok(score.get('rca_correct'))} | "
        f"{_ok(score.get('action_correct'))} | {_fmt(score.get('mttr_s'), 's')} | "
        f"{score.get('human_touches', 0)} |",
        "",
        "## Timeline",
        "",
    ]
    for entry in report.get("timeline") or []:
        lines.append(f"- `{entry.get('at', '')}` {entry.get('event', '')}")
    lines += ["", "## Actions", ""]
    if report.get("actions"):
        lines += ["| Action | Target | State | Approved by |", "| --- | --- | --- | --- |"]
        for action in report["actions"]:
            lines.append(f"| {action['label']} | `{action['target']}` | {action['state']} | "
                         f"{action.get('approved_by') or '—'} |")
    else:
        lines.append("No action was proposed.")
    lines += ["", "## Runbook", ""]
    runbook = report.get("runbook")
    if runbook:
        lines.append(f"**{runbook['title']}** (`{runbook['id']}`, {runbook['source']}, "
                     f"{runbook['uses']} uses)")
        lines.append("")
        lines.append(runbook["summary"])
        lines.append("")
        for step in runbook["actions"]:
            lines.append(f"1. `{step['action']}` on a {step.get('target_kind', 'target')}")
    else:
        lines.append("No matching runbook.")
    if report.get("learned_runbook"):
        learned = report["learned_runbook"]
        lines += ["", f"Saved as runbook `{learned['id']}` ({learned['source']}, "
                      f"{learned['uses']} uses)."]
    lines += ["", "## Recommendations", ""]
    for note in report.get("recommendations") or []:
        lines.append(f"- {note}")
    lines += ["", "## Integrity", "",
              f"- SHA-256: `{report['integrity']['digest']}`"]
    if report.get("signed"):
        lines.append(f"- Signed by **{report['signed']['by']}** at {report['signed']['at']}")
    else:
        lines.append("- Not signed (preview).")
    lines.append("")
    return "\n".join(lines)


def _ok(value) -> str:
    return "—" if value is None else ("yes" if value else "no")


def _fmt(value, suffix: str) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.2f}{suffix}"
    except (TypeError, ValueError):
        return str(value)


class ReportService:
    """Builds, signs and stores reports for one stack."""

    def __init__(self, assurance, runbooks, directory: Path | str, stack: str):
        self.assurance = assurance
        self.runbooks = runbooks
        self.directory = Path(directory)
        self.stack = stack
        self.directory.mkdir(parents=True, exist_ok=True)

    def _incident(self, incident_id: str):
        incident = self.assurance.store.get(incident_id)
        if incident is None:
            raise KeyError(incident_id)
        return incident

    def build(self, incident_id: str, *, signed_by: str | None = None) -> dict:
        incident = self._incident(incident_id)
        scope_name = None
        try:
            document = self.assurance.document()
            entity = next((item for item in document.entities
                           if item.id == incident.scope), None)
            scope_name = entity.name if entity is not None else None
        except Exception:  # noqa: BLE001 - a report does not depend on the inventory file
            scope_name = None
        report = build_report(incident, list(self.assurance.executor.proposals.values()),
                              self.runbooks, signed_by=signed_by, scope_name=scope_name)
        if signed_by:
            self.save(report)
            if report.get("runbook") and not report.get("learned_runbook"):
                self.runbooks.mark_used(report["runbook"]["id"])
        return report

    def save(self, report: dict) -> dict:
        incident_id = report["incident_id"]
        payload = json.dumps(report, indent=2, default=str)
        (self.directory / f"{incident_id}.json").write_text(payload, encoding="utf-8")
        (self.directory / f"{incident_id}.md").write_text(
            render_markdown(report), encoding="utf-8")
        return report

    def list(self) -> list[dict]:
        items = []
        for path in sorted(self.directory.glob("*.json"),
                           key=lambda item: item.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            items.append({"incident_id": data.get("incident_id"),
                          "scope": data.get("scope"), "fault_class": data.get("fault_class"),
                          "signed_by": (data.get("signed") or {}).get("by"),
                          "generated_at": data.get("generated_at"),
                          "digest": (data.get("integrity") or {}).get("digest"),
                          "runbook": (data.get("runbook") or {}).get("id")})
        return items

    def get(self, incident_id: str) -> dict | None:
        path = self.directory / f"{incident_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def markdown(self, incident_id: str) -> str | None:
        report = self.get(incident_id)
        return render_markdown(report) if report else None