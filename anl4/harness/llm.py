"""LLM harness: a tool-calling loop over the same read-only tools the rules harness uses.

The model gets a short 5G troubleshooting brief, the incident envelope, the tool list, and
the catalog's fault classes and actions. It is not given the rules harness's procedure.
"""

from __future__ import annotations

import json
import re
import time
from uuid import uuid4

from anl4.config import ModelSettings, load_settings
from anl4.faults.catalog import CATALOG
from anl4.harness.contract.v1 import Finding, HarnessResult, IncidentEnvelope, Proposal
from anl4.harness.tools import SPECS

ACTIONS = ("restart_gnb", "restart_nf", "restore_route", "clear_link_impairment", "reprovision_subscriber")
MAX_TOOL_CALLS = 15
WALL_SECONDS = 150

SYSTEM = f"""You are a 5G network troubleshooting engineer working an incident in a lab built on
Open5GS (5G core) and UERANSIM (gNodeBs and UEs) in Docker.

Architecture: UEs attach over fronthaul (radio) to a gNodeB. The gNodeB talks to the AMF over
N2 (SCTP/NGAP) and carries user traffic to its C-RAN's UPF over N3 (GTP-U). The SMF controls
each UPF over N4 (PFCP). Each UPF routes user traffic over N6 to a router and an edge
application, which every UE probes over HTTP. Each C-RAN has its own UPF, router and edge app.
The core (AMF, SMF, NRF, AUSF, UDM, UDR, PCF, DB) is shared.

Procedure: confirm the blast radius (probe_status), separate control plane from user plane
(gnb_state, ue_state, nf_status), localise (routes, pfcp_sessions, ping), confirm with logs.
Stop as soon as the evidence is conclusive. You have at most {MAX_TOOL_CALLS} tool calls.

Fault classes: {", ".join(CATALOG)}, or "unknown".
Remediation actions (target is an entity id): restart_gnb(gnb), restart_nf(upf|edge|nf-amf|nf-*),
restore_route(upf), clear_link_impairment(gnb|cran|upf), reprovision_subscriber(ue_block).

When done, reply with ONLY a JSON object, no prose:
{{"root_entity": "<entity id>", "fault_class": "<class>", "confidence": 0.0-1.0,
  "summary": "<one or two sentences citing the evidence>",
  "action": "<action or null>", "target": "<entity id or null>"}}"""


def chat_model(settings: ModelSettings, timeout: float = 60):
    if settings.provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(model=settings.model, base_url=settings.base_url, temperature=settings.temperature,
                          num_ctx=16384, num_predict=800, reasoning=False,
                          client_kwargs={"timeout": timeout})
    if settings.provider == "openrouter":
        from langchain_openrouter import ChatOpenRouter
        if not settings.api_key:
            raise ValueError("Add an OpenRouter API key in Settings.")
        return ChatOpenRouter(model=settings.model, openrouter_api_key=settings.api_key,
                              temperature=settings.temperature, max_tokens=800, timeout=timeout, max_retries=0)
    from langchain_openai import ChatOpenAI
    return ChatOpenAI(model=settings.model, base_url=settings.base_url, api_key=settings.api_key or "unused",
                      temperature=settings.temperature, max_tokens=800, timeout=timeout, max_retries=0)


def tool_schemas() -> list[dict]:
    return [{"type": "function", "function": {"name": spec.name, "description": spec.description,
                                              "parameters": spec.input_schema}} for spec in SPECS]


def parse_answer(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text or "", re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except ValueError:
        return None


class LlmHarness:
    name = "llm"

    def __init__(self, settings: ModelSettings | None = None, model=None):
        self.settings = settings
        self.model = model

    def investigate(self, envelope: IncidentEnvelope, client, emit) -> HarnessResult:
        from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
        settings = self.settings or load_settings().model
        model = (self.model or chat_model(settings)).bind_tools(tool_schemas())
        brief = {"incident_id": envelope.incident_id, "scope": envelope.scope.entity_ids,
                 "symptoms": [symptom.model_dump(exclude={"symptom_id"}) for symptom in envelope.symptoms]}
        messages = [SystemMessage(SYSTEM), HumanMessage("Incident:\n" + json.dumps(brief, indent=1))]
        started, calls, evidence = time.monotonic(), 0, []
        answer = None
        while time.monotonic() - started < WALL_SECONDS:
            response = model.invoke(messages)
            messages.append(response)
            if not response.tool_calls:
                answer = parse_answer(response.content if isinstance(response.content, str) else str(response.content))
                if answer is None:
                    messages.append(HumanMessage("Reply with only the JSON object described."))
                    continue
                break
            for call in response.tool_calls:
                calls += 1
                if calls > MAX_TOOL_CALLS:
                    content = json.dumps({"status": "budget_exhausted",
                                          "detail": "No more tool calls. Give your JSON answer now."})
                else:
                    result = client.call(call["name"], call.get("args") or {})
                    emit("tool", {"tool": call["name"], "params": call.get("args") or {},
                                  "status": result.status, "evidence_id": result.evidence_id})
                    if result.status == "ok":
                        evidence.append(result.evidence_id)
                    content = json.dumps({"status": result.status, **result.data})[:6000]
                messages.append(ToolMessage(content=content, tool_call_id=call["id"]))
        if not answer:
            return HarnessResult(status="undetermined", summary="The model gave no parseable answer in time.")
        fault = answer.get("fault_class")
        if fault not in CATALOG:
            return HarnessResult(status="undetermined", summary=answer.get("summary") or "unknown fault")
        finding = Finding(finding_id=f"f-{uuid4().hex[:8]}", root_entity=str(answer.get("root_entity")),
                          fault_class=fault, confidence=float(answer.get("confidence") or 0.5),
                          summary=str(answer.get("summary") or "")[:500], evidence_refs=evidence[-6:])
        proposals = []
        if answer.get("action") in ACTIONS and answer.get("target"):
            proposals.append(Proposal(proposal_id=f"p-{uuid4().hex[:8]}", action=answer["action"],
                                      params={"target": str(answer["target"])}, rationale=finding.summary))
        return HarnessResult(status="diagnosed", findings=[finding], proposals=proposals, summary=finding.summary)
