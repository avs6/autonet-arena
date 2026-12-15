"""Expo show: a director runs a storyline; the wall shows what actually happens.

A storyline only injects and then waits for real events. The diagnosis, the proposal and
the verification come from the running system. If the harness does not diagnose within
the budget, the wall says so.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request

from anl4.api.security import require

router = APIRouter(prefix="/api/show")

STORYLINES = {
    "single-cell-down": {
        "title": "A cell site goes dark", "level": 3, "harnesses": ["rules"],
        "fault": "gnb-down", "target_kind": "gnb",
        "narration": "A gNodeB loses power. Watch telemetry open an incident, the agent find the cause, "
                     "and an operator approve the fix.",
    },
    "n6-route-lost": {
        "title": "Traffic black-holed at the edge", "level": 4, "harnesses": ["rules"],
        "fault": "n6-route-lost", "target_kind": "upf",
        "narration": "A UPF loses its route to the edge. At autonomy L4 the certified fix runs without a person.",
    },
    "rules-vs-llm": {
        "title": "Rules versus LLM on the same fault", "level": 3, "harnesses": ["rules", "llm"],
        "fault": "n3-blackhole", "target_kind": "gnb",
        "narration": "Both harnesses investigate one incident with the same tools. Compare their evidence.",
    },
}
STAGES = ("inject", "incident", "finding", "proposal", "approval", "verify", "score")


class Director:
    def __init__(self, runtime):
        self.runtime = runtime
        self.state: dict = {"storyline": None, "stage": None, "events": [], "error": None}
        self.thread: threading.Thread | None = None

    def _say(self, stage: str, text: str, **data):
        self.state["stage"] = stage
        self.state["events"].append({"at": time.time(), "stage": stage, "text": text, **data})
        self.runtime.touch()

    def start(self, name: str):
        if self.thread and self.thread.is_alive():
            raise ValueError("A storyline is already running")
        if name not in STORYLINES:
            raise KeyError(name)
        self.state = {"storyline": name, **STORYLINES[name], "stage": None, "events": [], "error": None,
                      "running": True}
        self.thread = threading.Thread(target=self._run, args=(name,), daemon=True)
        self.thread.start()

    def _wait(self, predicate, timeout: float):
        deadline = time.time() + timeout
        while time.time() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(1)
        return None

    def _run(self, name: str):
        story, rt = STORYLINES[name], self.runtime
        saved = rt.settings
        try:
            topology = rt.topology()
            if topology is None:
                raise ValueError("No topology is deployed")
            rt.save_settings(saved.model_copy(update={"autonomy_level": story["level"],
                                                      "harnesses_on_open": story["harnesses"]}))
            target = topology.of_kind(story["target_kind"])[0].id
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
                self._say("finding", "The agent did not reach a diagnosis within its budget.")
                return
            self._say("finding", found.get("summary", ""), finding=found)
            proposal = self._wait(lambda: next((rt.executor.proposals[p] for p in rt.incidents.get(incident.id).proposals
                                                if p in rt.executor.proposals), None), 30)
            if not proposal:
                self._say("proposal", "The agent proposed no action.")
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
        except Exception as error:  # noqa: BLE001 - shown on the wall
            self.state["error"] = str(error)
            self.runtime.touch()
        finally:
            rt.save_settings(saved)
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


@router.post("/start/{name}")
def start(name: str, request: Request, user: dict = require("operator")):
    try:
        _director(request).start(name)
    except KeyError:
        raise HTTPException(404, "No such storyline")
    except ValueError as error:
        raise HTTPException(409, str(error))
    return _director(request).state
