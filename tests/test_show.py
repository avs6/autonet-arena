"""Expo show app: storyline validation, live direction, recording and replay."""
import asyncio
import tempfile
import unittest
from pathlib import Path

from anl4.assurance.executor import ActionCatalog, ActionSpec, AuditLog, AutonomyPolicy, Executor
from anl4.assurance.incidents import IncidentStore
from anl4.assurance.reporting import ReportService
from anl4.assurance.runbooks import RunbookStore
from anl4.show import ShowService, storylines


class FakeInjector:
    def __init__(self):
        self.applied = []
        self.cleared = []

    def apply(self, fault, target):
        self.applied.append((fault, target))

    def clear(self, fault, target):
        self.cleared.append((fault, target))


class FakeAssurance:
    def __init__(self):
        self.store = IncidentStore()
        self.policy = AutonomyPolicy(default_level=3)
        self.audit = AuditLog()
        self.catalog = ActionCatalog()
        self.catalog.register(ActionSpec(
            name="restart_gnb", target_kind="gnb", certified=True,
            preconditions=[lambda params: True],
            apply=lambda params: None, verify=lambda params: True,
            rollback=lambda params: None))
        self.executor = Executor(self.catalog, self.audit, revision=lambda: 0)
        self.saves = 0

    def save(self):
        self.saves += 1

    def observe(self, symptoms):
        return [self.store.open("core-lab", symptoms)]


class FakeRuntime:
    def __init__(self):
        self.assurance = FakeAssurance()


def status():
    return {"available": True, "probes_ok": 8, "ues": 8}


async def wait_until(predicate, timeout=20.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


class StorylineTests(unittest.TestCase):
    def test_every_storyline_is_valid(self):
        self.assertGreaterEqual(len(storylines.STORYLINES), 4)
        for story in storylines.STORYLINES.values():
            with self.subTest(story=story.id):
                self.assertEqual(storylines.validate(story), [])
                self.assertGreaterEqual(len(story.steps), 4)

    def test_unknown_storyline(self):
        with self.assertRaises(KeyError):
            storylines.get("does-not-exist")

    def test_validation_catches_bad_steps(self):
        bad = storylines.Storyline("bad", "Bad", "Bad", [
            storylines.Step("one", "One", "One", "explode", 1),
            storylines.Step("two", "Two", "Two", "inject", 1, {"fault": "gnb-down"}),
        ])
        problems = storylines.validate(bad)
        self.assertTrue(any("unknown action" in item for item in problems))
        self.assertTrue(any("no inject targets" in item for item in problems))


class ShowServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runtime = FakeRuntime()
        self.injector = FakeInjector()
        self.runtime.runbooks = RunbookStore(Path(self.tmp.name) / "runbooks", stack="test")
        self.runtime.reports = ReportService(
            self.runtime.assurance, self.runtime.runbooks,
            Path(self.tmp.name) / "reports", stack="test")
        self.service = ShowService(
            self.runtime, injector_factory=lambda: self.injector,
            status_fn=status, replay_fn=self.fake_replay, directory=self.tmp.name)

    def fake_replay(self, incident_id, harnesses):
        return {"incident_id": incident_id,
                "results": [{"harness": name, "status": "diagnosed", "latency_ms": 3,
                             "proposals": [{"action": "restart_gnb"}]}
                            for name in harnesses],
                "comparison": {"agreement": True}}

    async def asyncTearDown(self):
        await self.service.stop()
        self.tmp.cleanup()

    async def run_storyline(self, storyline, rate=40):
        await self.service.start(storyline, rate=rate)
        done = await wait_until(
            lambda: self.service.status in {"complete", "failed", "stopped"}, timeout=30)
        self.assertTrue(done, f"storyline {storyline} did not finish: {self.service.status}")
        self.assertEqual(self.service.status, "complete", self.service.snapshot()["messages"][-3:])
        return self.service.snapshot()

    async def test_golden_path_injects_approves_scores_and_records(self):
        snapshot = await self.run_storyline("golden-path")
        self.assertIn(("gnb-down", "gnb-west-1"), self.injector.applied)
        self.assertIn(("gnb-down", "gnb-west-1"), self.injector.cleared)
        incidents = list(self.runtime.assurance.store.incidents.values())
        self.assertEqual(len(incidents), 1)
        self.assertEqual(incidents[0].status, "closed")
        self.assertTrue(incidents[0].scorecard)
        self.assertTrue(incidents[0].scorecard["rca_correct"])
        self.assertTrue(incidents[0].scorecard["action_correct"])
        self.assertEqual(incidents[0].scorecard["human_touches"], 1)
        self.assertEqual(len(snapshot["scorecards"]), 1)
        proposals = list(self.runtime.assurance.executor.proposals.values())
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0].approved_by, "nadia.ops")
        self.assertEqual(proposals[0].state, "verified")
        self.assertEqual(len(self.service.recordings()), 1)
        self.assertEqual(len(snapshot["reports"]), 1)
        self.assertEqual(len(snapshot["reports"][0]["digest"]), 64)
        self.assertTrue((Path(self.tmp.name) / "reports" /
                         f"{incidents[0].id}.json").exists())

    async def test_l3_waits_and_l4_auto_executes(self):
        await self.run_storyline("l3-vs-l4")
        proposals = list(self.runtime.assurance.executor.proposals.values())
        self.assertEqual(len(proposals), 2)
        by_target = {proposal.params.get("target"): proposal for proposal in proposals}
        east = by_target["gnb-east-1"]
        west = by_target["gnb-west-2"]
        self.assertEqual(east.state, "verified")
        self.assertEqual(east.approved_by, "nadia.ops")
        self.assertEqual(west.state, "verified")
        self.assertIsNone(west.approved_by)

    async def test_storm_groups_symptoms_into_one_incident(self):
        snapshot = await self.run_storyline("storm")
        self.assertEqual(len(self.injector.applied), 3)
        self.assertEqual(len(snapshot["scorecards"]), 1)
        self.assertEqual(snapshot["incidents"][0]["scope"], "core-lab")
        self.assertEqual(len(snapshot["incidents"][0]["scope_ids"]), 3)
        self.assertTrue(snapshot["scorecards"][0]["rca_correct"])
        self.assertTrue(snapshot["scorecards"][0]["action_correct"])

    async def test_harness_race_records_the_comparison(self):
        snapshot = await self.run_storyline("harness-race")
        self.assertEqual(len(snapshot["comparison"]["results"]), 2)
        self.assertTrue(snapshot["comparison"]["comparison"]["agreement"])
        proposals = list(self.runtime.assurance.executor.proposals.values())
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0].approved_by, "nadia.ops")
        self.assertTrue(snapshot["scorecards"][0]["action_correct"])

    async def test_replay_matches_the_recording(self):
        await self.run_storyline("golden-path", rate=60)
        recording = self.service.recordings()[0]
        await self.service.stop()
        await self.service.start("golden-path", mode="replay",
                                 recording_id=recording["run_id"], rate=60)
        done = await wait_until(
            lambda: self.service.status in {"replay-complete", "replay-stopped"}, timeout=30)
        self.assertTrue(done)
        self.assertEqual(self.service.status, "replay-complete")
        snapshot = self.service.snapshot()
        self.assertEqual(snapshot["mode"], "replay")
        self.assertEqual(len(snapshot["scorecards"]), 1)
        self.assertTrue(snapshot["incidents"])

    async def test_stop_clears_the_fault(self):
        await self.service.start("storm", rate=2)
        opened = await wait_until(lambda: self.service.step_index >= 2, timeout=20)
        self.assertTrue(opened)
        await self.service.stop()
        self.assertGreaterEqual(len(self.injector.cleared), 1)
        self.assertEqual(self.service.status, "idle")


if __name__ == "__main__":
    unittest.main()