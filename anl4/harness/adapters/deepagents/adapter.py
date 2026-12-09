"""Run a read-only Deep Agents investigation against the running 5G lab."""

import json
import subprocess

from deepagents import create_deep_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, wrap_model_call, wrap_tool_call
from langchain_core.messages import ToolMessage
from langsmith import tracing_context

from anl4.harness.contract import IncidentEnvelope, ToolClient
from .model_config import chat_model

def instrument_tools(emit, names):
    @wrap_tool_call
    def restrict_diagnostic_execution(request, handler):
        name = request.tool_call["name"]
        if name not in names:
            return ToolMessage(
                content="This tool is unavailable in the read-only lab investigation.",
                tool_call_id=request.tool_call["id"],
            )
        emit("tool", f"Agent requested {name}", "Running a read-only diagnostic.")
        try:
            result = handler(request)
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            result = ToolMessage(
                content=json.dumps({"status": "unavailable", "detail": str(error)}),
                tool_call_id=request.tool_call["id"],
            )
        if isinstance(result, ToolMessage):
            emit("tool", f"Result from {name}", "Agent-requested evidence.", result.content)
        return result

    return restrict_diagnostic_execution


def collect_observation(diagnostic):
    try:
        return diagnostic()
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        return {"status": "unavailable", "detail": str(error)}


def _investigate(lab, settings, key, emit, tools: ToolClient) -> dict:
    def check_subscriber(subscriber: str = "UE-01") -> dict:
        """Check live registration, PDU session, requested DNN, and the provisioned DNN."""
        return tools.check_subscriber(subscriber)

    def check_edge_path() -> dict:
        """Compare the expected N6 route, UPF health request, and independent edge HTTP check."""
        return tools.check_edge_path()

    def check_ran() -> dict:
        """Check whether the lab gNodeB process is running."""
        return tools.check_ran()

    def observe_n3(subscriber: str = "UE-01") -> dict:
        """Sample uplink GTP-U from the lab gNodeB while generating a subscriber probe."""
        return tools.observe_n3(subscriber)

    diagnostics = [check_subscriber, check_edge_path, check_ran, observe_n3]
    names = {diagnostic.__name__ for diagnostic in diagnostics}

    @wrap_model_call
    def show_only_diagnostic_tools(request, handler):
        visible = [tool for tool in request.tools if getattr(tool, "name", None) in names]
        return handler(request.override(tools=visible))

    probe = lab["ue_http"]
    if probe["status"] == "healthy":
        return {"status": "healthy", "probe": probe}

    # Give every model the minimum real evidence before it interprets the incident.
    # Deep Agents can call the same diagnostics again if it needs a fresh reading.
    initial_evidence = {}

    def collect(name, title, value):
        initial_evidence[name] = value
        detail = "Diagnostic source unavailable." if value.get("status") == "unavailable" else "Live lab observation."
        emit("tool", title, detail, value)

    subscriber = lab["subscriber"]
    fleet = [{**item["session"], "probe_status": item["probe"]["status"]} for item in lab["subscribers"]]
    collect("subscriber_impact", "Subscriber impact checked", {**lab["impact"], "subscribers": fleet})
    collect("check_subscriber", "Registration and PDU session checked", subscriber)
    collect("check_ran", "gNodeB availability checked", lab["ran"])
    collect("check_edge_path", "UPF route and edge reachability checked", lab["n6"])
    if subscriber.get("session_active") and lab["ran"]["gnb_running"]:
        collect("observe_n3", "N3 GTP-U traffic sampled",
                collect_observation(lambda: observe_n3(subscriber["subscriber"])))

    with chat_model(settings, key) as model, tracing_context(enabled=False):
        emit("agent", "Model diagnosis requested", f"Using {settings.model} with the collected evidence.")
        result = run_agent(model, initial_evidence, probe, emit, diagnostics,
                           show_only_diagnostic_tools, names)
    evidence = [{"tool": name, "result": json.dumps(data)} for name, data in initial_evidence.items()]
    evidence.extend(
        {"tool": message.name, "result": message.content}
        for message in result["messages"] if isinstance(message, ToolMessage)
    )
    complete = lab["impact"]["affected"] > 0 and (
        subscriber["registered"] is not None or not lab["ran"]["gnb_running"]
    )
    summary = result["messages"][-1].text.strip()
    return {
        "status": "diagnosed" if complete and summary else "undetermined",
        "probe": probe,
        "evidence": evidence,
        "summary": summary or "The model returned no diagnosis. Review the collected evidence.",
    }


def run_agent(model, initial_evidence, probe, emit, diagnostics, visibility, names):
    agent = create_deep_agent(
        model=model,
        tools=diagnostics,
        subagents=[],
        middleware=[
            ModelCallLimitMiddleware(run_limit=5, exit_behavior="error"),
            visibility,
            instrument_tools(emit, names),
        ],
        system_prompt=(
            "Investigate the Open5GS lab subscriber's edge HTTP failure. Use the supplied live "
            "observations, and use tools when another check is necessary. Never invent a tool "
            "result or treat unavailable observations as confirmed. Explain the likely failing "
            "segment in standalone 5G, report the affected subscriber count and which peers are healthy, "
            "and distinguish a stopped gNodeB, missing N6 route, and failed edge application probe. "
            "Cite observations by diagnostic name and recommend one operator action. "
            "Do not claim to have applied any change."
        ),
    )
    return agent.invoke(
        {"messages": [{
            "role": "user",
            "content": json.dumps({"subscriber_probe": probe, "verified_observations": initial_evidence}),
        }]},
        config={"recursion_limit": 18},
    )


class DeepAgentsAdapter:
    name = "deepagents"

    def investigate(self, incident: IncidentEnvelope, tools: ToolClient, emit, settings, key):
        return _investigate(incident.observation, settings, key, emit, tools)
