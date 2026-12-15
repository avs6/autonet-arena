"""TMF688-style event hub for TMF642 alarms: registered listeners get alarm events by HTTP POST.

Events come from the correlator (telemetry) or from a person acknowledging or clearing an alarm. `publish` just queues; each
listener has its own worker thread, which keeps its events in order and keeps a slow listener away
from the telemetry loop and from other listeners. Events still queued when the console stops are lost.
"""

from __future__ import annotations

import json
import queue
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

import httpx

from anl4.config import CONFIG

CHANGES = {  # change -> (TMF642 v4 event type, words for the title)
    "new": ("AlarmCreateEvent", "raised"),
    "returned": ("AlarmStateChangeEvent", "raised again"),
    "cleared": ("AlarmStateChangeEvent", "cleared"),
    "cleared_by_person": ("AlarmStateChangeEvent", "cleared by a person"),
    "acknowledged": ("AlarmAttributeValueChangeEvent", "acknowledged"),
    "unacknowledged": ("AlarmAttributeValueChangeEvent", "no longer acknowledged"),
}
RETRY_WAITS_S = (1, 2, 4, 8)  # so five attempts in all
TIMEOUT_S = 5
QUEUE_LIMIT = 500
KEEP_DELIVERIES = 20


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AlarmHub:
    def __init__(self, render, match, path: Path | None = None):
        """`render(incident, symptom, base)` gives the TMF642 alarm; `match(items, query)` is TMF630 selection."""
        self.render, self.match = render, match
        self.path = Path(path or CONFIG.runtime_dir / "tmf-hubs.json")
        self.lock = threading.RLock()
        self.listeners: dict[str, dict] = {}
        self.queues: dict[str, queue.Queue] = {}
        if self.path.exists():
            for listener in json.loads(self.path.read_text(encoding="utf-8")):
                self._start(listener)

    # ---- listeners ---------------------------------------------------------------------
    def register(self, callback: str, query: str, base: str) -> dict:
        """`base` is the address the listener used to reach us, so alarm hrefs work from there."""
        parts = urlsplit(callback)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("callback must be an absolute http or https URL")
        with self.lock:
            if any((item["callback"], item["query"]) == (callback, query) for item in self.listeners.values()):
                raise FileExistsError("This callback is already registered with the same query")
            listener = {"id": f"hub-{uuid4().hex[:8]}", "callback": callback, "query": query, "base": base,
                        "registered_at": now_iso(), "deliveries": []}
            self._start(listener)
            self._save()
            return listener

    def remove(self, listener_id: str) -> bool:
        with self.lock:
            if self.listeners.pop(listener_id, None) is None:
                return False
            self.queues.pop(listener_id)  # its worker sees this and stops
            self._save()
            return True

    def list(self) -> list[dict]:
        with self.lock:
            return [{**item, "deliveries": [dict(entry) for entry in item["deliveries"]]}
                    for item in self.listeners.values()]

    def _start(self, listener: dict):
        waiting = queue.Queue(QUEUE_LIMIT)
        self.listeners[listener["id"]], self.queues[listener["id"]] = listener, waiting
        threading.Thread(target=self._work, args=(listener, waiting), daemon=True,
                         name=f"tmf-{listener['id']}").start()

    def _save(self):
        pending = self.path.with_suffix(".tmp")
        pending.write_text(json.dumps(list(self.listeners.values())), encoding="utf-8")
        pending.replace(self.path)

    # ---- events ------------------------------------------------------------------------
    def publish(self, incident, symptom, change: str):
        if change == "cleared" and symptom.cleared:
            return  # listeners already heard that a person cleared it
        event_type, words = CHANGES[change]
        with self.lock:
            for listener_id, listener in self.listeners.items():
                alarm = self.render(incident, symptom, listener["base"])
                query = dict(parse_qsl(listener["query"].lstrip("?")))
                wanted = query.pop("eventType", None)
                if wanted and event_type not in wanted.split(","):
                    continue
                matched, _ = self.match([alarm], query)
                if not matched:
                    continue
                at = now_iso()
                event = {"eventId": uuid4().hex, "eventTime": at, "eventType": event_type,
                         "correlationId": incident.id, "domain": "alarmManagement",
                         "title": f"{alarm['probableCause']} on {symptom.entity_id} {words}", "event": {"alarm": matched[0]}}
                try:
                    self.queues[listener_id].put_nowait(event)
                except queue.Full:
                    self._record(listener, event, "dropped", 0, f"{QUEUE_LIMIT} events already waiting")

    def _record(self, listener: dict, event: dict, state: str, attempts: int, detail: str):
        """Keep one entry per event, updated as attempts are made."""
        entry = {"event_id": event["eventId"], "event_type": event["eventType"], "title": event["title"],
                 "at": now_iso(), "state": state, "attempts": attempts, "detail": detail}
        with self.lock:
            kept = [item for item in listener["deliveries"] if item["event_id"] != event["eventId"]]
            listener["deliveries"] = [entry, *kept][:KEEP_DELIVERIES]
            if listener["id"] in self.listeners:
                self._save()

    def _work(self, listener: dict, waiting: queue.Queue):
        active = lambda: self.queues.get(listener["id"]) is waiting  # noqa: E731
        # No redirects: a listener must not be able to point this server at another address.
        with httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False) as http:
            while active():
                try:
                    event = waiting.get(timeout=1)
                except queue.Empty:
                    continue
                for attempt, wait in enumerate((*RETRY_WAITS_S, None), start=1):
                    if not active():
                        return
                    try:
                        status = http.post(listener["callback"], json=event).status_code
                        ok, detail = 200 <= status < 300, f"HTTP {status}"
                    except (httpx.HTTPError, httpx.InvalidURL) as error:
                        ok, detail = False, type(error).__name__
                    self._record(listener, event, "delivered" if ok else "failed" if wait is None else "retrying",
                                 attempt, detail)
                    if ok or wait is None:
                        break
                    time.sleep(wait)
