"""Harness contract v1, read-only tool gateway, MCP bridge and conformance."""

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json

from fastapi import APIRouter, Header, HTTPException, Request

from anl4.harness.conformance import adapter_for, available_adapters, run_conformance
from anl4.harness.contract.v1 import ToolEndpoint, ToolSpec, envelope_schemas
from anl4.harness.gateway import GatewayAuthError, Provider, ToolGateway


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


@router.get("/api/harness/adapters")
def adapters():
    return {"adapters": available_adapters()}


@router.post("/api/harness/conformance/{name}")
def conformance(name: str):
    try:
        adapter = adapter_for(name)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error
    return run_conformance(adapter)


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


@router.post("/api/harness/incidents/{incident_id}/token")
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