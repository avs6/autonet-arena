"""The chaos runner applies real injections, opens two incidents and scores them."""
import tempfile
import unittest
from pathlib import Path

from anl4.assurance.chaos import ChaosScheduler
from anl4.assurance.executor import ActionSpec
from anl4.assurance.incidents import IncidentStore, Symptom
from anl4.assurance.runner import ChaosRunner
from anl4.assurance.state import AssuranceState
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario


class FakeInjector:
    def __init__(self):
        self.applied = []
        self.cleared = []

    def apply(self, fault, target):
        self.applied.append((fault, target))

    def clear(self, fault, target):
        self.cleared.append((fault, target))


class ChaosRunnerTests(unittest.TestCase):
    def test_two_injections_open_two_incidents_then_close_with_scores(self):
        scheduler = ChaosScheduler(seed=1, mean_interval_s=0.01, max_concurrent=2,
                                  ttl_s=5, faults=("gnb-down",))
        scheduler.next_arrival = -10
        injector = FakeInjector()
        store = IncidentStore()
        runner = ChaosRunner(scheduler, injector, store, targets={"a": 1, "b": 1, "c": 1},
                             actions=lambda incident_id: ["restart_gnb"])

        opened, closed = runner.step(1)
        self.assertEqual(len(opened), 2)
        self.assertEqual(len({incident.scope for incident in opened}), 2)
        self.assertEqual(len(injector.applied), 2)

        scheduler.next_arrival = 1e9
        opened_again, closed_again = runner.step(10)
        self.assertEqual(opened_again, [])
        self.assertEqual(len(closed_again), 2)
        self.assertEqual(len(injector.cleared), 2)
        self.assertTrue(all(incident.status == "closed" for incident in closed_again))
        self.assertTrue(all(incident.scorecard["rca_correct"] for incident in closed_again))
        self.assertTrue(all(incident.scorecard["action_correct"] for incident in closed_again))


class AssurancePersistenceTests(unittest.TestCase):
    def test_incidents_proposals_and_audit_survive_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            document = generate(load_scenario("dev-managed"),
                                pools=load_profile("laptop").pools.pool_map())
            state = AssuranceState(document=document, design={}, persist=True,
                                   state_dir=Path(directory))
            incident = state.observe([Symptom("probe_failure", "gnb-west-1")])[0]
            state.catalog.register(ActionSpec(
                name="noop", certified=False, preconditions=[lambda params: True],
                apply=lambda params: None, verify=lambda params: True,
                rollback=lambda params: None))
            proposal = state.executor.submit(incident.id, "noop", {"target": "gnb-west-1"},
                                             policy=state.policy)
            state.save()

            restarted = AssuranceState(document=document, design={}, persist=True,
                                       state_dir=Path(directory))
            self.assertIn(incident.id, restarted.store.incidents)
            self.assertIn(proposal.id, restarted.executor.proposals)
            self.assertTrue(restarted.audit.entries)


if __name__ == "__main__":
    unittest.main()