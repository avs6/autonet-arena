"""Read-only live lab snapshots and keyed deltas for both pages."""

import asyncio
from copy import deepcopy

from fastapi import APIRouter, WebSocket
from fastapi.encoders import jsonable_encoder

from anl4.api.ues import fleet_snapshot
from incident_report import scorecard


router = APIRouter()
COLLECTIONS = ("ues", "gnbs", "incidents")
INTERVAL_S = 0.5


def delta(previous, current):
    changes = {}
    for key, value in current.items():
        old = previous.get(key)
        if old == value:
            continue
        if key in COLLECTIONS:
            old = old or {}
            changes[key] = {
                "upsert": [item for entity_id, item in value.items() if old.get(entity_id) != item],
                "remove": [entity_id for entity_id in old if entity_id not in value],
            }
        else:
            changes[key] = value
    return changes


def build_snapshot(runtime):
    """Build one full snapshot. This is the only place live state is read."""
    fleet = fleet_snapshot(runtime)
    status = {**runtime.live, "scorecard": scorecard(runtime.live),
              "settings": runtime.settings.model_dump(mode="json")}
    current = deepcopy({**fleet, "status": status, "job": runtime.deployment_job,
                        "incidents": runtime.managed_tracker.list()})
    for key in COLLECTIONS:
        current[key] = {item["id"]: item for item in current[key]}
    return current


class LiveHub:
    """Compute one snapshot per tick and fan the same delta out to every client.

    A client that connects mid-stream gets a snapshot; a client that keeps up
    gets keyed deltas; a client that falls behind more than one tick gets a
    fresh snapshot instead of a delta it cannot apply.
    """

    def __init__(self, runtime):
        self.runtime = runtime
        self.version = 0
        self.current = None
        self.changes = None
        self._condition = asyncio.Condition()
        self._task = None

    async def start(self):
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._task is None:
            return
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        self._task = None

    async def _run(self):
        previous = None
        while True:
            try:
                current = await asyncio.to_thread(build_snapshot, self.runtime)
            except Exception:
                # A transient inventory or Docker read failure must not kill
                # the producer; the next tick tries again.
                await asyncio.sleep(INTERVAL_S)
                continue
            changes = current if previous is None else delta(previous, current)
            async with self._condition:
                self.current = current
                self.changes = changes
                self.version += 1
                self._condition.notify_all()
            previous = current
            await asyncio.sleep(INTERVAL_S)

    async def subscribe(self):
        """Yield one message per tick until the caller stops iterating."""
        version = 0
        while True:
            async with self._condition:
                while self.version == version:
                    await self._condition.wait()
                if version == 0 or self.version != version + 1:
                    message = {"type": "snapshot", **self.current}
                else:
                    message = {"type": "delta", **self.changes}
                version = self.version
            yield message


@router.websocket("/ws/live")
async def live_updates(socket: WebSocket):
    scheme = "https" if socket.url.scheme == "wss" else "http"
    origin = socket.headers.get("origin")
    if origin and origin != f"{scheme}://{socket.url.netloc}":
        await socket.close(code=1008)
        return
    await socket.accept()
    hub = socket.app.state.live_hub

    async def send_updates():
        async for message in hub.subscribe():
            await socket.send_json(jsonable_encoder(message))

    sender = asyncio.create_task(send_updates())
    receiver = asyncio.create_task(socket.receive())
    try:
        while True:
            done, _ = await asyncio.wait({sender, receiver},
                                         return_when=asyncio.FIRST_COMPLETED)
            if receiver in done:
                if receiver.result()["type"] == "websocket.disconnect":
                    break
                receiver = asyncio.create_task(socket.receive())
            if sender in done:
                break
    except (OSError, RuntimeError):
        pass
    finally:
        sender.cancel()
        receiver.cancel()
        await asyncio.gather(sender, receiver, return_exceptions=True)