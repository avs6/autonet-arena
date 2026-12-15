"""Identity, users and settings."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from anl4.api.security import identity, require
from anl4.config import OperatorSettings

router = APIRouter(prefix="/api")


def _rt(request: Request):
    return request.app.state.runtime


class UserRequest(BaseModel):
    name: str
    role: str
    partner_id: str | None = None


def _public(settings: OperatorSettings) -> dict:
    data = settings.model_dump(mode="json")
    data["model"]["api_key"] = "set" if settings.model.api_key else None
    return data


@router.get("/me")
def me(request: Request):
    return identity(request) or {"name": None, "role": "viewer"}


@router.get("/users")
def users(request: Request, user: dict = require("admin")):
    return _rt(request).users.list()


@router.post("/users")
def create_user(body: UserRequest, request: Request, user: dict = require("admin")):
    try:
        return _rt(request).users.create(body.name, body.role, body.partner_id)
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.get("/settings")
def settings(request: Request):
    return _public(_rt(request).settings)


@router.put("/settings")
def save(body: dict, request: Request, user: dict = require("admin")):
    runtime = _rt(request)
    current = runtime.settings.model_dump()
    model = {**current["model"], **(body.get("model") or {})}
    if model.get("api_key") in {"set", ""}:
        model["api_key"] = current["model"]["api_key"] if model.get("api_key") == "set" else None
    try:
        updated = OperatorSettings.model_validate({**current, **body, "model": model})
    except ValueError as error:
        raise HTTPException(422, str(error))
    runtime.save_settings(updated)
    return _public(updated)


@router.post("/settings/test-model")
def test_model(request: Request, user: dict = require("admin")):
    from anl4.harness.llm import chat_model
    try:
        reply = chat_model(_rt(request).settings.model, timeout=30).invoke("Reply with the single word: ready")
        return {"ok": True, "reply": str(reply.content)[:200]}
    except Exception as error:  # noqa: BLE001 - report the provider's error
        return {"ok": False, "error": f"{type(error).__name__}: {error}"[:400]}
