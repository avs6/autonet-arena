"""Score an incident against the hidden answer key."""

from datetime import datetime


def _seconds(start: str | None, end: str | None) -> float | None:
    if not start or not end:
        return None
    try:
        return max(0.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds())
    except ValueError:
        return None


def score_incident(incident, injection, *, expected_action: str | None = None,
                   actions=None, now: str | None = None) -> dict:
    """Compare one incident with one answer-key injection.

    `incident` exposes opened_at, closed_at, scope, scope_ids and symptoms.
    `injection` exposes injected_at, cleared_at and target. `actions` is the
    list of action names proposed or executed for this incident.
    """
    first_symptom = min((symptom.first_seen for symptom in incident.symptoms),
                        default=incident.opened_at)
    scope_ids = set(getattr(incident, "scope_ids", []) or [])
    scope = getattr(incident, "scope", None)
    actions = list(actions or [])
    end = getattr(incident, "closed_at", None) or now
    return {
        "detect_s": _seconds(injection.injected_at, first_symptom),
        "diagnose_s": _seconds(injection.injected_at, getattr(incident, "diagnosed_at", None)),
        "rca_correct": bool(injection.target in scope_ids or scope == injection.target),
        "action_correct": (expected_action in actions) if expected_action else None,
        "mttr_s": _seconds(injection.injected_at, end),
        "false_positives": 0,
        "human_touches": 1 if getattr(incident, "approved_by", None) else 0,
    }