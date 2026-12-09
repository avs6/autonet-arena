"""Scorecard and export for the current lab incident."""

from datetime import datetime


def seconds(start, end):
    if not start or not end:
        return None
    return round(max(0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()), 1)


def scorecard(state):
    incident = state["incident"] or {}
    simulation = state["simulation"] or {}
    proposal = incident.get("repair", {})
    start = incident.get("started_at") or incident.get("first_failed_at") or simulation.get("injected_at")
    return {
        "detect": seconds(start, incident.get("opened_at")),
        "diagnose": seconds(incident.get("agent_started_at"), incident.get("agent_finished_at")),
        "approval": seconds(proposal.get("proposed_at"), proposal.get("decided_at")),
        "recover": seconds(start, incident.get("recovered_at")),
    }


def report_data(state):
    return {
        "simulation": state["simulation"],
        "incident": state["incident"],
        "scorecard_seconds": scorecard(state),
        "last_observation": state["observation"],
        "events": state["flow"],
    }


def brief(state):
    report = report_data(state)
    incident = report["incident"]
    impact = incident["initial_impact"]
    repair = incident.get("repair")
    elapsed = report["scorecard_seconds"]
    service = "Verified recovered" if incident.get("recovered_at") else "Recovery pending"
    timing = ", ".join(
        f"{label} {value:.1f} s" for label, value in elapsed.items() if value is not None
    ) or "Timing pending"
    action = "No automatic change proposed. Operator review or lab reset applies."
    if repair:
        action = f"{repair['prefix']} via {repair['next_hop']} on {repair['device']} · {repair['status']}"
        if repair.get("decided_at"):
            action += f" · operator decision at {repair['decided_at']}"
    return "\n".join([
        "# 5G service assurance · incident brief",
        "",
        f"- Scenario: {incident['scenario']}",
        f"- Opened: {incident['opened_at']}",
        f"- Subscriber impact at detection: {impact['affected']} of {impact['total']} "
        f"({', '.join(impact['affected_ues']) or 'none'}).",
        f"- Model: {incident['provider']} · {incident['model']}",
        f"- Service: {service}",
        f"- Timing: {timing}",
        "",
        "## Diagnosis",
        "",
        (incident.get("summary") or "The investigation is in progress.")[:1000].strip(),
        "",
        "## Change and verification",
        "",
        action,
        "",
        "The full JSON evidence export includes the timeline, probe results, and diagnostic outputs.",
        "",
    ])
