"""The one live channel: a snapshot, then keyed deltas whenever the runtime changes."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from anl4.api.security import websocket_user

router = APIRouter()


def incident_row(incident) -> dict:
    return {"id": incident.id, "scope": incident.scope, "status": incident.status, "opened_at": incident.opened_at,
            "updated_at": incident.updated_at, "resolved_at": incident.resolved_at,
            "symptoms": len(incident.symptoms), "active_symptoms": sum(s.active for s in incident.symptoms),
            "entities": sorted(incident.entities()),
            "finding": incident.finding, "proposals": incident.proposals}


def state(runtime) -> dict:
    """Everything the UI renders, keyed so the socket can send only what changed."""
    topology = runtime.topology()
    executor = runtime.executor
    active = runtime.faults.active()
    return {
        "topology": topology.model_dump(mode="json") if topology else None,
        "signals": runtime.entity_status(),
        "signals_at": runtime.signals.at,
        "collector_error": runtime.collector_error,
        "incidents": [incident_row(item) for item in runtime.incidents.list()[:100]],
        "proposals": [asdict(item) for item in list(executor.proposals.values())[-100:]],
        "harness_runs": [{**{key: run.get(key) for key in ("id", "incident_id", "harness", "status", "started_at",
                                                            "finished_at", "latency_s", "tool_calls", "summary")},
                          "finding": (run.get("findings") or [None])[0]}
                         for run in runtime.harness_runs[-100:]],
        "policy": {"level": runtime.policy.level, "kill_switch": runtime.policy.kill_switch,
                   "two_person": runtime.policy.two_person},
        "lab": {"lab_mode": runtime.settings.lab_mode, "active_faults": len(active),
                "program_running": runtime.faults.program_running(),
                "match": runtime.faults.match},
        "job": runtime.job,
        "show": runtime.director.state if getattr(runtime, "director", None) else None,
    }


@router.websocket("/ws/live")
async def live(socket: WebSocket):
    user = websocket_user(socket)
    if user is None:
        await socket.close(code=1008)
        return
    await socket.accept()
    runtime = socket.app.state.runtime
    loop = asyncio.get_running_loop()
    last: dict[str, str] = {}
    signals: dict[str, str] = {}
    version = -1
    try:
        while True:
            current = state(runtime)
            if version < 0:
                await socket.send_json({"type": "snapshot", "data": current, "user": user})
                last = {key: json.dumps(value, sort_keys=True) for key, value in current.items()}
                signals = {key: json.dumps(value, sort_keys=True) for key, value in current["signals"].items()}
            else:
                changed = {}
                for key, value in current.items():
                    if key == "signals":
                        continue
                    text = json.dumps(value, sort_keys=True)
                    if last.get(key) != text:
                        changed[key], last[key] = value, text
                new = {key: json.dumps(value, sort_keys=True) for key, value in current["signals"].items()}
                signal_delta = {key: current["signals"][key] for key, text in new.items() if signals.get(key) != text}
                removed = [key for key in signals if key not in new]
                signals = new
                if changed or signal_delta or removed:
                    await socket.send_json({"type": "delta", "data": changed,
                                            "signals": signal_delta, "removed": removed})
            version = runtime.version
            await loop.run_in_executor(None, runtime.wait_change, version, 10)
    except (WebSocketDisconnect, RuntimeError):
        return
