"""Topology specs, plans, deployment jobs and revisions."""

from __future__ import annotations

import yaml
from fastapi import APIRouter, HTTPException, Request

from anl4.api.security import require
from anl4.config import CONFIG
from anl4.lab.deployer import Lab
from anl4.topology.generator import expand, load_spec
from anl4.topology.models import TopologySpec
from anl4.topology.store import entity_diff

router = APIRouter(prefix="/api")


def _rt(request: Request):
    return request.app.state.runtime


@router.get("/topology")
def current(request: Request):
    topology = _rt(request).topology()
    return topology.model_dump(mode="json") if topology else None


@router.get("/topology/specs")
def specs():
    return sorted(path.stem for path in CONFIG.topologies_dir.glob("*.yaml"))


@router.get("/topology/specs/{name}")
def spec(name: str):
    try:
        loaded = load_spec(name)
    except FileNotFoundError:
        raise HTTPException(404, f"No topology spec {name}")
    return {"spec": loaded.model_dump(mode="json"), "yaml": (CONFIG.topologies_dir / f"{name}.yaml").read_text()}


@router.get("/topology/revisions")
def revisions(request: Request):
    return _rt(request).topologies.revisions()


def _validate(spec: TopologySpec):
    try:
        return expand(spec)
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.post("/topology/plan")
def plan(spec: TopologySpec, request: Request, user: dict = require("operator")):
    topology = _validate(spec)
    with Lab() as lab:
        containers = lab.plan(topology)
    return {"entities": entity_diff(_rt(request).topology(), topology), "containers": containers,
            "counts": {kind: len(topology.of_kind(kind)) for kind in ("cran", "gnb", "ue_block", "nf", "upf")},
            "ues": sum(block.attrs["count"] for block in topology.of_kind("ue_block"))}


@router.post("/topology/apply")
def apply(spec: TopologySpec, request: Request, user: dict = require("operator")):
    _validate(spec)
    try:
        return _rt(request).apply_spec(spec)
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.post("/topology/parse")
def parse(body: dict, user: dict = require("viewer")):
    try:
        return TopologySpec.model_validate(yaml.safe_load(body.get("yaml", ""))).model_dump(mode="json")
    except Exception as error:  # noqa: BLE001 - report the parse problem
        raise HTTPException(422, str(error))


@router.post("/lab/down")
def down(request: Request, user: dict = require("admin")):
    try:
        return _rt(request).tear_down()
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.get("/job")
def job(request: Request):
    return _rt(request).job
