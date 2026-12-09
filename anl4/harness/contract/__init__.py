"""Version 0 of the in-process harness boundary.

This is intentionally smaller than the v1 remote/MCP contract in plan-v2.md.
"""

from dataclasses import dataclass
from typing import Any, Callable, Protocol

CONTRACT_VERSION = "0.1"


@dataclass(frozen=True)
class IncidentEnvelope:
    incident_id: str
    observation: dict[str, Any]
    contract_version: str = CONTRACT_VERSION


Emit = Callable[..., None]


class ToolClient(Protocol):
    """Only live, read-only checks are available to an adapter."""

    def check_subscriber(self, subscriber: str) -> dict: ...
    def check_edge_path(self) -> dict: ...
    def check_ran(self) -> dict: ...
    def observe_n3(self, subscriber: str) -> dict: ...


class HarnessAdapter(Protocol):
    name: str

    def investigate(
        self, incident: IncidentEnvelope, tools: ToolClient, emit: Emit,
        settings: Any, key: str | None,
    ) -> dict: ...
