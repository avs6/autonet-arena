"""User creation, bearer authentication and the partner runs view."""

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from anl4.api.security import admin_write
from anl4.auth.store import UserStore
from anl4.harness.replay import run_replay


router = APIRouter()


class UserRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    role: Literal["admin", "operator", "partner", "viewer"]
    partner_id: str | None = Field(default=None, max_length=80)


class PartnerReplayRequest(BaseModel):
    incident_id: str
    harnesses: list[str] = Field(default_factory=list)


def setup_auth(runtime):
    runtime.users = UserStore()


def _users(request: Request):
    users = getattr(request.app.state, "users", None)
    if users is None:
        raise HTTPException(503, "User storage is not configured")
    return users


def _user(request: Request, authorization: str | None):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "A bearer token is required")
    user = _users(request).authenticate(authorization.split(" ", 1)[1].strip())
    if user is None:
        raise HTTPException(401, "Unknown bearer token")
    return user


@router.post("/api/auth/users", dependencies=[Depends(admin_write)])
def create_user(payload: UserRequest, request: Request):
    try:
        return _users(request).create(payload.name, payload.role, payload.partner_id)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/api/auth/whoami")
def whoami(request: Request, authorization: str | None = Header(default=None)):
    return _user(request, authorization)


@router.get("/api/partner/harnesses")
def partner_harnesses(request: Request, authorization: str | None = Header(default=None)):
    user = _user(request, authorization)
    owner = user.get("partner_id") if user["role"] == "partner" else None
    registry = getattr(request.app.state, "harness_registry", None)
    if registry is None:
        raise HTTPException(503, "Harness registry is not configured")
    return registry.list(owner)


@router.get("/api/partner/runs")
def partner_runs(request: Request, authorization: str | None = Header(default=None)):
    user = _user(request, authorization)
    runs = getattr(request.app.state, "harness_runs", None)
    if runs is None:
        raise HTTPException(503, "Run ledger is not configured")
    partner_id = user.get("partner_id") if user["role"] == "partner" else None
    return runs.list(partner_id)


@router.post("/api/partner/replay")
def partner_replay(payload: PartnerReplayRequest, request: Request,
                   authorization: str | None = Header(default=None)):
    user = _user(request, authorization)
    registry = getattr(request.app.state, "harness_registry", None)
    gateway = getattr(request.app.state, "harness_gateway", None)
    runs = getattr(request.app.state, "harness_runs", None)
    assurance = getattr(request.app.state, "assurance", None)
    if None in (registry, gateway, runs, assurance):
        raise HTTPException(503, "The harness services are not configured")
    partner_id = user.get("partner_id") if user["role"] == "partner" else None
    allowed = {entry["name"] for entry in registry.list(partner_id)}
    harnesses = payload.harnesses or sorted(allowed)
    if any(name not in allowed for name in harnesses):
        raise HTTPException(403, "A harness is not available to this partner")
    incident = assurance.store.get(payload.incident_id)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    return run_replay(registry, gateway, incident, harnesses,
                      base_url=str(request.base_url).rstrip("/"),
                      runs=runs, partner_id=partner_id)