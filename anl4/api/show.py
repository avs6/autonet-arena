"""Audience and director API for the expo show app."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from anl4.api.security import operator_write

router = APIRouter(prefix="/api/show")


class StartRequest(BaseModel):
    storyline: str = Field(default="golden-path", min_length=1, max_length=40)
    mode: Literal["live", "replay"] = "live"
    recording_id: str | None = Field(default=None, max_length=40)
    rate: float = Field(default=1.0, ge=0.1, le=20.0)
    loop: bool = False


def _service(request: Request):
    service = getattr(request.app.state, "show", None)
    if service is None:
        raise HTTPException(503, "The show service is not configured")
    return service


@router.get("/state")
def show_state(request: Request):
    return _service(request).snapshot()


@router.get("/storylines")
def show_storylines(request: Request):
    return {"storylines": _service(request).catalog()}


@router.get("/recordings")
def show_recordings(request: Request):
    return _service(request).recordings()


@router.get("/recordings/{run_id}")
def show_recording(run_id: str, request: Request):
    record = _service(request).recording(run_id)
    if record is None:
        raise HTTPException(404, "Unknown recording")
    return record


@router.post("/start", dependencies=[Depends(operator_write)])
async def show_start(payload: StartRequest, request: Request):
    try:
        return await _service(request).start(
            payload.storyline, mode=payload.mode, recording_id=payload.recording_id,
            rate=payload.rate, loop=payload.loop)
    except KeyError as error:
        raise HTTPException(404, f"Unknown storyline: {payload.storyline}") from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.post("/stop", dependencies=[Depends(operator_write)])
async def show_stop(request: Request):
    return await _service(request).stop()


@router.post("/skip", dependencies=[Depends(operator_write)])
def show_skip(request: Request):
    return _service(request).skip()


@router.get("/health")
def show_health(request: Request):
    service = _service(request)
    return {"ok": True, "status": service.status, "mode": service.mode}