"""The running system: one object that owns every service and the loops between them.

    telemetry loop:  Lab -> Collector -> SignalStore -> detectors -> Correlator -> IncidentStore
    incident opened: (after a short settle) harnesses run through the ToolGateway -> findings, proposals
    proposals:       Executor (policy, approval, apply, verify from telemetry)
    faults:          FaultEngine -> answer key only
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from anl4.auth.store import UserStore
from anl4.config import CONFIG, OperatorSettings, load_settings, save_settings
from anl4.detection.correlator import Correlator
from anl4.detection.detectors import evaluate
from anl4.executor.actions import build_actions
from anl4.executor.core import Executor, Policy, Proposal
from anl4.faults.engine import FaultEngine
from anl4.harness.contract.v1 import (Budget, HarnessResult, IncidentEnvelope, PolicyHint, Scope, Symptom,
                                      ToolEndpoint)
from anl4.harness.gateway import GatewayClient, Provider, ToolGateway
from anl4.harness.ladder import build as build_ladder
from anl4.harness.registry import HarnessRegistry
from anl4.harness.tools import SPECS, Tools
from anl4.incidents.store import Incident, IncidentStore
from anl4.lab.deployer import Lab
from anl4.scoring.score import leaderboard, score_run, trend_points
from anl4.telemetry.collector import Collector, SignalStore
from anl4.topology.generator import expand
from anl4.topology.models import Topology, TopologySpec
from anl4.topology.store import TopologyStore, entity_diff
from anl4.webhooks import ApprovalAlerts

SETTLE_S = 8
MAX_LOOKS = 4  # per incident: a symptom that comes and goes must not keep harnesses running
LADDER_AFTER_S = 8  # past the messages that follow an incident resolving
KEEP_LADDERS = 500
VERIFY_TIMEOUT_S = 90
SEVERITY = {"healthy": 0, "up": 0, "pending": 1, "degraded": 2, "down": 3}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Runtime:
    def __init__(self, *, start_loops: bool = True, base_url: str = "http://127.0.0.1:8184"):
        self.runtime_dir = CONFIG.runtime_dir  # kept, so a late thread still writes where this runtime began
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.base_url = base_url
        self.settings: OperatorSettings = load_settings()
        self.topologies = TopologyStore()
        self.signals = SignalStore()
        self.collector = Collector()
        self.incidents = IncidentStore()
        self.version = 0  # bumps whenever anything the UI shows changes
        self.changed = threading.Condition()
        self.correlator = Correlator(self.incidents, on_open=self._incident_opened,
                                     on_symptom=lambda *change: self.on_symptom(*change),
                                     on_resolve=self._keep_ladder if start_loops else lambda incident: None)
        self.faults = FaultEngine(Lab, self.topology, on_change=self.touch)
        self.registry = HarnessRegistry()
        self.users = UserStore(self.runtime_dir / "users.json")
        self.harness_runs: list[dict] = self._load_json("harness-runs.json", [])
        self.policy = Policy(level=self.settings.autonomy_level, two_person=self.settings.two_person)
        self.executor = Executor(build_actions(Lab, self.topology), self.policy,
                                 kind_of=self._kind_of, current_rev=lambda: (self.topology() or _NO_TOPOLOGY).rev,
                                 verify=self._verify, on_event=self._proposal_event)
        self.tools = Tools(self.topology, self.signals, Lab, audit=lambda: self.executor.audit,
                           revisions=self.topologies.revisions)
        handlers = self.tools.handlers()
        self.gateway = ToolGateway({spec.name: Provider(spec, handlers[spec.name]) for spec in SPECS})
        self.alerts = ApprovalAlerts(lambda: self.settings.alerts, self._alert_sent)
        self.job: dict | None = None
        self.started_at = now_iso()
        self.collector_error: str | None = None
        self._stop = threading.Event()
        if start_loops:
            threading.Thread(target=self._telemetry_loop, daemon=True, name="telemetry").start()

    # ---- small helpers -----------------------------------------------------------------
    def _load_json(self, name: str, default):
        path = self.runtime_dir / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def _save_json(self, name: str, data):
        path = self.runtime_dir / name
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data), encoding="utf-8")
        pending.replace(path)

    def touch(self):
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def wait_change(self, version: int, timeout: float) -> int:
        with self.changed:
            self.changed.wait_for(lambda: self.version != version, timeout)
            return self.version

    def topology(self) -> Topology | None:
        return self.topologies.current()

    def _kind_of(self, entity_id: str) -> str | None:
        topology = self.topology()
        return topology.get(entity_id).kind if topology and topology.has(entity_id) else None

    def save_settings(self, settings: OperatorSettings):
        self.settings = settings
        self.policy.level, self.policy.two_person = settings.autonomy_level, settings.two_person
        save_settings(settings)
        self.touch()

    # ---- telemetry ---------------------------------------------------------------------
    def _telemetry_loop(self):
        lab = None
        while not self._stop.is_set():
            started = time.monotonic()
            topology = self.topology()
            if topology is None or (self.job and self.job["state"] == "running"):
                time.sleep(1)
                continue
            try:
                lab = lab or Lab()
                sample = self.collector.collect(lab, topology)
                self.signals.push(sample)
                kinds = {entity.id: entity.kind for entity in topology.entities if entity.kind != "link"}
                firing = evaluate(kinds, [item for _, item in self.signals.history])
                self.firing = firing
                self.correlator.update(topology, firing)
                self.collector_error = None
            except Exception as error:  # noqa: BLE001 - keep sampling; report the failure
                self.collector_error = f"{type(error).__name__}: {error}"
                if lab:
                    lab.close()
                lab = None
            self.touch()
            time.sleep(max(0.2, CONFIG.telemetry_interval_s - (time.monotonic() - started)))

    firing: dict = {}

    def entity_status(self) -> dict[str, dict]:
        """Per-entity status for the UI: from signals, with active symptoms marked."""
        topology = self.topology()
        if topology is None:
            return {}
        result: dict[str, dict] = {}
        faulted = {entity_id for (_, entity_id) in self.firing}
        for entity in topology.entities:
            signal = self.signals.latest.get(entity.id)
            if signal is None:
                continue
            item = {key: value for key, value in signal.items() if key != "probes"}
            if entity.kind == "ue_block":
                item["ues"] = [{"imsi": probe["imsi"], "ip": probe["ip"], "status": probe["status"],
                                "latency_ms": probe["latency_ms"]} for probe in signal.get("probes", [])]
            if entity.id in faulted:
                item["status"] = "down" if item.get("status") == "down" else "degraded"
                item["symptoms"] = sorted(name for (name, entity_id) in self.firing if entity_id == entity.id)
            result[entity.id] = item
        # Roll up: a parent is as bad as its worst child (gNodeB, C-RAN, core, region).
        for entity in sorted(topology.entities, key=lambda e: -len(topology.ancestors(e.id))):
            status = result.get(entity.id, {}).get("status")
            if status is None or entity.parent is None or entity.kind == "link":
                continue
            parent = result.setdefault(entity.parent, {"status": "healthy", "as_of": self.signals.at})
            if topology.get(entity.parent).kind in {"cran", "core", "region"}:
                if SEVERITY.get(status, 0) > SEVERITY.get(parent.get("status"), 0):
                    parent["status"] = "degraded" if status in {"down", "degraded"} else status
        return result

    def on_symptom(self, incident: Incident, symptom, state: str):
        """A symptom is new, returned or cleared. The console replaces this with the alarm event hub."""

    def ladder(self, incident: Incident) -> dict:
        """The signalling around an incident: as kept when it resolved, else from the logs that are left."""
        kept = self._load_json(f"ladders/{incident.id}.json", None)
        return kept or build_ladder(Lab, self.topology(), incident)

    def _keep_ladder(self, incident: Incident):
        """Container logs do not outlive a redeploy, so keep the messages once the incident is over."""
        def keep():
            folder = self.runtime_dir / "ladders"
            folder.mkdir(exist_ok=True)
            self._save_json(f"ladders/{incident.id}.json", build_ladder(Lab, self.topology(), incident))
            for old in sorted(folder.glob("*.json"), key=lambda path: path.stat().st_mtime)[:-KEEP_LADDERS]:
                old.unlink()
        timer = threading.Timer(LADDER_AFTER_S, keep)
        timer.daemon = True
        timer.start()

    def mark_alarm(self, incident: Incident, symptom, change: str, user: str, system: str, by: str) -> bool:
        """A person acknowledges, unacknowledges or clears an alarm. False if it already was. `by` is who
        signed in, kept when the calling system names someone else as `user`."""
        with self.incidents.lock:
            done = {"acknowledged": symptom.ack is not None, "unacknowledged": symptom.ack is None,
                    "cleared_by_person": symptom.cleared is not None or not symptom.active}[change]
            if done:
                return False
            mark = {"user": user, "system": system, "at": now_iso()}
            if change == "cleared_by_person":
                symptom.cleared = mark
            else:
                symptom.ack = mark if change == "acknowledged" else None
            incident.event("alarm", type=symptom.type, entity_id=symptom.entity_id, state=change, user=user,
                           system=system, **({"by": by} if by != user else {}))
            self.incidents.save()
            self.on_symptom(incident, symptom, change)
        self.touch()
        return True

    # ---- incidents and harnesses -------------------------------------------------------
    def _incident_opened(self, incident: Incident):
        solo = self.faults.solo_harness()
        harnesses = [solo] if solo else list(self.settings.harnesses_on_open)
        if harnesses:
            threading.Thread(target=self._investigate_all, args=(incident, harnesses), daemon=True).start()

    def _investigate_all(self, incident: Incident, harnesses: list[str]):
        """Run every harness; those that found nothing look again when telemetry adds a symptom. Some faults
        show late: a UPF takes about 10 s to notice that its SMF is gone."""
        waiting = list(harnesses)
        for _ in range(MAX_LOOKS):
            time.sleep(SETTLE_S)
            seen = self._symptoms_raised(incident)
            for name in list(waiting):
                try:
                    if self.run_harness(incident.id, name, propose=name == harnesses[0])["findings"]:
                        waiting.remove(name)
                except Exception as error:  # noqa: BLE001 - recorded on the run
                    self.incident_event(incident.id, "harness_failed", harness=name, error=str(error))
            version = self.version
            while waiting and incident.status == "open" and self._symptoms_raised(incident) == seen:
                version = self.wait_change(version, 5)
            if not waiting or incident.status != "open":
                return

    def _symptoms_raised(self, incident: Incident) -> int:
        with self.incidents.lock:
            return sum(event["kind"] == "symptom" and event.get("state") in ("new", "returned")
                       for event in incident.timeline)

    def incident_event(self, incident_id: str, kind: str, **data):
        incident = self.incidents.get(incident_id)
        if incident:
            with self.incidents.lock:
                incident.event(kind, **data)
                self.incidents.save()
            self.touch()

    def allowed_scope(self, scope: str) -> set[str]:
        topology = self.topology()
        cran = topology.cran_of(scope)
        if cran is None:
            return {entity.id for entity in topology.entities}
        return ({entity.id for entity in topology.subtree(cran.id)}
                | {entity.id for entity in topology.subtree("core")})

    def envelope(self, incident: Incident, token: str | None) -> IncidentEnvelope:
        topology = self.topology()
        cran = topology.cran_of(incident.scope)
        scope_ids = [incident.scope] + ([cran.id] if cran and cran.id != incident.scope else [])
        budget = Budget(wall_seconds=180, max_tool_calls=25)
        deadline = max(datetime.fromisoformat(incident.opened_at).timestamp() + 300, time.time() + budget.wall_seconds)
        return IncidentEnvelope(
            incident_id=incident.id, opened_at=incident.opened_at,
            deadline=datetime.fromtimestamp(deadline, timezone.utc).isoformat(),
            symptoms=[Symptom(symptom_id=f"s{index}", type=s.type, entity_id=s.entity_id, first_seen=s.first_seen,
                              count=s.count, detail=s.detail) for index, s in enumerate(incident.symptoms)],
            scope=Scope(entity_ids=scope_ids),
            tool_endpoint=ToolEndpoint(url=f"{self.base_url}/mcp", http_fallback_url=f"{self.base_url}/api/tools",
                                       token=token or "", expires_at=now_iso()) if token else None,
            budget=budget,
            policy_hint=PolicyHint(proposable_actions=sorted(self.executor.actions), max_proposals=2))

    def run_harness(self, incident_id: str, name: str, propose: bool = True) -> dict:
        incident = self.incidents.get(incident_id)
        if incident is None:
            raise KeyError(incident_id)
        adapter = self.registry.adapter(name)
        token = self.gateway.issue(incident.id, self.allowed_scope(incident.scope), max_calls=25, ttl_s=300)
        envelope = self.envelope(incident, token)
        run = {"id": f"hr-{uuid4().hex[:8]}", "incident_id": incident.id, "harness": name,
               "started_at": now_iso(), "status": "running", "events": [], "tool_calls": 0}
        self.harness_runs.append(run)
        self.incident_event(incident.id, "harness_started", harness=name, run=run["id"])
        with self.incidents.lock:
            incident.runs.append(run["id"])

        def emit(kind, data):
            run["events"].append({"at": now_iso(), "type": kind, "data": data})
            if kind == "tool":
                run["tool_calls"] += 1
                self.incident_event(incident.id, "tool", harness=name, tool=data.get("tool"),
                                     params=data.get("params"), status=data.get("status"))

        started = time.monotonic()
        try:
            result = HarnessResult.model_validate(adapter.investigate(envelope, GatewayClient(self.gateway, token), emit))
        except Exception as error:  # noqa: BLE001 - a crashing harness is a failed run
            result = HarnessResult(status="failed", summary=f"{type(error).__name__}: {error}")
        finally:
            self.gateway.revoke(token)
        run.update(status=result.status, finished_at=now_iso(), latency_s=round(time.monotonic() - started, 1),
                   summary=result.summary, findings=[f.model_dump() for f in result.findings],
                   proposals=[p.model_dump() for p in result.proposals])
        self._save_json("harness-runs.json", self.harness_runs[-1000:])
        finding = run["findings"][0] if run["findings"] else None
        self.incident_event(incident.id, "finding" if finding else "harness_done", harness=name,
                             status=result.status, finding=finding, summary=result.summary)
        if finding and incident.finding is None:
            with self.incidents.lock:
                incident.finding = {**finding, "harness": name}
                incident.diagnosed_at = now_iso()
                self.incidents.save()
        if propose and incident.status == "open":
            for proposal in result.proposals[:2]:
                try:
                    self.executor.submit(incident.id, proposal.action, str(proposal.params.get("target", "")),
                                         source=name, rationale=proposal.rationale)
                except ValueError as error:
                    self.incident_event(incident.id, "proposal_rejected", harness=name, error=str(error))
        self.touch()
        return run

    def console_link(self, incident_id: str = "") -> str:
        return f"{self.settings.alerts.console_url or self.base_url}/#/incidents/{incident_id}".rstrip("/")

    def _alert_sent(self, incident_id: str, ok: bool, detail: str):
        self.incident_event(incident_id, "alert", state="sent" if ok else "failed", detail=detail)

    def _approval_alert(self, proposal: Proposal, kind: str, data: dict, incident: Incident):
        """Tell people that a fix waits for them, then what was decided."""
        topology = self.topology()
        where = topology.get(proposal.target).name if topology and topology.has(proposal.target) else proposal.target
        fix, finding = f"{proposal.action} on {where}", (incident.finding or {}).get("summary")
        if kind == "proposal" and not self.policy.auto(self.executor.actions[proposal.action]):
            title, lines = f"Approval needed: {fix}", [finding or proposal.rationale or "No diagnosis recorded.",
                                                       f"Proposed by the {proposal.source} harness. Nothing runs until a person approves it."]
        elif kind == "approval" and data["count"] < data["needed"]:
            title, lines = f"One more approval needed: {fix}", [f"{data['user']} approved. A second person has to approve too."]
        elif kind == "approval":
            title, lines = f"Approved: {fix}", [f"{data['user']} approved it and it is running now."]
        elif kind == "declined":
            title, lines = f"Declined: {fix}", [f"{data['user']} declined it{': ' + data['reason'] if data.get('reason') else '.'}"]
        else:
            return
        self.alerts.send(incident.id, title, lines, self.console_link(incident.id))

    def _proposal_event(self, proposal: Proposal, kind: str, data: dict):
        if kind == "verify" and proposal.state == "verified":
            # The fix worked: the injected faults it repaired are no longer active.
            threading.Thread(target=self.faults.repaired, args=(proposal.target, proposal.action),
                             daemon=True).start()
        incident = self.incidents.get(proposal.incident_id)
        if incident:
            with self.incidents.lock:
                if kind == "proposal" and proposal.id not in incident.proposals:
                    incident.proposals.append(proposal.id)
                incident.event(kind, proposal=proposal.id, action=proposal.action, target=proposal.target, **data)
                self.incidents.save()
            self._approval_alert(proposal, kind, data, incident)
        self.touch()

    def _verify(self, proposal: Proposal) -> bool:
        """The action worked if every symptom of the incident clears within the timeout."""
        deadline = time.monotonic() + VERIFY_TIMEOUT_S
        clear_since = None
        time.sleep(4)
        while time.monotonic() < deadline:
            incident = self.incidents.get(proposal.incident_id)
            if incident is None:
                return False
            if incident.status != "open" or all(not symptom.active for symptom in incident.symptoms):
                clear_since = clear_since or time.monotonic()
                if time.monotonic() - clear_since >= 4:
                    return True
            else:
                clear_since = None
            time.sleep(2)
        return False

    # ---- deployment jobs ---------------------------------------------------------------
    def apply_spec(self, spec: TopologySpec) -> dict:
        if self.job and self.job["state"] == "running":
            raise ValueError("A deployment is already running")
        topology = expand(spec)
        self.job = {"id": f"job-{uuid4().hex[:6]}", "kind": "apply", "state": "running", "spec": spec.name,
                    "started_at": now_iso(), "events": [],
                    "diff": entity_diff(self.topology(), topology)}

        def event(message):
            self.job["events"].append({"at": now_iso(), "message": message})
            self.touch()

        def work():
            try:
                saved = self.topologies.save(topology)
                with Lab() as lab:
                    lab.apply(saved, on_event=event)
                self.topologies.set_current(saved)
                self.signals.history.clear()
                self.job.update(state="done", rev=saved.rev)
            except Exception as error:  # noqa: BLE001
                self.job.update(state="failed", error=f"{type(error).__name__}: {error}")
            self.job["finished_at"] = now_iso()
            self.touch()

        threading.Thread(target=work, daemon=True).start()
        return self.job

    def tear_down(self) -> dict:
        if self.job and self.job["state"] == "running":
            raise ValueError("A deployment is already running")
        self.job = {"id": f"job-{uuid4().hex[:6]}", "kind": "down", "state": "running", "started_at": now_iso(),
                    "events": []}

        def work():
            try:
                self.faults.clear_all()
            except Exception:  # noqa: BLE001
                pass
            try:
                with Lab() as lab:
                    lab.down(lambda message: self.job["events"].append({"at": now_iso(), "message": message}))
                self.topologies.set_current(None)
                self.signals.history.clear()
                self.signals.latest = {}
                self.job["state"] = "done"
            except Exception as error:  # noqa: BLE001
                self.job.update(state="failed", error=str(error))
            self.job["finished_at"] = now_iso()
            self.touch()

        threading.Thread(target=work, daemon=True).start()
        return self.job

    # ---- scoring -----------------------------------------------------------------------
    def report(self, run_id: str) -> dict:
        run = self.faults.runs[run_id]
        topology = self.topology()
        if topology is None:
            raise ValueError("No topology is deployed")
        return score_run(asdict(run), [asdict(item) for item in self.incidents.list()],
                         [asdict(item) for item in self.executor.proposals.values()], self.harness_runs, topology)

    def trends(self, days: int) -> list[dict]:
        """Every scored fault of the last `days`, from ended runs. Runs an operator cut short do not count."""
        since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        if self.topology() is None:
            return []
        return trend_points([self.report(run.id) for run in self.faults.list_runs()
                             if not run.open and run.injections and run.ended_at >= since
                             and not run.params.get("aborted")], since)

    def leaderboard(self) -> list[dict]:
        """Harnesses ranked per fault program, from runs where one harness worked alone."""
        if self.topology() is None:
            return []
        return leaderboard([self.report(run.id) for run in self.faults.list_runs() if not run.open
                            and run.params.get("harness") and not run.params.get("aborted")])

    def quiet(self) -> bool:
        return not self.incidents.open() and not any(
            run["status"] == "running" and run["started_at"] >= self.started_at for run in self.harness_runs)

    def start_match(self, harnesses: list[str], **program) -> dict:
        unknown = [name for name in harnesses if name not in self.registry.names()]
        if unknown:
            raise ValueError(f"No such harness: {', '.join(unknown)}")
        return self.faults.start_match(harnesses, self.quiet, **program)


class _NoTopology:
    rev = 0


_NO_TOPOLOGY = _NoTopology()
