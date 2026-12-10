"""Operator endpoints for real dev-small Docker reconciliation."""

import asyncio
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from anl4.api.inventory import etag, revision_header, translate
from anl4.api.security import local_write
from anl4.domain.store import InventoryConflict
from anl4.orchestrator.expansion import expand, remove_expansion
from anl4.orchestrator.reconcile import collect, managed, reconcile
from anl4.domain.models import GNodeB
from anl4.orchestrator.docker_driver import DockerDriver


logger = logging.getLogger(__name__)
router = APIRouter()


class ExpansionRequest(BaseModel):
    gnb_id: str = Field(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$", max_length=60)
    ue_count: int = Field(ge=1, le=100)


class ManagedFaultRequest(BaseModel):
    action: str = Field(pattern=r"^(stop|restore)$")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _active(runtime):
    return runtime.deployment_task is not None and not runtime.deployment_task.done()


async def _run(runtime, reason: str):
    async with runtime.deployment_lock:
        job = runtime.deployment_job
        job.update(status="running", started_at=_now())
        try:
            result = await asyncio.to_thread(reconcile, runtime.inventory)
        except Exception as error:
            logger.exception("Deployment reconciliation failed")
            job.update(status="failed", error=str(error)[-700:], finished_at=_now())
        else:
            try:
                runtime.deployment_actual = await asyncio.to_thread(collect, runtime.inventory)
            except Exception:
                logger.exception("Could not refresh deployment status after reconciliation")
            job.update(status=result["status"], result=result,
                       error="; ".join(f"{key}: {reason}" for key, reason in result["failures"].items()) or None,
                       finished_at=_now())


def _schedule(runtime, reason: str):
    runtime.deployment_job = {"status": "queued", "reason": reason, "queued_at": _now()}
    runtime.deployment_task = asyncio.create_task(_run(runtime, reason))
    return runtime.deployment_job


async def resume_after_start(runtime):
    """Retry convergence after an API/host restart once the shared core is ready."""
    await asyncio.sleep(5)
    while True:
        document = await asyncio.to_thread(runtime.inventory.document)
        if not any(isinstance(entity, GNodeB) and managed(entity) for entity in document.entities):
            return
        if _active(runtime):
            await runtime.deployment_task
        else:
            _schedule(runtime, "startup recovery")
            await runtime.deployment_task
        if runtime.deployment_job["status"] == "ready":
            return
        await asyncio.sleep(10)


@router.get("/api/deployments")
async def deployment_status(request: Request):
    runtime = request.app.state
    return {"job": runtime.deployment_job,
            "actual": runtime.deployment_actual or {"status": "sampling"}}


@router.get("/api/deployments/telemetry")
async def deployment_telemetry(request: Request, history: int = 1):
    if not 1 <= history <= 120:
        raise HTTPException(422, "history must be between 1 and 120")
    samples = list(request.app.state.deployment_telemetry)[-history:]
    return {"samples": samples, "interval_seconds": 10}


@router.get("/api/telemetry/events")
async def telemetry_events(request: Request, limit: int = 100):
    if not 1 <= limit <= 1000:
        raise HTTPException(422, "limit must be between 1 and 1000")
    events = list(request.app.state.telemetry_bus.memory.events)[-limit:]
    return {"events": [event.model_dump(mode="json") for event in events]}


@router.get("/api/incidents/managed")
async def managed_incidents(request: Request):
    return {"incidents": request.app.state.managed_tracker.list()}


def _apply_managed_fault(gnb_id: str, action: str):
    driver = DockerDriver()
    try:
        container = driver.managed_containers().get(gnb_id)
        if container is None or container.labels.get("anl4.role") != "gnb":
            raise ValueError(f"Unknown managed gNodeB: {gnb_id}")
        container.reload()
        if action == "stop" and container.status == "running":
            container.stop(timeout=5)
        elif action == "restore" and container.status != "running":
            container.start()
        return {"gnb_id": gnb_id, "action": action, "container_status":
                "exited" if action == "stop" else "running"}
    finally:
        driver.close()


@router.post("/api/deployments/faults/{gnb_id}", dependencies=[Depends(local_write)])
async def managed_gnb_fault(gnb_id: str, payload: ManagedFaultRequest, request: Request):
    runtime = request.app.state
    if _active(runtime):
        raise HTTPException(409, "A deployment job is running")
    try:
        entity = await asyncio.to_thread(runtime.inventory.get, gnb_id)
        if entity["entity"].get("kind") != "gnb" or entity["entity"].get("labels", {}).get("anl4.managed") != "true":
            raise ValueError(f"Unknown managed gNodeB: {gnb_id}")
        return await asyncio.to_thread(_apply_managed_fault, gnb_id, payload.action)
    except Exception as error:
        if isinstance(error, ValueError):
            raise HTTPException(404, str(error)) from error
        raise


@router.post("/api/deployments/reconcile", status_code=202, dependencies=[Depends(local_write)])
async def start_reconcile(request: Request):
    runtime = request.app.state
    if _active(runtime):
        raise HTTPException(409, "A deployment job is already running.")
    return _schedule(runtime, "operator reconcile")


@router.post("/api/deployments/expansions", status_code=202, dependencies=[Depends(local_write)])
async def add_expansion(payload: ExpansionRequest, request: Request, response: Response,
                        expected: int = Depends(revision_header)):
    runtime = request.app.state
    if _active(runtime):
        raise HTTPException(409, "A deployment job is already running.")
    try:
        document = await asyncio.to_thread(runtime.inventory.document)
        desired = expand(document, payload.gnb_id, payload.ue_count)
        revision = await asyncio.to_thread(runtime.inventory.replace, desired, expected)
    except (InventoryConflict, ValueError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "gnb_id": payload.gnb_id, "ue_count": payload.ue_count,
            "job": _schedule(runtime, f"add {payload.gnb_id}")}


@router.delete("/api/deployments/expansions/{gnb_id}", status_code=202,
               dependencies=[Depends(local_write)])
async def delete_expansion(gnb_id: str, request: Request, response: Response,
                           expected: int = Depends(revision_header)):
    runtime = request.app.state
    if _active(runtime):
        raise HTTPException(409, "A deployment job is already running.")
    try:
        document = await asyncio.to_thread(runtime.inventory.document)
        desired = remove_expansion(document, gnb_id)
        revision = await asyncio.to_thread(runtime.inventory.replace, desired, expected)
    except (InventoryConflict, ValueError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "removed": gnb_id,
            "job": _schedule(runtime, f"remove {gnb_id}")}
