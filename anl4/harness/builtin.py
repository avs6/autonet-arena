"""Contract v1 wrapper around Deep Agents with a deterministic rules fallback."""

from anl4.harness.adapters.deepagents.adapter import _investigate
from anl4.harness.adapters.rules.adapter import RulesAdapter
from anl4.harness.contract.v1 import HarnessResult


class _UnavailableTools:
    def check_subscriber(self, subscriber):
        return {"status": "unavailable", "detail": "v1 evidence is in the envelope"}

    def check_edge_path(self):
        return {"status": "unavailable", "detail": "v1 evidence is in the envelope"}

    def check_ran(self):
        return {"status": "unavailable", "detail": "v1 evidence is in the envelope"}

    def observe_n3(self, subscriber):
        return {"status": "unavailable", "detail": "v1 evidence is in the envelope"}


def _lab(incident):
    primary = incident.symptoms[0].entity_id if incident.symptoms else "unknown"
    return {
        "ue_http": {"status": "failed" if incident.symptoms else "healthy",
                    "subscriber": primary},
        "subscriber": {"subscriber": primary, "registered": None, "session_active": None,
                       "requested_dnn": None, "provisioned_dnn": None},
        "impact": {"affected": incident.impact.ues_affected,
                   "total": incident.impact.ues_total_in_scope},
        "ran": {"gnb_running": None},
        "n6": {"route_present": None},
        "subscribers": [],
    }


class DeepAgentsV1Adapter:
    """Uses the model when settings are configured; otherwise the rules baseline."""

    name = "deepagents"

    def investigate(self, incident, tools, emit, settings=None, key=None):
        rules = RulesAdapter().investigate(incident, tools, emit)
        if settings is None:
            return rules
        try:
            diagnosis = _investigate(_lab(incident), settings, key, emit, _UnavailableTools())
        except Exception:  # noqa: BLE001 - a model failure falls back to the baseline
            return rules
        if diagnosis.get("status") == "diagnosed" and rules.findings:
            summary = diagnosis.get("summary") or rules.summary
            finding = rules.findings[0].model_copy(
                update={"summary": summary, "confidence": 0.7})
            return HarnessResult(status="diagnosed", findings=[finding],
                                 proposals=rules.proposals, summary=summary,
                                 evidence=incident.evidence)
        return rules