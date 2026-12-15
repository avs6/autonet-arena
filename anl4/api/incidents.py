"""Incidents, proposals, approvals and the autonomy policy."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from anl4.api.security import require
from anl4.incidents.report import incident_report

router = APIRouter(prefix="/api")


def _rt(request: Request):
    return request.app.state.runtime


class DeclineRequest(BaseModel):
    reason: str = ""


class InvestigateRequest(BaseModel):
    harness: str = "rules"
    propose: bool = False


class PolicyRequest(BaseModel):
    level: int | None = None
    kill_switch: bool | None = None
    two_person: bool | None = None


@router.get("/incidents")
def incidents(request: Request):
    return [asdict(item) for item in _rt(request).incidents.list()[:200]]


@router.get("/incidents/{incident_id}")
def incident(incident_id: str, request: Request):
    runtime = _rt(request)
    item = runtime.incidents.get(incident_id)
    if item is None:
        raise HTTPException(404, "No such incident")
    return {**asdict(item),
            "proposal_details": [asdict(runtime.executor.proposals[pid]) for pid in item.proposals
                                 if pid in runtime.executor.proposals],
            "harness_runs": [run for run in runtime.harness_runs if run["incident_id"] == incident_id]}


@router.get("/incidents/{incident_id}/ladder")
def ladder(incident_id: str, request: Request):
    """The signalling messages around the incident, from the network functions' logs."""
    runtime = _rt(request)
    item = runtime.incidents.get(incident_id)
    if item is None:
        raise HTTPException(404, "No such incident")
    return runtime.ladder(item)


@router.get("/incidents/{incident_id}/report")
def report(incident_id: str, request: Request):
    """The root-cause report of a finished incident, as Markdown."""
    item = incident(incident_id, request)
    if item["status"] == "open":
        raise HTTPException(409, "The report is available when the incident is resolved.")
    return {"markdown": incident_report(item, item["proposal_details"], item["harness_runs"], _rt(request).topology())}


@router.post("/incidents/{incident_id}/close")
def close(incident_id: str, request: Request, user: dict = require("operator")):
    runtime = _rt(request)
    item = runtime.incidents.close(incident_id, f"closed by {user['name']}")
    if item is None:
        raise HTTPException(404, "No such incident")
    runtime.touch()
    return asdict(item)


@router.post("/incidents/{incident_id}/investigate")
def investigate(incident_id: str, body: InvestigateRequest, request: Request, user: dict = require("operator")):
    runtime = _rt(request)
    if runtime.incidents.get(incident_id) is None:
        raise HTTPException(404, "No such incident")
    if body.harness not in runtime.registry.names():
        raise HTTPException(404, f"No harness {body.harness}")
    import threading
    threading.Thread(target=runtime.run_harness, args=(incident_id, body.harness, body.propose), daemon=True).start()
    return {"started": body.harness}


@router.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: str, request: Request, user: dict = require("operator")):
    try:
        return asdict(_rt(request).executor.approve(proposal_id, user["name"]))
    except KeyError:
        raise HTTPException(404, "No such proposal")
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/proposals/{proposal_id}/decline")
def decline(proposal_id: str, body: DeclineRequest, request: Request, user: dict = require("operator")):
    try:
        return asdict(_rt(request).executor.decline(proposal_id, user["name"], body.reason))
    except KeyError:
        raise HTTPException(404, "No such proposal")


@router.get("/audit")
def audit(request: Request):
    return _rt(request).executor.audit[-300:]


@router.post("/policy")
def policy(body: PolicyRequest, request: Request, user: dict = require("operator")):
    runtime = _rt(request)
    if body.kill_switch is not None:
        runtime.policy.kill_switch = body.kill_switch  # any operator may stop automation
    if body.level is not None or body.two_person is not None:
        if user["role"] != "admin":
            raise HTTPException(403, "Changing autonomy needs the admin role.")
        settings = runtime.settings.model_copy(update={
            key: value for key, value in {"autonomy_level": body.level, "two_person": body.two_person}.items()
            if value is not None})
        runtime.save_settings(settings)
    runtime.executor.record(user["name"], "policy", **body.model_dump(exclude_none=True))
    runtime.touch()
    return {"level": runtime.policy.level, "kill_switch": runtime.policy.kill_switch,
            "two_person": runtime.policy.two_person}
