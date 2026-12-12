"""Incidents, proposals, autonomy and audit for the assurance core."""

from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from anl4.api.security import operator_write
from anl4.assurance.incidents import Symptom
from anl4.assurance.state import AssuranceState


router = APIRouter(prefix="/api/assurance")


class SymptomSpec(BaseModel):
    type: str = Field(min_length=1, max_length=80)
    entity_id: str = Field(min_length=1, max_length=100)
    detail: str = ""
    count: int = Field(default=1, ge=1)


class SymptomRequest(BaseModel):
    symptoms: list[SymptomSpec] = Field(min_length=1, max_length=100)


class ProposalRequest(BaseModel):
    action: str = Field(min_length=1, max_length=80)
    params: dict = Field(default_factory=dict)
    context: dict = Field(default_factory=dict)


class DecisionRequest(BaseModel):
    user: str = Field(min_length=1, max_length=100)
    reason: str = ""


class AutonomyRequest(BaseModel):
    default_level: int | None = Field(default=None, ge=0, le=5)
    levels: dict[str, int] | None = None
    kill_switch: bool | None = None
    two_person: bool | None = None


class KillSwitchRequest(BaseModel):
    engage: bool


class InjectRequest(BaseModel):
    fault: str = Field(min_length=1, max_length=80)
    target: str = Field(min_length=1, max_length=120)
    ttl_s: float | None = Field(default=None, gt=0, le=3600)


class CloseRequest(BaseModel):
    resolution: str = ""


class ChaosStartRequest(BaseModel):
    seed: int = 42
    mean_interval_s: float = Field(default=5.0, gt=0)
    ttl_s: float = Field(default=20.0, gt=0)
    max_concurrent: int = Field(default=2, ge=1, le=10)
    faults: list[str] = Field(default_factory=lambda: ["gnb-down"])
    targets: list[str] = Field(default_factory=list)
    once: bool = False


def _state(request: Request) -> AssuranceState:
    state = getattr(request.app.state, "assurance", None)
    if state is None:
        raise HTTPException(503, "The assurance service is not configured")
    return state


@router.get("/state")
def state_view(request: Request):
    state = _state(request)
    return {
        "incidents": [asdict(incident) for incident in state.store.list()],
        "proposals": [asdict(proposal) for proposal in state.executor.proposals.values()],
        "autonomy": {"default_level": state.policy.default_level,
                     "levels": state.policy.levels,
                     "kill_switch": state.policy.kill_switch,
                     "two_person": state.policy.two_person},
        "actions": state.catalog.names(),
        "chaos": {"running": state.chaos_running(),
                  "active": len(state.scheduler.active()),
                  "injections": [asdict(item) for item in state.scheduler.answer.all()]},
        "injections": state.injections(),
    }


@router.get("/incidents")
def list_incidents(request: Request):
    return [asdict(incident) for incident in _state(request).store.list()]


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: str, request: Request):
    incident = _state(request).store.get(incident_id)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    return asdict(incident)


@router.post("/incidents/{incident_id}/close", dependencies=[Depends(operator_write)])
def close_incident(incident_id: str, payload: CloseRequest, request: Request):
    state = _state(request)
    incident = state.store.close(incident_id, payload.resolution)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    state.save()
    return asdict(incident)


@router.post("/symptoms", dependencies=[Depends(operator_write)])
def add_symptoms(payload: SymptomRequest, request: Request):
    state = _state(request)
    symptoms = [Symptom(type=item.type, entity_id=item.entity_id, detail=item.detail,
                        count=item.count) for item in payload.symptoms]
    try:
        touched = state.observe(symptoms)
    except FileNotFoundError as error:
        raise HTTPException(409, str(error)) from error
    return [asdict(incident) for incident in touched]


@router.get("/proposals")
def list_proposals(request: Request):
    return [asdict(proposal) for proposal in _state(request).executor.proposals.values()]


@router.post("/incidents/{incident_id}/proposals", dependencies=[Depends(operator_write)])
def submit_proposal(incident_id: str, payload: ProposalRequest, request: Request):
    state = _state(request)
    if state.store.get(incident_id) is None:
        raise HTTPException(404, "Unknown incident")
    try:
        proposal = state.executor.submit(incident_id, payload.action, payload.params,
                                         policy=state.policy, context=payload.context)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    state.save()
    return asdict(proposal)


@router.post("/proposals/{proposal_id}/approve", dependencies=[Depends(operator_write)])
def approve_proposal(proposal_id: str, payload: DecisionRequest, request: Request):
    state = _state(request)
    if proposal_id not in state.executor.proposals:
        raise HTTPException(404, "Unknown proposal")
    try:
        result = asdict(state.executor.approve(proposal_id, payload.user, policy=state.policy))
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    state.save()
    return result


@router.post("/proposals/{proposal_id}/decline", dependencies=[Depends(operator_write)])
def decline_proposal(proposal_id: str, payload: DecisionRequest, request: Request):
    state = _state(request)
    if proposal_id not in state.executor.proposals:
        raise HTTPException(404, "Unknown proposal")
    result = asdict(state.executor.decline(proposal_id, payload.user, payload.reason))
    state.save()
    return result


@router.get("/audit")
def audit(request: Request):
    return _state(request).audit.all()


@router.put("/autonomy", dependencies=[Depends(operator_write)])
def update_autonomy(payload: AutonomyRequest, request: Request):
    state = _state(request)
    if payload.default_level is not None:
        state.policy.default_level = payload.default_level
    if payload.levels:
        for key, level in payload.levels.items():
            state.policy.set_level(key, level)
    if payload.kill_switch is not None:
        state.policy.kill_switch = payload.kill_switch
    if payload.two_person is not None:
        state.policy.two_person = payload.two_person
    state.save()
    return {"default_level": state.policy.default_level, "levels": state.policy.levels,
            "kill_switch": state.policy.kill_switch, "two_person": state.policy.two_person}


@router.post("/kill-switch", dependencies=[Depends(operator_write)])
def kill_switch(payload: KillSwitchRequest, request: Request):
    state = _state(request)
    if payload.engage:
        state.policy.kill()
    else:
        state.policy.restore()
    state.audit.record(actor="operator", action="kill-switch",
                       outcome="engaged" if payload.engage else "released")
    state.save()
    return {"kill_switch": state.policy.kill_switch}


@router.post("/chaos/start", dependencies=[Depends(operator_write)])
async def start_chaos(payload: ChaosStartRequest, request: Request):
    state = _state(request)
    try:
        return await state.start_chaos(
            seed=payload.seed, mean_interval_s=payload.mean_interval_s,
            ttl_s=payload.ttl_s, max_concurrent=payload.max_concurrent,
            faults=tuple(payload.faults), targets=payload.targets, once=payload.once)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/injections", dependencies=[Depends(operator_write)])
async def inject_fault(payload: InjectRequest, request: Request):
    try:
        result = await _state(request).inject(payload.fault, payload.target, payload.ttl_s)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    request.app.state.managed_sample_cache = None
    return result


@router.delete("/injections/{entry_id}", dependencies=[Depends(operator_write)])
async def clear_injection(entry_id: str, request: Request):
    result = await _state(request).clear_injection(entry_id)
    if result is None:
        raise HTTPException(404, "Unknown injection")
    request.app.state.managed_sample_cache = None
    return result


@router.delete("/injections", dependencies=[Depends(operator_write)])
async def clear_injections(request: Request):
    cleared = await _state(request).clear_injections()
    request.app.state.managed_sample_cache = None
    return {"cleared": cleared}


@router.get("/faults")
def list_faults():
    from anl4.faults.catalog import MANAGED_CATALOG
    return [{"id": key, "name": value[0], "target_kind": value[1]}
            for key, value in sorted(MANAGED_CATALOG.items())]


@router.post("/chaos/stop", dependencies=[Depends(operator_write)])
async def stop_chaos(request: Request):
    return await _state(request).stop_chaos()