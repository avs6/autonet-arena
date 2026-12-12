"""Proxy to a harness that runs outside this repository over HTTP."""

import httpx

from anl4.harness.contract.v1 import HarnessResult


class RemoteAdapter:
    def __init__(self, name: str, endpoint: str, api_key: str | None = None,
                 timeout: float = 60.0):
        self.name = name
        self.endpoint = endpoint
        self.api_key = api_key
        self.timeout = timeout

    def investigate(self, incident, tools, emit, settings=None, key=None):
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        try:
            response = httpx.post(self.endpoint,
                                  json=incident.model_dump(mode="json"),
                                  headers=headers, timeout=self.timeout)
            response.raise_for_status()
            payload = response.json()
        except Exception as error:  # noqa: BLE001 - a remote failure is a failed run
            return HarnessResult(status="failed",
                                 summary=f"Remote harness unavailable: {error}")
        for event in payload.get("events", []):
            emit(event.get("type", "log"), event.get("data", event))
        result = payload.get("result", payload)
        try:
            return HarnessResult.model_validate(result)
        except Exception as error:  # noqa: BLE001 - reject an invalid contract result
            return HarnessResult(status="failed",
                                 summary=f"Remote result violates the contract: {error}")