"""Outgoing HTTP POSTs: the retrying sender, and the Slack or Teams alert for a fix that waits for approval.

A Slack or Teams incoming webhook can post but never edit, so a decision goes out as a second message.
The webhook address is a secret: it is never logged, recorded or returned.
"""

from __future__ import annotations

import queue
import threading
import time

import httpx

RETRY_WAITS_S = (1, 2, 4, 8)  # so five attempts in all
TIMEOUT_S = 5
QUEUE_LIMIT = 500


def client() -> httpx.Client:
    # No redirects: a receiver must not be able to point this server at another address.
    return httpx.Client(timeout=TIMEOUT_S, follow_redirects=False, trust_env=False)


def deliver(http: httpx.Client, url: str, body: dict, on_attempt=lambda state, attempt, detail: None,
            active=lambda: True, waits=None) -> tuple[bool, str]:
    """POST until it is accepted, the attempts run out, or `active` says to stop."""
    ok, detail = False, "stopped"
    for attempt, wait in enumerate((*(RETRY_WAITS_S if waits is None else waits), None), start=1):
        if not active():
            break
        try:
            status = http.post(url, json=body).status_code
            ok, detail = 200 <= status < 300, f"HTTP {status}"
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            ok, detail = False, type(error).__name__
        on_attempt("delivered" if ok else "failed" if wait is None else "retrying", attempt, detail)
        if ok or wait is None:
            break
        time.sleep(wait)
    return ok, detail


def alert_body(kind: str, title: str, lines: list[str], link: str) -> dict:
    if kind == "teams":
        return {"type": "message", "attachments": [{
            "contentType": "application/vnd.microsoft.card.adaptive",
            "content": {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
                        "body": [{"type": "TextBlock", "text": title, "weight": "Bolder", "size": "Medium", "wrap": True},
                                 *({"type": "TextBlock", "text": line, "wrap": True} for line in lines)],
                        "actions": [{"type": "Action.OpenUrl", "title": "Open incident", "url": link}]}}]}

    def plain(text: str) -> str:  # Slack reads these three as markup
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return {"text": "\n".join([f"*{plain(title)}*", *map(plain, lines), f"<{link}|Open incident>"])}


class ApprovalAlerts:
    """Sends alerts in order from one worker thread, so a slow webhook never holds up a proposal."""

    def __init__(self, settings, report):
        """`settings()` gives the current AlertSettings; `report(incident_id, ok, detail)` hears the outcome."""
        self.settings, self.report = settings, report
        self.waiting: queue.Queue = queue.Queue(QUEUE_LIMIT)
        self.worker: threading.Thread | None = None

    def send(self, incident_id: str, title: str, lines: list[str], link: str):
        alerts = self.settings()
        if alerts.kind == "off" or not alerts.url:
            return
        try:
            self.waiting.put_nowait((incident_id, alerts.url, alert_body(alerts.kind, title, lines, link)))
        except queue.Full:
            self.report(incident_id, False, f"{QUEUE_LIMIT} alerts already waiting")
        if self.worker is None:
            self.worker = threading.Thread(target=self._work, daemon=True, name="approval-alerts")
            self.worker.start()

    def _work(self):
        with client() as http:
            while True:
                incident_id, url, body = self.waiting.get()
                self.report(incident_id, *deliver(http, url, body))
