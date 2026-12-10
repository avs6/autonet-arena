"""Read-only live lab snapshots and keyed deltas for both pages."""

import asyncio
from copy import deepcopy

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.encoders import jsonable_encoder

from anl4.api.ues import fleet_snapshot
from incident_report import scorecard


router = APIRouter()
COLLECTIONS = ("ues", "gnbs", "incidents")


def delta(previous, current):
    changes = {}
    for key, value in current.items():
        old = previous[key]
        if old == value:
            continue
        if key in COLLECTIONS:
            changes[key] = {
                "upsert": [item for entity_id, item in value.items() if old.get(entity_id) != item],
                "remove": [entity_id for entity_id in old if entity_id not in value],
            }
        else:
            changes[key] = value
    return changes


@router.websocket("/ws/live")
async def live_updates(socket: WebSocket):
    scheme = "https" if socket.url.scheme == "wss" else "http"
    origin = socket.headers.get("origin")
    if origin and origin != f"{scheme}://{socket.url.netloc}":
        await socket.close(code=1008)
        return
    await socket.accept()
    runtime = socket.app.state
    previous = None
    receiver = asyncio.create_task(socket.receive())
    try:
        while True:
            fleet = await asyncio.to_thread(fleet_snapshot, runtime)
            status = {**runtime.live, "scorecard": scorecard(runtime.live),
                      "settings": runtime.settings.model_dump(mode="json")}
            current = deepcopy({**fleet, "status": status, "job": runtime.deployment_job,
                                "incidents": runtime.managed_tracker.list()})
            for key in COLLECTIONS:
                current[key] = {item["id"]: item for item in current[key]}
            changes = current if previous is None else delta(previous, current)
            if changes:
                await socket.send_json(jsonable_encoder({"type": "snapshot" if previous is None else "delta", **changes}))
            previous = current
            done, _ = await asyncio.wait({receiver}, timeout=0.5)
            if done:
                if receiver.result()["type"] == "websocket.disconnect":
                    break
                receiver = asyncio.create_task(socket.receive())
    except (WebSocketDisconnect, OSError):
        pass
    finally:
        receiver.cancel()
