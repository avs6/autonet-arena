"""Local operator endpoints for managed core scenarios."""

import asyncio
import json
import logging
from copy import deepcopy
from uuid import uuid4

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from anl4.api.security import operator_write
from anl4.domain.models import Slug
from anl4.faults.scenarios import FaultScenario, OPERATIONS, read_library, resolve, run_scenario
from anl4.orchestrator.managed_core import ManagedCore, ROOT, load_design


router = APIRouter(prefix="/api/fault-scenarios")
WRITE = [Depends(operator_write)]
CUSTOM = ROOT / ".anl4-runtime" / "fault-scenarios"
RUNS = ROOT / ".anl4-runtime" / "fault-runs"
logger = logging.getLogger(__name__)


class RunRequest(BaseModel):
    id: Slug
    seed: int = Field(ge=0, le=2**31 - 1, default=42)
    site: Slug | None = None


class SaveRequest(BaseModel):
    yaml_text: str = Field(min_length=1, max_length=25000)


def library():
    shipped = read_library()
    saved = {}
    for file in sorted(CUSTOM.glob("*.yaml")):
        scenario = FaultScenario.model_validate(yaml.safe_load(file.read_bytes()))
        saved[scenario.id] = scenario
    return {**saved, **shipped}, set(shipped)


def setup(runtime):
    runtime.managed_scenario_task = None
    runtime.managed_scenario = {"status": "idle", "events": [], "result": None}


@router.get("")
def list_scenarios():
    scenarios, shipped = library()
    return {"scenarios": [{"id": item.id, "title": item.title, "group": item.group,
                           "template": item.id in shipped,
                           "yaml_text": yaml.safe_dump(item.model_dump(mode="json"), sort_keys=False)}
                          for item in scenarios.values()],
            "sites": [site["id"] for site in load_design()["sites"]], "operations": OPERATIONS}


@router.get("/status")
def status(request: Request):
    return request.app.state.managed_scenario


@router.get("/health")
def health():
    core = ManagedCore()
    try:
        return core.sample()
    finally:
        core.close()


@router.post("", dependencies=WRITE)
async def save(payload: SaveRequest):
    try:
        scenario = FaultScenario.model_validate(yaml.safe_load(payload.yaml_text))
        resolve(scenario, load_design(), 42)
    except (ValueError, yaml.YAMLError) as error:
        raise HTTPException(422, str(error)) from error
    if scenario.id in read_library():
        raise HTTPException(409, "Built-in scenarios are read-only. Duplicate with a new ID.")
    CUSTOM.mkdir(parents=True, exist_ok=True)
    path = CUSTOM / f"{scenario.id}.yaml"
    pending = path.with_suffix(".tmp")
    pending.write_text(yaml.safe_dump(scenario.model_dump(mode="json"), sort_keys=False), encoding="utf-8")
    pending.replace(path)
    return {"id": scenario.id}


def launch(runtime, status_name, work, description):
    task = runtime.managed_scenario_task
    if task and not task.done():
        raise HTTPException(409, "The managed lab already has an operation in progress")
    job = {"id": uuid4().hex, "status": status_name, "description": description, "events": [], "result": None}
    runtime.managed_scenario = job
    loop = asyncio.get_running_loop()

    async def run():
        def execute():
            core = ManagedCore()
            try:
                return work(core, lambda event: loop.call_soon_threadsafe(job["events"].append, event))
            finally:
                core.close()

        try:
            result = await asyncio.to_thread(execute)
            job.update(result=result, status="completed")
        except Exception as error:
            job.update(status="failed", error=str(error))
        if status_name == "running":
            try:
                await asyncio.to_thread(save_run, deepcopy(job))
            except OSError:
                logger.exception("Could not persist the fault run")

    runtime.managed_scenario_task = asyncio.create_task(run())
    return deepcopy(job)


def save_run(job):
    RUNS.mkdir(parents=True, exist_ok=True)
    destination = RUNS / f"{job['id']}.json"
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(job, indent=2), encoding="utf-8")
    temporary.replace(destination)


@router.post("/deploy", status_code=202, dependencies=WRITE)
async def deploy(request: Request):
    return launch(request.app.state, "deploying", lambda core, _: core.deploy(), "Deploy managed core")


@router.post("/run", status_code=202, dependencies=WRITE)
async def run(payload: RunRequest, request: Request):
    scenarios, _ = library()
    if payload.id not in scenarios:
        raise HTTPException(404, "Unknown fault scenario")
    scenario = scenarios[payload.id]
    try:
        resolve(scenario, load_design(), payload.seed, payload.site)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    return launch(request.app.state, "running",
                  lambda core, emit: run_scenario(core, scenario, payload.seed, payload.site, emit),
                  f"{scenario.title} · seed {payload.seed}")
