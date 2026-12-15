"""Per-incident read-only tool gateway with scope, budget and expiry."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import secrets
import time
from uuid import uuid4

from anl4.harness.contract.v1 import ToolResult, ToolSpec


class GatewayAuthError(PermissionError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Grant:
    incident_id: str
    scope: set[str]
    max_calls: int
    expires_at: float
    calls: int = 0

    def expired(self) -> bool:
        return time.time() > self.expires_at


@dataclass
class Provider:
    spec: ToolSpec
    handler: object


class ToolGateway:
    """The only surface a harness sees. Every result is one evidence envelope."""

    def __init__(self, providers: dict[str, Provider], neighbours=None):
        self.providers = dict(providers)
        self.neighbours = neighbours or (lambda entity_ids: set())
        self.grants: dict[str, Grant] = {}

    def issue(self, incident_id: str, scope, *, max_calls: int = 25,
              ttl_s: float = 240) -> str:
        token = secrets.token_urlsafe(24)
        self.grants[token] = Grant(incident_id, set(scope), max_calls,
                                   time.time() + ttl_s)
        return token

    def revoke(self, token: str):
        self.grants.pop(token, None)

    def tools(self) -> list[ToolSpec]:
        return [provider.spec for provider in self.providers.values()]

    def call(self, token: str, tool: str, params: dict | None = None) -> ToolResult:
        grant = self.grants.get(token)
        if grant is None or grant.expired():
            raise GatewayAuthError("The tool token is invalid or expired")
        params = params or {}
        if tool not in self.providers:
            return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                              status="not_found", data={"detail": "unknown tool"})
        allowed = grant.scope | set(self.neighbours(grant.scope))
        for key in ("entity_id", "from_id", "to"):
            entity = params.get(key)
            if entity and entity != "gateway" and entity not in allowed:
                return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                                  status="out_of_scope",
                                  data={"detail": f"{entity} is outside the incident scope"})
        if grant.calls >= grant.max_calls:
            return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                              status="budget_exhausted",
                              data={"detail": f"limit {grant.max_calls}"})
        grant.calls += 1
        try:
            data = self.providers[tool].handler(params)
        except KeyError as error:
            return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                              status="not_found", data={"detail": f"unknown entity {error}"})
        except TimeoutError as error:
            return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                              status="timeout", data={"detail": str(error)})
        except Exception as error:  # noqa: BLE001 - tools report unavailability
            return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                              status="unavailable",
                              data={"detail": f"{type(error).__name__}: {error}"})
        return ToolResult(evidence_id=uuid4().hex[:12], tool=tool,
                          status="ok", data=data if isinstance(data, dict) else {"value": data})


class GatewayClient:
    """The in-process adapter's view of one incident's tool grant."""

    def __init__(self, gateway: ToolGateway, token: str):
        self.gateway = gateway
        self.token = token

    def call(self, tool: str, params: dict | None = None) -> ToolResult:
        return self.gateway.call(self.token, tool, params or {})