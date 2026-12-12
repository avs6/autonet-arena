"""Expo show service: storylines, live direction, recording and replay.

One service drives both screens. The show page only reads `/api/show/state`;
the director page posts commands. Recordings are self-contained snapshots, so
replay needs the console but not Docker, models or the lab.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from anl4.assurance.chaos import DEFAULT_EXPECTED_ACTIONS, AnswerKey
from anl4.assurance.evaluation import score_incident
from anl4.assurance.incidents import Symptom
from anl4.show import storylines

ROOT = Path(__file__).resolve().parents[2]
SHOW_RUNTIME = ROOT / ".anl4-runtime" / "show"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Stopped(Exception):
    """Raised inside the runner when the director stops the scene."""


class ShowService:
    def __init__(self, runtime, *, injector_factory=None, status_fn=None,
                 replay_fn=None, directory=None):
        self.runtime = runtime
        self.directory = Path(directory) if directory else SHOW_RUNTIME
        self.directory.mkdir(parents=True, exist_ok=True)
        self.injector_factory = injector_factory or self._default_injector
        self.status_fn = status_fn or self._default_status
        self.replay_fn = replay_fn or self._default_replay
        self.lock = asyncio.Lock()
        self.status = "idle"
        self.mode = "live"
        self.storyline = None
        self.step_index = -1
        self.rate = 1.0
        self.loop = False
        self.started_at: str | None = None
        self._started_monotonic = 0.0
        self._task: asyncio.Task | None = None
        self._stop_requested = False
        self._advance = asyncio.Event()
        self._injector = None
        self._answer = AnswerKey()
        self._injections: dict[str, dict] = {}
        self._incident_injections: dict[str, object] = {}
        self._scorecards: list[dict] = []
        self._messages: list[dict] = []
        self._events: list[dict] = []
        self._comparison: dict | None = None
        self._reports: list[dict] = []
        self._recording: dict | None = None
        self._replay: dict | None = None
        self._lab_cache = (0.0, {})

    # ------------------------------------------------------------------ wiring
    def _default_injector(self):
        from anl4.assurance.injectors import ManagedInjector
        assurance = self.runtime.assurance
        design = assurance.design()
        if design is None:
            raise RuntimeError("No managed deployment is saved")
        return ManagedInjector(design, stack=assurance.stack)

    def _default_status(self) -> dict:
        cached_at, cached = self._lab_cache
        if cached and time.monotonic() - cached_at < 3:
            return dict(cached)
        try:
            data = self.runtime.tmf.status()
            summary = data.get("summary", {})
            lab = {"available": bool(data.get("available")),
                   "probes_ok": int(summary.get("probes_ok", 0)),
                   "ues": int(summary.get("ues", 0)),
                   "gnbs": {key: {"healthy": int(item.get("healthy", 0)),
                                  "expected": int(item.get("expected", 0)),
                                  "status": item.get("status", "")}
                            for key, item in (data.get("gnbs") or {}).items()}}
        except Exception:  # noqa: BLE001 - the show must survive a missing lab
            lab = {"available": False, "probes_ok": 0, "ues": 0, "gnbs": {}}
        self._lab_cache = (time.monotonic(), lab)
        return dict(lab)

    def _default_replay(self, incident_id: str, harnesses: list[str]) -> dict:
        from anl4.harness.replay import run_replay
        assurance = self.runtime.assurance
        incident = assurance.store.get(incident_id)
        if incident is None:
            return {"error": "unknown incident"}
        return run_replay(self.runtime.harness_registry, self.runtime.harness_gateway,
                          incident, harnesses,
                          base_url=os.environ.get("ANL4_SHOW_BASE_URL", "http://127.0.0.1:8184"),
                          runs=getattr(self.runtime, "harness_runs", None))

    # ------------------------------------------------------------------ public
    def catalog(self) -> list[dict]:
        return [storyline.as_dict() for storyline in storylines.STORYLINES.values()]

    def recordings(self) -> list[dict]:
        items = []
        for path in sorted(self.directory.glob("*.json"),
                           key=lambda item: item.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            items.append({"run_id": data.get("run_id", path.stem),
                          "storyline": data.get("storyline"),
                          "title": data.get("title"),
                          "started_at": data.get("started_at"),
                          "finished_at": data.get("finished_at"),
                          "duration_s": data.get("duration_s"),
                          "steps": len(data.get("events", []))})
        return items[:50]

    def recording(self, run_id: str) -> dict | None:
        if not run_id or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in run_id):
            return None
        path = self.directory / f"{run_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def snapshot(self) -> dict:
        if self.mode in {"replay", "replay-complete", "replay-stopped"}:
            return self._replay_snapshot()
        return {
            "status": self.status,
            "mode": "live",
            "rate": self.rate,
            "loop": self.loop,
            "storyline": self.storyline.as_dict() if self.storyline else None,
            "step": self.step_index,
            "elapsed": round(time.monotonic() - self._started_monotonic, 1)
            if self.started_at else 0.0,
            "lab": self.status_fn(),
            "incidents": self._incidents(),
            "proposals": self._proposals(),
            "scorecards": list(self._scorecards),
            "comparison": self._comparison,
            "reports": list(self._reports),
            "messages": self._messages[-14:],
            "recording": self._recording["run_id"] if self._recording else None,
        }

    async def start(self, storyline_id: str, *, mode: str = "live",
                    recording_id: str | None = None, rate: float = 1.0,
                    loop: bool = False) -> dict:
        await self.stop()
        async with self.lock:
            self.rate = max(0.1, min(20.0, float(rate)))
            self.loop = bool(loop)
            self._stop_requested = False
            if mode == "replay":
                record = self.recording(recording_id) if recording_id else None
                if record is None:
                    available = self.recordings()
                    record = self.recording(available[0]["run_id"]) if available else None
                if record is None:
                    raise ValueError("No recording to replay")
                self.mode = "replay"
                self.status = "replay"
                try:
                    self.storyline = storylines.get(record.get("storyline", ""))
                except KeyError:
                    self.storyline = None
                self._replay = {"run_id": record.get("run_id"),
                                "events": record.get("events", []), "index": -1}
                self.step_index = -1
                self._task = asyncio.create_task(self._play_replay())
                return self.snapshot()
            storyline = storylines.get(storyline_id)
            problems = storylines.validate(storyline)
            if problems:
                raise ValueError("; ".join(problems))
            await asyncio.to_thread(self._clear, False)
            self._prepare_live(storyline)
            self.mode = "live"
            self.status = "playing"
            self._task = asyncio.create_task(self._play_live())
            return self.snapshot()

    async def stop(self) -> dict:
        task = self._task
        self._stop_requested = True
        self._advance.set()
        if task is not None and not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=20)
            except Exception:  # noqa: BLE001 - stopping must not fail
                task.cancel()
        self._task = None
        try:
            await asyncio.to_thread(self._clear, False)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
        if self.mode in {"replay", "replay-complete"}:
            self.status = "replay-stopped"
        else:
            self.status = "idle"
        self._save_recording()
        return self.snapshot()

    def skip(self) -> dict:
        self._advance.set()
        return self.snapshot()

    # ------------------------------------------------------------------ runner
    def _prepare_live(self, storyline) -> None:
        self.storyline = storyline
        self.step_index = -1
        self.started_at = _now()
        self._started_monotonic = time.monotonic()
        self._injections = {}
        self._incident_injections = {}
        self._scorecards = []
        self._messages = []
        self._events = []
        self._comparison = None
        self._reports = []
        self._answer = AnswerKey()
        self._lab_cache = (0.0, {})
        self._injector = self.injector_factory()
        self._recording = {"run_id": uuid4().hex[:10], "storyline": storyline.id,
                           "title": storyline.title, "started_at": self.started_at,
                           "rate": self.rate, "events": []}

    async def _play_live(self) -> None:
        try:
            while True:
                await self._play_steps()
                self._save_recording()
                if not self.loop or self._stop_requested:
                    break
                self._message("Attract loop: the scene restarts shortly.")
                await self._dwell(10)
                await asyncio.to_thread(self._clear, False)
                self._prepare_live(self.storyline)
            if not self._stop_requested:
                self.status = "complete"
        except _Stopped:
            self.status = "stopped"
        except Exception as error:  # noqa: BLE001 - the wall must show, not crash
            self.status = "failed"
            self._message(f"Scene failed: {type(error).__name__}: {error}")
        finally:
            self._save_recording()

    async def _play_steps(self) -> None:
        for index, step in enumerate(self.storyline.steps):
            if self._stop_requested:
                raise _Stopped
            self.step_index = index
            self._message(f"{step.title}. {step.detail}")
            result = await asyncio.to_thread(self._execute, step)
            await asyncio.to_thread(self._emit, step, result)
            await self._dwell(step.seconds)

    async def _play_replay(self) -> None:
        replay = self._replay or {}
        events = replay.get("events", [])
        start = time.monotonic()
        try:
            for index, event in enumerate(events):
                if self._stop_requested:
                    raise _Stopped
                target = float(event.get("elapsed", 0)) / max(self.rate, 0.1)
                delay = target - (time.monotonic() - start)
                if delay > 0:
                    self._advance.clear()
                    try:
                        await asyncio.wait_for(self._advance.wait(), timeout=delay)
                    except asyncio.TimeoutError:
                        pass
                replay["index"] = index
                self.step_index = int(event.get("step", index))
            if not self._stop_requested:
                self.status = "replay-complete"
        except _Stopped:
            self.status = "replay-stopped"

    async def _dwell(self, seconds: float) -> None:
        wait = max(0.0, float(seconds) / max(self.rate, 0.1))
        self._advance.clear()
        if wait:
            try:
                await asyncio.wait_for(self._advance.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass
        if self._stop_requested:
            raise _Stopped

    # ------------------------------------------------------------------ actions
    def _execute(self, step) -> dict:
        handler = getattr(self, f"_do_{step.action}", None)
        if handler is None:
            raise ValueError(f"Unknown show action: {step.action}")
        return handler(step.params) or {}

    def _do_wait(self, params: dict) -> dict:
        return {}

    def _do_autonomy(self, params: dict) -> dict:
        assurance = self.runtime.assurance
        policy = assurance.policy
        if "default_level" in params:
            policy.default_level = int(params["default_level"])
        for key, level in (params.get("levels") or {}).items():
            policy.set_level(str(key), int(level))
        if "kill_switch" in params:
            policy.kill_switch = bool(params["kill_switch"])
        assurance.save()
        return {"autonomy": {"default_level": policy.default_level,
                             "levels": dict(policy.levels),
                             "kill_switch": policy.kill_switch}}

    def _do_inject(self, params: dict) -> dict:
        fault = str(params["fault"])
        assurance = self.runtime.assurance
        records = []
        for target in params.get("targets", []):
            target = str(target)
            injection = self._answer.record(
                fault, target, ttl_s=180.0,
                expected_action=DEFAULT_EXPECTED_ACTIONS.get(fault))
            self._injector.apply(fault, target)
            record = {"injection": injection, "fault": fault, "target": target,
                      "incidents": []}
            self._injections[injection.id] = record
            records.append(record)
        if params.get("correlate") and records:
            symptoms = [Symptom("probe_failure", record["target"], detail=fault)
                        for record in records]
            incidents = assurance.observe(symptoms) or []
            for incident in incidents:
                for record in records:
                    if record["target"] in incident.scope_ids:
                        record["incidents"].append(incident.id)
                        self._incident_injections.setdefault(incident.id, record["injection"])
        else:
            for record in records:
                incident = assurance.store.open(
                    record["target"],
                    [Symptom("probe_failure", record["target"], detail=fault)])
                record["incidents"].append(incident.id)
                self._incident_injections.setdefault(incident.id, record["injection"])
        assurance.save()
        return {"injected": [{"target": record["target"], "incidents": record["incidents"]}
                             for record in records]}

    def _do_propose(self, params: dict) -> dict:
        assurance = self.runtime.assurance
        action = str(params["action"])
        context = dict(params.get("context") or {})
        proposals = []
        for target in params.get("targets", []):
            target = str(target)
            incident_id = self._incident_for(target)
            if incident_id is None:
                proposals.append({"target": target, "error": "no open incident"})
                continue
            try:
                proposal = assurance.executor.submit(
                    incident_id, action, {"target": target},
                    policy=assurance.policy, context=context)
            except ValueError as error:
                proposals.append({"target": target, "error": str(error)})
                continue
            proposals.append({"target": target, "incident": incident_id,
                              "proposal": proposal.id, "state": proposal.state})
        assurance.save()
        return {"proposals": proposals}

    def _do_approve(self, params: dict) -> dict:
        assurance = self.runtime.assurance
        user = str(params.get("user") or "operator")
        approved = []
        for proposal in list(assurance.executor.proposals.values()):
            if proposal.state != "awaiting_approval":
                continue
            if proposal.incident_id not in self._incident_injections:
                continue
            result = assurance.executor.approve(proposal.id, user, policy=assurance.policy)
            approved.append({"proposal": proposal.id, "state": result.state})
        assurance.save()
        return {"approved": approved}

    def _do_clear(self, params: dict) -> dict:
        return self._clear(True)

    def _do_score(self, params: dict) -> dict:
        return {"scorecards": list(self._scorecards)}

    def _do_reset(self, params: dict) -> dict:
        self._clear(False)
        return {"reset": True}

    def _do_replay(self, params: dict) -> dict:
        incident_id = next(iter(self._incident_injections), None)
        if incident_id is None:
            return {"error": "no incident to investigate"}
        result = self.replay_fn(incident_id, list(params.get("harnesses") or ["rules"]))
        self._comparison = result
        return {"comparison": result}

    def _do_report(self, params: dict) -> dict:
        service = getattr(self.runtime, "reports", None)
        if service is None:
            return {"error": "the report service is not configured"}
        user = str(params.get("user") or "operator")
        reports = []
        for incident_id in self._incident_injections:
            try:
                report = service.build(incident_id, signed_by=user)
            except KeyError:
                continue
            reports.append({
                "incident_id": report["incident_id"], "scope": report["scope"],
                "fault_class": report["fault_class"],
                "digest": report["integrity"]["digest"],
                "signed_by": report["signed"]["by"],
                "runbook": (report.get("runbook") or {}).get("title"),
                "runbook_id": (report.get("runbook") or {}).get("id"),
                "learned": (report.get("learned_runbook") or {}).get("id"),
                "recommendations": report["recommendations"],
            })
        self._reports = reports
        return {"reports": reports}

    def _clear(self, score: bool) -> dict:
        assurance = getattr(self.runtime, "assurance", None)
        cleared = []
        scored: set[str] = set()
        for record in list(self._injections.values()):
            injection = record["injection"]
            fault, target = record["fault"], record["target"]
            try:
                if self._injector is not None:
                    self._injector.clear(fault, target)
            except Exception as error:  # noqa: BLE001 - a stuck fault must not block reset
                cleared.append({"target": target, "clear_error": str(error)})
            self._answer.clear(injection.id)
            for incident_id in record["incidents"]:
                incident = assurance.store.get(incident_id) if assurance else None
                if incident is None:
                    continue
                if incident.status == "open":
                    assurance.store.close(incident_id, "show scene cleared")
                if score and incident_id not in scored:
                    scored.add(incident_id)
                    proposals = [proposal for proposal in assurance.executor.proposals.values()
                                 if proposal.incident_id == incident_id]
                    incident.approved_by = next(
                        (proposal.approved_by for proposal in proposals
                         if proposal.approved_by), None)
                    actions = [proposal.action for proposal in proposals]
                    incident.scorecard = score_incident(
                        incident, injection,
                        expected_action=injection.expected_action, actions=actions)
                    self._scorecards.append({"incident": incident_id,
                                             "scope": incident.scope,
                                             **incident.scorecard})
            cleared.append({"target": target, "cleared": True})
        if assurance is not None:
            assurance.save()
        self._injections = {}
        return {"cleared": cleared}

    # ------------------------------------------------------------------ helpers
    def _incident_for(self, target: str) -> str | None:
        for record in self._injections.values():
            if record["target"] != target:
                continue
            for incident_id in record["incidents"]:
                incident = self.runtime.assurance.store.get(incident_id)
                if incident is not None and incident.status == "open":
                    return incident_id
            if record["incidents"]:
                return record["incidents"][0]
        return None

    def _incidents(self) -> list[dict]:
        assurance = getattr(self.runtime, "assurance", None)
        if assurance is None:
            return []
        ids = set(self._incident_injections)
        return [{"id": incident.id, "scope": incident.scope,
                 "scope_ids": list(incident.scope_ids), "status": incident.status,
                 "symptoms": len(incident.symptoms), "opened_at": incident.opened_at,
                 "closed_at": incident.closed_at, "scorecard": incident.scorecard}
                for incident in assurance.store.list() if incident.id in ids]

    def _proposals(self) -> list[dict]:
        assurance = getattr(self.runtime, "assurance", None)
        if assurance is None:
            return []
        ids = set(self._incident_injections)
        return [{"id": proposal.id, "incident_id": proposal.incident_id,
                 "action": proposal.action, "state": proposal.state,
                 "target": proposal.target, "detail": proposal.detail,
                 "approved_by": proposal.approved_by}
                for proposal in assurance.executor.proposals.values()
                if proposal.incident_id in ids]

    def _emit(self, step, result: dict) -> None:
        self._events.append({
            "step": self.step_index, "step_id": step.id, "title": step.title,
            "detail": step.detail, "at": _now(),
            "elapsed": round(time.monotonic() - self._started_monotonic, 1),
            "lab": self.status_fn(), "result": result,
            "incidents": self._incidents(), "proposals": self._proposals(),
            "scorecards": list(self._scorecards), "comparison": self._comparison,
            "reports": list(self._reports)})

    def _message(self, text: str) -> None:
        self._messages.append({"at": _now(), "text": text})

    def _replay_snapshot(self) -> dict:
        replay = self._replay or {}
        events = replay.get("events", [])
        index = replay.get("index", -1)
        current = events[index] if 0 <= index < len(events) else {}
        messages = [{"at": event.get("at"), "text": f"{event.get('title')}. {event.get('detail')}"}
                    for event in events[:max(0, index + 1)]][-14:]
        return {
            "status": self.status,
            "mode": "replay",
            "rate": self.rate,
            "loop": False,
            "storyline": self.storyline.as_dict() if self.storyline else None,
            "step": int(current.get("step", -1)) if current else -1,
            "elapsed": float(current.get("elapsed", 0)) if current else 0.0,
            "lab": current.get("lab", {}) if current else {},
            "incidents": current.get("incidents", []) if current else [],
            "proposals": current.get("proposals", []) if current else [],
            "scorecards": current.get("scorecards", []) if current else [],
            "comparison": current.get("comparison") if current else None,
            "reports": current.get("reports", []) if current else [],
            "messages": messages,
            "recording": replay.get("run_id"),
        }

    def _save_recording(self) -> None:
        if self._recording is None or not self._events:
            return
        record = dict(self._recording)
        record["finished_at"] = _now()
        record["duration_s"] = round(time.monotonic() - self._started_monotonic, 1)
        record["events"] = self._events
        record["scorecards"] = self._scorecards
        record["comparison"] = self._comparison
        record["reports"] = self._reports
        path = self.directory / f"{record['run_id']}.json"
        try:
            path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")
        except OSError:
            pass