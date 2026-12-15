"""Harnesses, their tool surface (HTTP and MCP), and conformance."""

from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from anl4.api.security import require
from anl4.harness.conformance import run_conformance
from anl4.harness.contract.v1 import envelope_schemas
from anl4.harness.gateway import GatewayAuthError

router = APIRouter()


def _rt(request: Request):
    return request.app.state.runtime


class RegisterRequest(BaseModel):
    name: str
    endpoint: str
    description: str = ""
    api_key: str | None = None


@router.get("/api/harnesses")
def harnesses(request: Request):
    return _rt(request).registry.list()


@router.get("/api/harness-runs")
def harness_runs(request: Request, incident_id: str | None = None):
    runs = _rt(request).harness_runs
    return [run for run in runs if incident_id is None or run["incident_id"] == incident_id][-200:]


@router.get("/api/contract")
def contract():
    return envelope_schemas()


@router.post("/api/harnesses")
def register(body: RegisterRequest, request: Request, user: dict = require("admin")):
    try:
        return _rt(request).registry.register(body.name, body.endpoint, body.description, body.api_key)
    except ValueError as error:
        raise HTTPException(409, str(error))


@router.delete("/api/harnesses/{name}")
def remove(name: str, request: Request, user: dict = require("admin")):
    if not _rt(request).registry.remove(name):
        raise HTTPException(404, "No such remote harness")
    return {"removed": name}


@router.post("/api/harnesses/{name}/conformance")
def conformance(name: str, request: Request, user: dict = require("operator")):
    try:
        adapter = _rt(request).registry.adapter(name)
    except KeyError:
        raise HTTPException(404, "No such harness")
    if name == "llm":
        raise HTTPException(409, "Conformance uses canned tools; run the LLM harness on a live incident instead.")
    return run_conformance(adapter)


# ---- tool surface for out-of-process harnesses (token issued per incident) --------------
def _token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "A tool token is required")
    return authorization.split(" ", 1)[1].strip()


@router.get("/api/tools")
def tools(request: Request):
    return [spec.model_dump() for spec in _rt(request).gateway.tools()]


@router.post("/api/tools/{tool}")
def call_tool(tool: str, params: dict, request: Request, authorization: str | None = Header(default=None)):
    try:
        return _rt(request).gateway.call(_token(authorization), tool, params).model_dump()
    except GatewayAuthError as error:
        raise HTTPException(401, str(error))


@router.post("/mcp")
async def mcp(request: Request, authorization: str | None = Header(default=None)):
    """Minimal MCP (JSON-RPC over HTTP): initialize, tools/list, tools/call."""
    body = await request.json()
    request_id, method, params = body.get("id"), body.get("method"), body.get("params") or {}
    gateway = _rt(request).gateway

    def reply(result=None, error=None):
        return ({"jsonrpc": "2.0", "id": request_id, "error": error} if error
                else {"jsonrpc": "2.0", "id": request_id, "result": result})

    if method == "initialize":
        return reply({"protocolVersion": "2025-03-26", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "anl4-tools", "version": "4"}})
    if method in {"notifications/initialized", "ping"}:
        return reply({})
    if method == "tools/list":
        return reply({"tools": [{"name": spec.name, "description": spec.description,
                                 "inputSchema": spec.input_schema} for spec in gateway.tools()]})
    if method == "tools/call":
        try:
            result = gateway.call(_token(authorization), params.get("name", ""), params.get("arguments") or {})
        except (GatewayAuthError, HTTPException) as error:
            return reply(error={"code": -32001, "message": str(getattr(error, "detail", error))})
        import json
        return reply({"content": [{"type": "text", "text": json.dumps(result.model_dump())}],
                      "isError": result.status != "ok"})
    return reply(error={"code": -32601, "message": f"Unknown method {method}"})
