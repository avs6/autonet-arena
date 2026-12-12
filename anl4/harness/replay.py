"""Run several harnesses on one incident and compare their results."""

from datetime import datetime, timedelta, timezone
import time

from anl4.harness.contract.v1 import (
    Budget, HarnessResult, Impact, IncidentEnvelope, PolicyHint, Scope, Symptom,
    ToolEndpoint,
)
from anl4.harness.gateway import GatewayClient


def envelope_for(incident, base_url: str, token: str) -> IncidentEnvelope:
    opened = datetime.fromisoformat(incident.opened_at)
    scope_ids = incident.scope_ids or [incident.scope]
    return IncidentEnvelope(
        incident_id=incident.id,
        opened_at=incident.opened_at,
        deadline=(opened + timedelta(minutes=3)).isoformat(),
        symptoms=[
            Symptom(symptom_id=getattr(symptom, "symptom_id", None) or f"sym-{index}",
                    type=symptom.type, entity_id=symptom.entity_id,
                    first_seen=symptom.first_seen, count=symptom.count,
                    detail=symptom.detail)
            for index, symptom in enumerate(incident.symptoms)
        ],
        scope=Scope(entity_ids=scope_ids),
        impact=Impact(ues_affected=len(incident.symptoms), ues_total_in_scope=0,
                      sites_affected=1),
        evidence=[],
        tool_endpoint=ToolEndpoint(
            url=f"{base_url}/mcp", http_fallback_url=f"{base_url}/api/tools",
            token=token,
            expires_at=(datetime.now(timezone.utc) + timedelta(seconds=240)).isoformat()),
        budget=Budget(wall_seconds=180, max_tool_calls=25),
        policy_hint=PolicyHint(
            proposable_actions=["restart_gnb", "restore_route", "restart_nf"],
            max_proposals=2),
    )


def run_replay(registry, gateway, incident, harness_names, *, base_url: str,
               runs=None, partner_id: str | None = None) -> dict:
    results = []
    for name in harness_names:
        adapter = registry.adapter(name)
        scope = incident.scope_ids or [incident.scope]
        token = gateway.issue(incident.id, scope, max_calls=25, ttl_s=240)
        envelope = envelope_for(incident, base_url, token)
        events: list[dict] = []
        start = time.monotonic()
        try:
            result = adapter.investigate(
                envelope, GatewayClient(gateway, token),
                lambda event_type, data: events.append({"type": event_type, "data": data}))
            result = HarnessResult.model_validate(result)
            error = None
        except Exception as exc:  # noqa: BLE001 - a crashing harness is a failed run
            result = HarnessResult(status="failed",
                                   summary=f"{type(exc).__name__}: {exc}")
            error = str(exc)
        latency = int((time.monotonic() - start) * 1000)
        run = None
        if runs is not None:
            run = runs.record(
                harness=name, incident_id=incident.id, status=result.status,
                partner_id=partner_id, latency_ms=latency,
                findings=[finding.model_dump() for finding in result.findings],
                proposals=[proposal.model_dump() for proposal in result.proposals],
                summary=result.summary, error=error)
        results.append({
            "harness": name,
            "status": result.status,
            "findings": [finding.model_dump() for finding in result.findings],
            "proposals": [proposal.model_dump() for proposal in result.proposals],
            "summary": result.summary,
            "latency_ms": latency,
            "events": events,
            "run_id": run["id"] if run else None,
        })
        gateway.revoke(token)
    actions = {tuple(sorted(proposal["action"] for proposal in result["proposals"]))
               for result in results}
    return {
        "incident_id": incident.id,
        "results": results,
        "comparison": {
            "statuses": sorted({result["status"] for result in results}),
            "agreement": len(actions) == 1,
            "latency_ms": {result["harness"]: result["latency_ms"] for result in results},
        },
    }