"""Storylines for the expo show app.

A storyline is an ordered list of steps. Each step has a narration title, a
detail line for the wall, an action the director performs and a dwell time.
The same definitions drive a live run and (via the recording) a replay.
"""
from dataclasses import dataclass, field

ACTIONS = {"inject", "wait", "autonomy", "propose", "approve",
           "clear", "score", "replay", "reset", "report"}


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    detail: str
    action: str = "wait"
    seconds: float = 4.0
    params: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "detail": self.detail,
                "action": self.action, "seconds": self.seconds}


@dataclass(frozen=True)
class Storyline:
    id: str
    title: str
    summary: str
    steps: list[Step]

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "summary": self.summary,
                "steps": [step.as_dict() for step in self.steps],
                "duration_s": sum(step.seconds for step in self.steps)}


GOLDEN_PATH = Storyline(
    id="golden-path",
    title="One fault, one story",
    summary="A gNodeB drops, the probes notice, a harness proposes, a human approves, the cell heals and the answer key scores it.",
    steps=[
        Step("baseline", "A healthy network", "Every managed probe is up and no incident is open.", "wait", 5),
        Step("policy", "Autonomy sits at L3", "Certified actions wait for a named approval.", "autonomy", 2,
             {"default_level": 3, "kill_switch": False}),
        Step("fault", "A gNodeB goes dark", "The Farmers Branch gNodeB is stopped and its UEs drop.", "inject", 3,
             {"fault": "gnb-down", "targets": ["gnb-west-1"]}),
        Step("detect", "The probes notice", "Three probe failures open an incident at the cell.", "wait", 6),
        Step("diagnose", "The harness proposes a fix", "Rules propose restart_gnb for the affected cell.", "propose", 3,
             {"action": "restart_gnb", "targets": ["gnb-west-1"]}),
        Step("approve", "The operator approves", "One named approval releases the action.", "approve", 2,
             {"user": "nadia.ops"}),
        Step("heal", "The cell recovers", "NG Setup returns and the UEs reattach.", "clear", 8),
        Step("score", "Every incident is scored", "Detect, RCA, action and MTTR come from the hidden answer key.", "score", 5),
        Step("report", "The report is signed", "Evidence, actions, scorecard and the runbook, sealed with a SHA-256 digest.", "report", 6,
             {"user": "nadia.ops"}),
        Step("reset", "Back to a healthy network", "The scene resets for the next visitor.", "reset", 3),
    ],
)

L3_VS_L4 = Storyline(
    id="l3-vs-l4",
    title="Human in the loop, or not",
    summary="Two identical faults. One waits for an operator at L3; the other is certified and auto-executes at L4.",
    steps=[
        Step("baseline", "Two healthy C-RANs", "Both sites are serving traffic.", "wait", 4),
        Step("policy", "Two different policies", "demo-l3 runs at L3; demo-l4 runs at L4.", "autonomy", 2,
             {"default_level": 3, "levels": {"demo-l3": 3, "demo-l4": 4}, "kill_switch": False}),
        Step("faults", "Two gNodeBs drop at once", "The Irving and Addison gNodeBs are stopped.", "inject", 3,
             {"fault": "gnb-down", "targets": ["gnb-east-1", "gnb-west-2"]}),
        Step("detect", "Two incidents open", "One per cell, with the probes as evidence.", "wait", 6),
        Step("propose-l3", "L3 asks a human", "The east proposal waits for approval.", "propose", 3,
             {"action": "restart_gnb", "targets": ["gnb-east-1"], "context": {"scenario": "demo-l3"}}),
        Step("propose-l4", "L4 acts within policy", "The west certified action executes immediately.", "propose", 3,
             {"action": "restart_gnb", "targets": ["gnb-west-2"], "context": {"scenario": "demo-l4"}}),
        Step("approve", "The operator approves the east fix", "Same action, one human touch.", "approve", 3,
             {"user": "nadia.ops"}),
        Step("heal", "Both cells recover", "The comparison is the point: latency and human touches.", "clear", 8),
        Step("score", "Scored side by side", "Human touches and MTTR differ; detection does not.", "score", 5),
        Step("report", "Two signed reports", "Each incident gets its own evidence, scorecard and digest.", "report", 6,
             {"user": "nadia.ops"}),
        Step("reset", "Reset", "The next run starts clean.", "reset", 3),
    ],
)

HARNESS_RACE = Storyline(
    id="harness-race",
    title="Two harnesses, one incident",
    summary="The deterministic rules harness and the model-backed harness investigate the same fault, and we compare their answers.",
    steps=[
        Step("baseline", "A healthy network", "The lab is at full probe strength.", "wait", 4),
        Step("policy", "Autonomy sits at L3", "Proposals are recorded but not executed.", "autonomy", 2,
             {"default_level": 3, "kill_switch": False}),
        Step("fault", "A gNodeB drops", "The Irving gNodeB is stopped.", "inject", 3,
             {"fault": "gnb-down", "targets": ["gnb-east-1"]}),
        Step("detect", "An incident opens", "The evidence is ready for both harnesses.", "wait", 6),
        Step("race", "Run the race", "rules and deepagents investigate the same envelope.", "replay", 6,
             {"harnesses": ["rules", "deepagents"]}),
        Step("compare", "Compare", "Status, action and latency side by side.", "wait", 6),
        Step("fix", "Apply the winning fix", "The operator restarts the cell the race identified.", "propose", 3,
             {"action": "restart_gnb", "targets": ["gnb-east-1"]}),
        Step("approve", "Approve", "One human touch closes the loop.", "approve", 2,
             {"user": "nadia.ops"}),
        Step("heal", "Recover", "The fault is cleared.", "clear", 6),
        Step("score", "Score", "The incident is scored against the answer key.", "score", 4),
        Step("report", "Sign the report", "The winning harness, the approval, the scorecard and the digest.", "report", 6,
             {"user": "nadia.ops"}),
        Step("reset", "Reset", "Ready for the next visitor.", "reset", 3),
    ],
)

STORM = Storyline(
    id="storm",
    title="A bad afternoon",
    summary="Three gNodeBs fail across two C-RANs. The correlator finds their shared dependency and the operator sees one core incident, not three.",
    steps=[
        Step("baseline", "A healthy network", "All eight probes are up.", "wait", 4),
        Step("policy", "Autonomy sits at L3", "This scene is about correlation, not autonomy.", "autonomy", 2,
             {"default_level": 3, "kill_switch": False}),
        Step("faults", "Three gNodeBs fail", "Irving, Farmers Branch and Addison gNodeBs stop together.", "inject", 3,
             {"fault": "gnb-down", "targets": ["gnb-east-1", "gnb-west-1", "gnb-west-2"],
              "correlate": True}),
        Step("detect", "Symptoms arrive", "Probe failures land at the correlator in one batch.", "wait", 6),
        Step("group", "Correlation", "One core incident holds all three symptoms.", "wait", 6),
        Step("fix", "Two actions, two incidents", "restart_gnb for every affected cell.", "propose", 3,
             {"action": "restart_gnb",
              "targets": ["gnb-east-1", "gnb-west-1", "gnb-west-2"]}),
        Step("approve", "Approve", "One named approval per incident.", "approve", 2,
             {"user": "nadia.ops"}),
        Step("heal", "Recovery", "All three cells come back.", "clear", 9),
        Step("score", "Scored", "Each incident is scored against its injection.", "score", 5),
        Step("report", "Sign the report", "One incident, three symptoms, one digest.", "report", 6,
             {"user": "nadia.ops"}),
        Step("reset", "Reset", "The stage is clear.", "reset", 3),
    ],
)

STORYLINES = {storyline.id: storyline for storyline in
              (GOLDEN_PATH, L3_VS_L4, HARNESS_RACE, STORM)}


def get(storyline_id: str) -> Storyline:
    storyline = STORYLINES.get(storyline_id)
    if storyline is None:
        raise KeyError(storyline_id)
    return storyline


def validate(storyline: Storyline) -> list[str]:
    """Return the reasons a storyline cannot run. Empty means valid."""
    problems: list[str] = []
    if not storyline.steps:
        problems.append("no steps")
    seen: set[str] = set()
    for step in storyline.steps:
        if step.id in seen:
            problems.append(f"duplicate step id {step.id}")
        seen.add(step.id)
        if step.action not in ACTIONS:
            problems.append(f"unknown action {step.action}")
        if step.seconds < 0:
            problems.append(f"negative dwell on {step.id}")
        params = step.params
        if step.action == "inject":
            if params.get("fault") not in {"gnb-down", "upf-down", "edge-down",
                                           "n3-blackhole", "n6-route-lost"}:
                problems.append(f"unsupported inject fault on {step.id}")
            if not params.get("targets"):
                problems.append(f"no inject targets on {step.id}")
        if step.action == "propose" and (not params.get("action") or not params.get("targets")):
            problems.append(f"propose needs an action and targets on {step.id}")
    return problems