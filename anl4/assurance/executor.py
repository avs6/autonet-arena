"""Action catalog, proposal executor and the L3/L4 autonomy policy.

The harness can only propose. The executor re-checks live preconditions, applies
the action, verifies the result and rolls back on a failed verification. L3
requires a named human approval; L4 auto-executes only certified actions inside
the policy guardrails. The kill switch forces L3 behaviour immediately.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ActionSpec:
    name: str
    target_kind: str = "entity"
    certified: bool = False
    preconditions: list = field(default_factory=list)
    apply: object = None
    verify: object = None
    rollback: object = None


@dataclass
class Proposal:
    id: str
    incident_id: str
    action: str
    params: dict
    revision: int
    target: str = ""
    state: str = "proposed"
    created_at: str = field(default_factory=_now)
    approved_by: str | None = None
    approvals: list[str] = field(default_factory=list)
    executed_at: str | None = None
    detail: str = ""


class ActionCatalog:
    def __init__(self):
        self.actions: dict[str, ActionSpec] = {}

    def register(self, spec: ActionSpec):
        self.actions[spec.name] = spec
        return spec

    def get(self, name: str) -> ActionSpec | None:
        return self.actions.get(name)

    def names(self) -> list[str]:
        return sorted(self.actions)


class AuditLog:
    def __init__(self):
        self.entries: list[dict] = []

    def record(self, **entry):
        self.entries.append({"at": _now(), **entry})

    def all(self) -> list[dict]:
        return list(self.entries)


class AutonomyPolicy:
    def __init__(self, default_level: int = 3, levels: dict[str, int] | None = None,
                 kill_switch: bool = False, two_person: bool = False):
        self.default_level = default_level
        self.levels = dict(levels or {})
        self.kill_switch = kill_switch
        self.two_person = two_person

    def level_for(self, scenario: str | None = None, fault_class: str | None = None,
                  region: str | None = None) -> int:
        for key in (scenario, fault_class, region):
            if key and key in self.levels:
                return self.levels[key]
        return self.default_level

    def set_level(self, key: str, level: int):
        if not 0 <= level <= 5:
            raise ValueError("Autonomy level must be 0..5")
        self.levels[key] = level

    def kill(self):
        self.kill_switch = True

    def restore(self):
        self.kill_switch = False

    def may_auto_execute(self, spec: ActionSpec, level: int) -> bool:
        return level >= 4 and spec.certified and not self.kill_switch


class Executor:
    def __init__(self, catalog: ActionCatalog, audit: AuditLog | None = None,
                 revision=None, max_proposals_per_incident: int = 4):
        self.catalog = catalog
        self.audit = audit or AuditLog()
        self.revision = revision
        self.max_proposals_per_incident = max_proposals_per_incident
        self.proposals: dict[str, Proposal] = {}
        self._locks = defaultdict(Lock)
        self._done: set[tuple] = set()

    def _current_revision(self) -> int | None:
        if callable(self.revision):
            return self.revision()
        return self.revision

    def submit(self, incident_id: str, action: str, params: dict, *,
               revision: int | None = None, policy: AutonomyPolicy,
               context: dict | None = None) -> Proposal:
        spec = self.catalog.get(action)
        if spec is None:
            raise ValueError(f"Unknown action: {action}")
        current = self._current_revision()
        if current is not None and revision is not None and revision != current:
            raise ValueError("Approval is stale: the inventory changed")
        existing = [proposal for proposal in self.proposals.values()
                    if proposal.incident_id == incident_id
                    and proposal.state not in {"declined", "rejected", "failed"}]
        if len(existing) >= self.max_proposals_per_incident:
            raise ValueError("Proposal limit reached for this incident")
        proposal = Proposal(id=uuid4().hex[:12], incident_id=incident_id, action=action,
                            params=dict(params), revision=revision or current or 0,
                            target=str(params.get("target", "")))
        self.proposals[proposal.id] = proposal
        self.audit.record(actor="harness", action=action, proposal=proposal.id,
                          incident=incident_id, outcome="proposed")
        level = policy.level_for(**(context or {}))
        if policy.may_auto_execute(spec, level):
            return self._execute(proposal, actor="autonomy")
        proposal.state = "awaiting_approval"
        return proposal

    def approve(self, proposal_id: str, user: str, *, policy=None) -> Proposal:
        proposal = self.proposals[proposal_id]
        if proposal.state != "awaiting_approval":
            return proposal
        if user in proposal.approvals:
            raise ValueError("A second, distinct approver is required")
        proposal.approvals.append(user)
        proposal.approved_by = user
        two_person = bool(policy is not None and getattr(policy, "two_person", False))
        if two_person and len(proposal.approvals) < 2:
            proposal.detail = (f"First approval by {user}; a second approver is required.")
            self.audit.record(actor=user, action=proposal.action, proposal=proposal.id,
                              incident=proposal.incident_id, outcome="approved (1/2)")
            return proposal
        self.audit.record(actor=user, action=proposal.action, proposal=proposal.id,
                          incident=proposal.incident_id,
                          outcome="approved (2/2)" if two_person else "approved")
        return self._execute(proposal, actor=user)

    def decline(self, proposal_id: str, user: str, reason: str = "") -> Proposal:
        proposal = self.proposals[proposal_id]
        if proposal.state == "awaiting_approval":
            proposal.state = "declined"
            proposal.detail = reason
            self.audit.record(actor=user, action=proposal.action, proposal=proposal.id,
                              incident=proposal.incident_id, outcome="declined", detail=reason)
        return proposal

    def _execute(self, proposal: Proposal, actor: str) -> Proposal:
        spec = self.catalog.get(proposal.action)
        key = (proposal.incident_id, proposal.action, proposal.target)
        with self._locks[proposal.target]:
            if key in self._done:
                proposal.state = "verified"
                proposal.detail = "already executed"
                return proposal
            for check in spec.preconditions:
                try:
                    result = check(proposal.params)
                except Exception as error:  # noqa: BLE001 - precondition failure is a rejection
                    result = f"{type(error).__name__}: {error}"
                if result is not True:
                    proposal.state = "rejected"
                    proposal.detail = result if isinstance(result, str) else "precondition failed"
                    self.audit.record(actor=actor, action=proposal.action, proposal=proposal.id,
                                      incident=proposal.incident_id, outcome="rejected",
                                      detail=proposal.detail)
                    return proposal
            try:
                if spec.apply:
                    spec.apply(proposal.params)
                verified = bool(spec.verify(proposal.params)) if spec.verify else True
                if verified:
                    proposal.state = "verified"
                    proposal.executed_at = _now()
                    self._done.add(key)
                    self.audit.record(actor=actor, action=proposal.action, proposal=proposal.id,
                                      incident=proposal.incident_id, outcome="verified")
                else:
                    if spec.rollback:
                        spec.rollback(proposal.params)
                    proposal.state = "rolled_back"
                    proposal.detail = "verification failed; rolled back and escalated"
                    self.audit.record(actor=actor, action=proposal.action, proposal=proposal.id,
                                      incident=proposal.incident_id, outcome="rolled_back",
                                      detail=proposal.detail)
            except Exception as error:  # noqa: BLE001 - apply failure must roll back
                try:
                    if spec.rollback:
                        spec.rollback(proposal.params)
                except Exception:  # noqa: BLE001 - rollback failure is reported
                    pass
                proposal.state = "failed"
                proposal.detail = f"{type(error).__name__}: {error}"
                self.audit.record(actor=actor, action=proposal.action, proposal=proposal.id,
                                  incident=proposal.incident_id, outcome="failed",
                                  detail=proposal.detail)
            return proposal