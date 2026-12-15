"""Expo show: a director runs a storyline; the wall shows what actually happens.

A storyline only injects and then waits for real events. The diagnosis, the proposal and
the verification come from the running system. If the harness does not diagnose within
the budget, the wall says so.

Attract mode: with `attract_idle_min` set, an idle wall runs storylines on its own at L4.
Any operator input (on the wall or in the console) stops it and reverts its fault.
"""

from __future__ import annotations

import threading
import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from anl4.api.security import require

router = APIRouter(prefix="/api/show")

STORYLINES = {
    "single-cell-down": {
        "title": "A cell site goes dark", "level": 3, "harnesses": ["rules"],
        "fault": "gnb-down", "target_kind": "gnb",
        "narration": "A gNodeB loses power. Watch telemetry open an incident, the harness find the cause, "
                     "and an operator approve the fix.",
        "attract": "A gNodeB loses power. Telemetry opens an incident, the harness finds the cause, "
                   "and at autonomy L4 the fix runs without a person.",
    },
    "n6-route-lost": {
        "title": "Traffic black-holed at the edge", "level": 4, "harnesses": ["rules"],
        "fault": "n6-route-lost", "target_kind": "upf",
        "narration": "A UPF loses its route to the edge. At autonomy L4 the fix runs without a person.",
        "attract": "A UPF loses its route to the edge. At autonomy L4 the fix runs without a person.",
    },
    "rules-vs-llm": {
        "title": "Rules versus LLM on the same fault", "level": 3, "harnesses": ["rules", "llm"],
        "fault": "n3-blackhole", "target_kind": "gnb",
        "narration": "Both harnesses investigate one incident with the same tools. Compare their evidence.",
    },
}
ATTRACT = [name for name, story in STORYLINES.items() if "attract" in story]  # need no LLM and no approval
WALL_SEEN_S = 90   # a wall counts as open for this long after its last heartbeat
ATTRACT_GAP_S = 30  # healthy network on screen between two storylines


class HandedBack(Exception):
    """An operator took control while attract mode was running a storyline."""


class Director:
    def __init__(self, runtime):
        self.runtime = runtime
        self.state: dict = {"storyline": None, "stage": None, "events": [], "error": None}
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.abort = threading.Event()
        self.wall_at = 0.0
        self.input_at = self.finished_at = time.time()
        self.turn = 0
        threading.Thread(target=self._attract, daemon=True, name="attract").start()

    # ---- attract mode ------------------------------------------------------------------
    def presence(self, wall: bool, operator_input: bool):
        now = time.time()
        if wall:
            self.wall_at = now
        if operator_input:
            self.input_at = now
            if self.state.get("running") and self.state.get("attract"):
                self.abort.set()

    def _idle(self) -> bool:
        rt, now = self.runtime, time.time()
        minutes = rt.settings.attract_idle_min
        if not minutes or not rt.settings.lab_mode or rt.policy.kill_switch or rt.topology() is None:
            return False
        if rt.faults.active() or rt.faults.program_running() or (rt.job and rt.job["state"] == "running"):
            self.input_at = now  # somebody is using the lab
            return False
        return (now - self.wall_at < WALL_SEEN_S and now - self.input_at >= minutes * 60
                and now - self.finished_at >= ATTRACT_GAP_S
                and not any(symptom.active for item in rt.incidents.list() if item.status == "open"
                            for symptom in item.symptoms))

    def _attract(self):
        while True:
            time.sleep(3)
            if self.state.get("running") or not self._idle():
                continue
            try:
                self.start(ATTRACT[self.turn % len(ATTRACT)], attract=True)
                self.turn += 1
            except ValueError:  # an operator started one first
                pass

    # ---- storylines --------------------------------------------------------------------
    def _say(self, stage: str, text: str, **data):
        self.state["stage"] = stage
        self.state["events"].append({"at": time.time(), "stage": stage, "text": text, **data})
        self.runtime.touch()

    def start(self, name: str, attract: bool = False):
        if name not in STORYLINES:
            raise KeyError(name)
        story = dict(STORYLINES[name])
        if attract:
            story.update(level=4, narration=story["attract"])
        story.pop("attract", None)
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("A storyline is already running")
            self.abort.clear()
            self.state = {"storyline": name, **story, "stage": None, "events": [], "error": None,
                          "running": True, "attract": attract}
            self.thread = threading.Thread(target=self._run, args=(name, story, self.turn if attract else 0), daemon=True)
            self.thread.start()

    def _wait(self, predicate, timeout: float):
        deadline = time.time() + timeout
        while time.time() < deadline:
            value = predicate()
            if value:
                return value
            if self.abort.wait(1):
                raise HandedBack
        return None

    def _run(self, name: str, story: dict, turn: int):
        rt = self.runtime
        saved, run = rt.settings, None
        try:
            topology = rt.topology()
            if topology is None:
                raise ValueError("No topology is deployed")
            rt.save_settings(saved.model_copy(update={"autonomy_level": story["level"],
                                                      "harnesses_on_open": story["harnesses"]}))
            targets = topology.of_kind(story["target_kind"])
            target = targets[turn % len(targets)].id
            run = rt.faults.start_run("scenario", {"storyline": name})
            rt.faults.inject(story["fault"], target, ttl_s=300, run=run)
            self._say("inject", f"Fault introduced at {topology.get(target).name}.")
            incident = self._wait(lambda: next((i for i in rt.incidents.list()
                                                if i.opened_at >= run.started_at), None), 60)
            if not incident:
                self._say("incident", "Telemetry did not open an incident within 60 s.")
                return
            self._say("incident", f"Incident opened at {topology.get(incident.scope).name}.", incident=incident.id)
            found = self._wait(lambda: rt.incidents.get(incident.id).finding, 150)
            if not found:
                self._say("finding", "The harness did not reach a diagnosis within its budget.")
                return
            self._say("finding", found.get("summary", ""), finding=found)
            proposal = self._wait(lambda: next((rt.executor.proposals[p] for p in rt.incidents.get(incident.id).proposals
                                                if p in rt.executor.proposals), None), 30)
            if not proposal:
                self._say("proposal", "The harness proposed no action.")
                return
            self._say("proposal", f"Proposed: {proposal.action} on {topology.get(proposal.target).name}.",
                      proposal=proposal.id)
            if proposal.state == "awaiting_approval":
                self._say("approval", "Waiting for an operator to approve.")
            done = self._wait(lambda: proposal.state in {"verified", "unverified", "failed", "declined", "rejected"}, 240)
            self._say("verify", f"Action {proposal.state}." if done else "The action did not finish in time.",
                      state=proposal.state)
            rt.faults.end_run(run.id)
            time.sleep(2)
            report = rt.report(run.id)
            self._say("score", "Run scored against the answer key.", summary=report["summary"],
                      injections=report["injections"])
        except HandedBack:
            if run:
                run.params["aborted"] = True
            self.state["storyline"] = None
        except Exception as error:  # noqa: BLE001 - shown on the wall
            self.state["error"] = str(error)
        finally:
            try:
                if run and run.open:
                    rt.faults.end_run(run.id)  # reverts the fault if it is still active
            except Exception as error:  # noqa: BLE001 - the TTL reaper still reverts it
                self.state["error"] = f"could not revert the fault: {error}"
            finally:
                # Put back only what the storyline set; keep anything an operator saved meanwhile.
                ours = {"autonomy_level": story["level"], "harnesses_on_open": story["harnesses"]}
                rt.save_settings(rt.settings.model_copy(update={
                    key: getattr(saved, key) for key, value in ours.items() if getattr(rt.settings, key) == value}))
                self.finished_at = time.time()
                self.state["running"] = False
                self.runtime.touch()


def _director(request: Request) -> Director:
    runtime = request.app.state.runtime
    if getattr(runtime, "director", None) is None:
        runtime.director = Director(runtime)
    return runtime.director


@router.get("/storylines")
def storylines():
    return [{"id": key, **value} for key, value in STORYLINES.items()]


@router.get("/state")
def state(request: Request):
    return _director(request).state


class Presence(BaseModel):
    wall: bool = False
    input: bool = False


@router.post("/presence")
def presence(body: Presence, request: Request, user: dict = require("operator")):
    """A wall's heartbeat, and operator input. Attract mode needs the first and stops on the second."""
    _director(request).presence(body.wall, body.input)
    return {"attract": bool(_director(request).state.get("attract") and _director(request).state.get("running"))}


@router.post("/start/{name}")
def start(name: str, request: Request, user: dict = require("operator")):
    try:
        _director(request).start(name)
    except KeyError:
        raise HTTPException(404, "No such storyline")
    except ValueError as error:
        raise HTTPException(409, str(error))
    return _director(request).state
