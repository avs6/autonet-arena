"""Harness contract v1: incident handoff, findings, proposals, tools and events."""

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


CONTRACT_VERSION = "1.0"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class V1(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Symptom(V1):
    symptom_id: str
    type: str
    entity_id: str
    first_seen: str
    count: int = 1
    detail: str = ""


class Scope(V1):
    entity_ids: list[str]
    bbox: tuple[float, float, float, float] | None = None


class Impact(V1):
    ues_affected: int = 0
    ues_total_in_scope: int = 0
    sites_affected: int = 0


class EvidenceItem(V1):
    evidence_id: str
    source: str
    entity_id: str | None = None
    observed_at: str
    status: str
    data: dict = Field(default_factory=dict)


class ToolEndpoint(V1):
    transport: str = "mcp-streamable-http"
    url: str
    http_fallback_url: str
    token: str
    expires_at: str


class Budget(V1):
    wall_seconds: int = 180
    max_tool_calls: int = 25


class PolicyHint(V1):
    proposable_actions: list[str] = Field(default_factory=list)
    max_proposals: int = 2


class IncidentEnvelope(V1):
    contract_version: str = CONTRACT_VERSION
    incident_id: str
    attempt: int = 1
    opened_at: str
    deadline: str
    symptoms: list[Symptom] = Field(default_factory=list)
    scope: Scope
    impact: Impact = Field(default_factory=Impact)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    tool_endpoint: ToolEndpoint | None = None
    budget: Budget = Field(default_factory=Budget)
    policy_hint: PolicyHint = Field(default_factory=PolicyHint)


class Finding(V1):
    finding_id: str
    root_entity: str
    fault_class: str
    confidence: float = Field(ge=0, le=1)
    summary: str
    evidence_refs: list[str] = Field(default_factory=list)


class Proposal(V1):
    proposal_id: str
    action: str
    params: dict = Field(default_factory=dict)
    rationale: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class HarnessResult(V1):
    status: Literal["diagnosed", "undetermined", "failed"]
    findings: list[Finding] = Field(default_factory=list)
    proposals: list[Proposal] = Field(default_factory=list)
    summary: str = ""
    evidence: list[EvidenceItem] = Field(default_factory=list)


class HarnessEvent(V1):
    event_id: str
    attempt: int = 1
    at: str = Field(default_factory=now)
    type: Literal["log", "tool", "finding", "proposal", "completed", "failed"]
    data: dict = Field(default_factory=dict)


class ToolResult(V1):
    evidence_id: str
    tool: str
    status: Literal["ok", "not_found", "unavailable", "timeout", "out_of_scope",
                    "budget_exhausted"]
    as_of: str = Field(default_factory=now)
    source: Literal["live", "lakehouse"] = "live"
    data: dict = Field(default_factory=dict)
    lag_seconds: float | None = None


class ToolSpec(V1):
    name: str
    description: str
    input_schema: dict = Field(default_factory=dict)


def envelope_schemas() -> dict:
    return {
        "version": CONTRACT_VERSION,
        "schemas": {
            "IncidentEnvelope": IncidentEnvelope.model_json_schema(),
            "HarnessResult": HarnessResult.model_json_schema(),
            "HarnessEvent": HarnessEvent.model_json_schema(),
            "ToolResult": ToolResult.model_json_schema(),
            "ToolSpec": ToolSpec.model_json_schema(),
        },
    }