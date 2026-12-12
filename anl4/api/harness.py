"""Harness contract v1, read-only tool gateway, MCP bridge and conformance."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from anl4.api.security import operator_write
from anl4.harness.conformance import adapter_for, available_adapters, run_conformance
from anl4.harness.contract.v1 import ToolEndpoint, ToolSpec, envelope_schemas
from anl4.harness.gateway import GatewayAuthError, Provider, ToolGateway
from anl4.harness.registry import HarnessRegistry
from anl4.harness.replay import run_replay
from anl4.harness.runs import RunStore


router = APIRouter()


def _gateway(request: Request) -> ToolGateway:
    gateway = getattr(request.app.state, "harness_gateway", None)
    if gateway is None:
        raise HTTPException(503, "The harness gateway is not configured")
    return gateway


def _token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "A per-incident bearer token is required")
    return authorization.split(" ", 1)[1].strip()


@router.get("/api/harness/contract")
def contract():
    return envelope_schemas()


def _registry(request: Request) -> HarnessRegistry:
    registry = getattr(request.app.state, "harness_registry", None)
    if registry is None:
        raise HTTPException(503, "The harness registry is not configured")
    return registry


class HarnessRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["in-process", "remote"]
    endpoint: str | None = None
    api_key_env: str | None = None
    description: str = ""
    settings_schema: dict = Field(default_factory=dict)
    owner: str | None = None


class ReplayRequest(BaseModel):
    incident_id: str
    harnesses: list[str] = Field(default_factory=list)


@router.get("/api/harness/adapters")
def adapters(request: Request):
    registry = getattr(request.app.state, "harness_registry", None)
    if registry is None:
        return {"adapters": available_adapters()}
    return {"adapters": [entry["name"] for entry in registry.list()]}


@router.post("/api/harness/conformance/{name}")
def conformance(name: str, request: Request):
    registry = getattr(request.app.state, "harness_registry", None)
    try:
        if registry is not None:
            return registry.conformance(name)
        return run_conformance(adapter_for(name))
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.get("/api/harnesses")
def list_harnesses(request: Request):
    return _registry(request).list()


@router.post("/api/harnesses", status_code=201, dependencies=[Depends(operator_write)])
def register_harness(payload: HarnessRequest, request: Request):
    try:
        return _registry(request).register(
            payload.name, payload.kind, endpoint=payload.endpoint,
            api_key_env=payload.api_key_env, description=payload.description,
            settings_schema=payload.settings_schema, owner=payload.owner)
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.delete("/api/harnesses/{name}", status_code=204)
def remove_harness(name: str, request: Request):
    try:
        if not _registry(request).remove(name):
            raise HTTPException(404, "Unknown harness")
    except ValueError as error:
        raise HTTPException(409, str(error)) from error


@router.post("/api/harnesses/{name}/conformance")
def harness_conformance(name: str, request: Request):
    try:
        return _registry(request).conformance(name)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/api/harness/replay", dependencies=[Depends(operator_write)])
def replay(payload: ReplayRequest, request: Request):
    registry = _registry(request)
    gateway = _gateway(request)
    runs = getattr(request.app.state, "harness_runs", None)
    assurance = getattr(request.app.state, "assurance", None)
    if runs is None or assurance is None:
        raise HTTPException(503, "The run ledger or assurance service is missing")
    incident = assurance.store.get(payload.incident_id)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    harnesses = payload.harnesses or [entry["name"] for entry in registry.list()
                                      if entry.get("enabled", True)]
    try:
        return run_replay(registry, gateway, incident, harnesses,
                          base_url=str(request.base_url).rstrip("/"), runs=runs)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get("/api/harness/runs")
def harness_runs(request: Request):
    runs = getattr(request.app.state, "harness_runs", None)
    if runs is None:
        raise HTTPException(503, "The run ledger is not configured")
    return runs.list()


@router.get("/api/harness/tools")
def list_tools(request: Request):
    return _gateway(request).tools()


@router.post("/api/tools/{tool}")
def call_tool(tool: str, payload: dict, request: Request,
              authorization: str | None = Header(default=None)):
    try:
        return _gateway(request).call(_token(authorization), tool, payload)
    except GatewayAuthError as error:
        raise HTTPException(401, str(error)) from error


@router.post("/api/harness/incidents/{incident_id}/token",
             dependencies=[Depends(operator_write)])
def issue_token(incident_id: str, request: Request):
    assurance = getattr(request.app.state, "assurance", None)
    if assurance is None:
        raise HTTPException(503, "The assurance service is not configured")
    incident = assurance.store.get(incident_id)
    if incident is None:
        raise HTTPException(404, "Unknown incident")
    scope = incident.scope_ids or [incident.scope]
    gateway = _gateway(request)
    token = gateway.issue(incident_id, scope, max_calls=25, ttl_s=240)
    base = str(request.base_url).rstrip("/")
    return ToolEndpoint(
        url=f"{base}/mcp", http_fallback_url=f"{base}/api/tools", token=token,
        expires_at=(datetime.now(timezone.utc) + timedelta(seconds=240)).isoformat())


@router.post("/mcp")
async def mcp(request: Request, authorization: str | None = Header(default=None)):
    request_id = None
    try:
        body = await request.json()
        request_id = body.get("id")
        method = body.get("method")
        token = _token(authorization)
        gateway = _gateway(request)
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "autonet-arena", "version": "1.0"},
            }
        elif method in {"notifications/initialized", "notifications/cancelled"}:
            return {"jsonrpc": "2.0", "id": request_id, "result": {}}
        elif method == "tools/list":
            result = {"tools": [tool.model_dump() for tool in gateway.tools()]}
        elif method == "tools/call":
            params = body.get("params") or {}
            outcome = gateway.call(token, params.get("name", ""),
                                   params.get("arguments") or {})
            result = {"content": [{"type": "text",
                                   "text": json.dumps(outcome.model_dump())}]}
        else:
            return {"jsonrpc": "2.0", "id": request_id,
                    "error": {"code": -32601, "message": "Unknown method"}}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    except GatewayAuthError as error:
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32001, "message": str(error)}}
    except HTTPException as error:
        return {"jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32001, "message": error.detail}}


def setup_harness(runtime):
    runtime.harness_registry = HarnessRegistry()
    runtime.harness_runs = RunStore()

    def managed_document():
        assurance = getattr(runtime, "assurance", None)
        if assurance is not None:
            try:
                return assurance.document()
            except FileNotFoundError:
                pass
        return runtime.inventory.document()

    def list_resources(params):
        document = managed_document()
        kind = params.get("kind")
        return [{"id": entity.id, "name": entity.name, "kind": entity.kind}
                for entity in document.entities
                if not kind or entity.kind == kind][:200]

    def get_resource(params):
        entity_id = params.get("id")
        document = managed_document()
        entity = next((item for item in document.entities if item.id == entity_id), None)
        if entity is None:
            raise KeyError(entity_id)
        return {"id": entity.id, "name": entity.name, "kind": entity.kind,
                "labels": entity.labels, "placement": entity.placement.model_dump(),
                "deployment": entity.deployment.model_dump()}

    def get_incident(params):
        incident_id = params.get("incident_id") or params.get("id")
        incident = runtime.assurance.store.get(incident_id)
        if incident is None:
            raise KeyError(incident_id)
        return asdict(incident)

    def check_probe(params):
        entity_id = params.get("id")
        sample = runtime.deployment_telemetry[-1] if runtime.deployment_telemetry else {}
        for block in sample.get("ue_blocks", {}).values():
            if block.get("gnb_id") == entity_id:
                return {"gnb_id": entity_id,
                        "probes": block.get("probe", {}).get("probes", [])}
        raise KeyError(entity_id)

    providers = {
        "list_resources": Provider(
            ToolSpec(name="list_resources", description="List inventory entities",
                     input_schema={"type": "object", "properties": {
                         "kind": {"type": "string"}}}),
            list_resources),
        "get_resource": Provider(
            ToolSpec(name="get_resource", description="Read one inventory entity",
                     input_schema={"type": "object", "required": ["id"],
                                   "properties": {"id": {"type": "string"}}}),
            get_resource),
        "get_incident": Provider(
            ToolSpec(name="get_incident", description="Read one incident",
                     input_schema={"type": "object", "required": ["incident_id"],
                                   "properties": {"incident_id": {"type": "string"}}}),
            get_incident),
        "check_probe": Provider(
            ToolSpec(name="check_probe", description="Read the latest probes for a gNodeB",
                     input_schema={"type": "object", "required": ["id"],
                                   "properties": {"id": {"type": "string"}}}),
            check_probe),
    }
    runtime.harness_gateway = ToolGateway(providers)