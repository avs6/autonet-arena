"""Lab mode: inject and clear faults, run chaos and scenarios, read run reports.

The answer key (which fault, where) lives here only. Reports are available once a run ends.
"""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from anl4.api.security import require
from anl4.config import ROOT
from anl4.faults.catalog import CATALOG, LAYERS
from anl4.faults.mechanisms import valid_targets
from anl4.scoring.score import markdown

router = APIRouter(prefix="/api/lab")


def _rt(request: Request):
    runtime = request.app.state.runtime
    if not runtime.settings.lab_mode:
        raise HTTPException(403, "Lab mode is off. An admin can turn it on in Settings.")
    return runtime


class InjectRequest(BaseModel):
    fault: str
    target: str
    ttl_s: float = 300


class ChaosRequest(BaseModel):
    seed: int = 42
    duration_s: float = 600
    mean_interval_s: float = 90
    faults: list[str] | None = None
    ttl_s: float = 120


class MatchRequest(BaseModel):
    """The same faults for every harness: a scenario by name, or seeded random faults one at a time."""
    harnesses: list[str] = Field(min_length=1)
    scenario: str | None = None
    seed: int = 42
    count: int = Field(5, ge=1, le=len(CATALOG))


@router.get("/catalog")
def catalog(request: Request):
    runtime = _rt(request)
    topology = runtime.topology()
    return {"layers": LAYERS,
            "faults": [{**asdict(spec), "targets": valid_targets(topology, spec.id) if topology else []}
                       for spec in CATALOG.values()]}


@router.get("/runs")
def runs(request: Request):
    return [asdict(run) for run in _rt(request).faults.list_runs()[:50]]


@router.post("/inject")
def inject(body: InjectRequest, request: Request, user: dict = require("operator")):
    try:
        return asdict(_rt(request).faults.inject(body.fault, body.target, body.ttl_s))
    except (ValueError, RuntimeError) as error:
        raise HTTPException(409, str(error))


@router.post("/clear/{injection_id}")
def clear(injection_id: str, request: Request, user: dict = require("operator")):
    injection = _rt(request).faults.clear(injection_id)
    if injection is None:
        raise HTTPException(404, "No such injection")
    return asdict(injection)


@router.post("/clear-all")
def clear_all(request: Request, user: dict = require("operator")):
    return {"cleared": _rt(request).faults.clear_all()}


@router.get("/scenarios")
def scenarios():
    return sorted(path.stem for path in (ROOT / "scenarios").glob("*.yaml"))


@router.post("/chaos")
def chaos(body: ChaosRequest, request: Request, user: dict = require("operator")):
    try:
        return asdict(_rt(request).faults.start_chaos(**body.model_dump()))
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/scenario/{name}")
def scenario(name: str, request: Request, user: dict = require("operator")):
    try:
        return asdict(_rt(request).faults.start_scenario(name))
    except (ValueError, FileNotFoundError) as error:
        raise HTTPException(409, str(error))


@router.get("/leaderboard")
def leaderboard(request: Request):
    """Harnesses ranked on the same faults, one table per program, newest first."""
    return _rt(request).leaderboard()


@router.post("/match")
def match(body: MatchRequest, request: Request, user: dict = require("operator")):
    """Run one program once per harness, each harness working alone, then rank them."""
    if body.scenario and body.scenario not in scenarios():
        raise HTTPException(404, "No such scenario")
    program = {"scenario": body.scenario} if body.scenario else {"seed": body.seed, "count": body.count}
    try:
        return _rt(request).start_match(list(dict.fromkeys(body.harnesses)), **program)
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/match/stop")
def stop_match(request: Request, user: dict = require("operator")):
    return _rt(request).faults.stop_match()


@router.post("/runs/{run_id}/end")
def end(run_id: str, request: Request, user: dict = require("operator")):
    runtime = _rt(request)
    if run_id not in runtime.faults.runs:
        raise HTTPException(404, "No such run")
    return asdict(runtime.faults.end_run(run_id))


@router.get("/trends")
def trends(request: Request, days: int = Query(30, ge=1, le=365)):
    """Time to diagnose, time to fix and diagnosis accuracy for every scored fault, oldest first."""
    return _rt(request).trends(days)


@router.get("/runs/{run_id}/report")
def report(run_id: str, request: Request, format: str = "json"):
    runtime = _rt(request)
    run = runtime.faults.runs.get(run_id)
    if run is None:
        raise HTTPException(404, "No such run")
    if run.ended_at is None:
        raise HTTPException(409, "The report is available when the run ends.")
    result = runtime.report(run_id)
    return {"markdown": markdown(result)} if format == "markdown" else result
