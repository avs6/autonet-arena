"""Proposals, the L3/L4 autonomy policy, approvals and execution with verification.

A harness only proposes. L3: a person approves (two distinct authenticated people when
two-person approval is on). L4: certified actions execute without approval unless the kill
switch is engaged. Every execution re-checks preconditions (including that the topology has
not changed since the proposal), applies the action, then verifies from telemetry that the
incident's symptoms have cleared.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from uuid import uuid4

from anl4.config import CONFIG


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Action:
    name: str
    target_kinds: tuple[str, ...]
    certified: bool
    apply: Callable[[str], str]
    description: str = ""


@dataclass
class Proposal:
    id: str
    incident_id: str
    action: str
    target: str
    source: str
    rev: int
    rationale: str = ""
    state: str = "proposed"  # awaiting_approval | executing | verified | unverified | failed | declined | rejected
    created_at: str = field(default_factory=now_iso)
    approvals: list[str] = field(default_factory=list)
    executed_by: str | None = None
    executed_at: str | None = None
    finished_at: str | None = None
    detail: str = ""


@dataclass
class Policy:
    level: int = 3
    kill_switch: bool = False
    two_person: bool = False

    def auto(self, action: Action) -> bool:
        return self.level >= 4 and action.certified and not self.kill_switch


class Executor:
    def __init__(self, actions: dict[str, Action], policy: Policy, *, kind_of: Callable[[str], str | None],
                 current_rev: Callable[[], int], verify: Callable[[Proposal], bool],
                 on_event: Callable[[Proposal, str, dict], None] = lambda p, kind, data: None,
                 path: Path | None = None, run_async: bool = True):
        self.actions = actions
        self.policy = policy
        self.kind_of = kind_of
        self.current_rev = current_rev
        self.verify = verify
        self.on_event = on_event
        self.run_async = run_async
        self.path = Path(path or CONFIG.runtime_dir / "executor.json")
        self.proposals: dict[str, Proposal] = {}
        self.audit: list[dict] = []
        self.lock = threading.RLock()
        self._busy: set[str] = set()
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.proposals = {item["id"]: Proposal(**item) for item in data.get("proposals", [])}
            self.audit = data.get("audit", [])

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"proposals": [asdict(item) for item in list(self.proposals.values())[-500:]],
                "audit": self.audit[-2000:]}
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def record(self, actor: str, what: str, proposal: Proposal | None = None, **detail):
        entry = {"ts": time.time(), "at": now_iso(), "actor": actor, "what": what, **detail}
        if proposal:
            entry.update(proposal=proposal.id, incident=proposal.incident_id, action=proposal.action,
                         target=proposal.target)
        self.audit.append(entry)

    # ---- lifecycle ---------------------------------------------------------------------
    def submit(self, incident_id: str, action: str, target: str, source: str, rationale: str = "") -> Proposal:
        if action not in self.actions:
            raise ValueError(f"Unknown action {action}")
        with self.lock:
            proposal = Proposal(id=f"prop-{uuid4().hex[:8]}", incident_id=incident_id, action=action,
                                target=target, source=source, rev=self.current_rev(), rationale=rationale)
            self.proposals[proposal.id] = proposal
            self.record(source, "proposed", proposal)
            self.on_event(proposal, "proposal", {"source": source})
            spec = self.actions[action]
            if self.policy.auto(spec):
                self._start(proposal, f"autonomy L{self.policy.level}")
            else:
                proposal.state = "awaiting_approval"
                self._save()
            return proposal

    def approve(self, proposal_id: str, user: str) -> Proposal:
        with self.lock:
            proposal = self.proposals[proposal_id]
            if proposal.state != "awaiting_approval":
                raise ValueError(f"The proposal is {proposal.state}")
            if user in proposal.approvals:
                raise ValueError("A second, different person must approve")
            proposal.approvals.append(user)
            needed = 2 if self.policy.two_person else 1
            self.record(user, f"approved ({len(proposal.approvals)}/{needed})", proposal)
            self.on_event(proposal, "approval", {"user": user, "count": len(proposal.approvals), "needed": needed})
            if len(proposal.approvals) >= needed:
                self._start(proposal, user)
            else:
                self._save()
            return proposal

    def decline(self, proposal_id: str, user: str, reason: str = "") -> Proposal:
        with self.lock:
            proposal = self.proposals[proposal_id]
            if proposal.state == "awaiting_approval":
                proposal.state, proposal.detail = "declined", reason
                proposal.finished_at = now_iso()
                self.record(user, "declined", proposal, reason=reason)
                self.on_event(proposal, "declined", {"user": user, "reason": reason})
                self._save()
            return proposal

    def _start(self, proposal: Proposal, actor: str):
        proposal.state, proposal.executed_by = "executing", actor
        self._save()
        if self.run_async:
            threading.Thread(target=self._execute, args=(proposal, actor), daemon=True).start()
        else:
            self._execute(proposal, actor)

    def _precondition(self, proposal: Proposal) -> str | None:
        if self.current_rev() != proposal.rev:
            return "the topology changed since this was proposed"
        kind = self.kind_of(proposal.target)
        if kind is None:
            return f"{proposal.target} is not in the topology"
        if kind not in self.actions[proposal.action].target_kinds:
            return f"{proposal.action} cannot act on a {kind}"
        if proposal.target in self._busy:
            return f"another action is running on {proposal.target}"
        return None

    def _execute(self, proposal: Proposal, actor: str):
        problem = self._precondition(proposal)
        if problem:
            proposal.state, proposal.detail, proposal.finished_at = "rejected", problem, now_iso()
            self.record(actor, "rejected", proposal, reason=problem)
            self.on_event(proposal, "action", {"state": "rejected", "detail": problem})
            self._save()
            return
        self._busy.add(proposal.target)
        proposal.executed_at = now_iso()
        self.on_event(proposal, "action", {"state": "executing", "by": actor})
        try:
            proposal.detail = self.actions[proposal.action].apply(proposal.target) or ""
            verified = self.verify(proposal)
            proposal.state = "verified" if verified else "unverified"
            if not verified:
                proposal.detail = (proposal.detail + "; " if proposal.detail else "") + \
                    "symptoms did not clear; escalated to a person"
        except Exception as error:  # noqa: BLE001 - a failed action is reported, not raised
            proposal.state, proposal.detail = "failed", f"{type(error).__name__}: {error}"
        finally:
            self._busy.discard(proposal.target)
            proposal.finished_at = now_iso()
            self.record(actor, proposal.state, proposal, detail=proposal.detail)
            self.on_event(proposal, "verify", {"state": proposal.state, "detail": proposal.detail})
            self._save()
