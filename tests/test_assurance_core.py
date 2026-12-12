"""Chaos scheduling, correlation, execution policy and scoring."""
import unittest

from anl4.assurance.chaos import ChaosScheduler
from anl4.assurance.evaluation import score_incident
from anl4.assurance.executor import (
    ActionCatalog, ActionSpec, AuditLog, AutonomyPolicy, Executor,
)
from anl4.assurance.incidents import Incident, IncidentStore, Symptom
from anl4.domain.models import (
    Cell, CellSite, CoreSite, CranSite, GNodeB, Host, InventoryDocument, Location, Region,
)
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario


def managed_document():
    return generate(load_scenario("dev-managed"),
                    pools=load_profile("laptop").pools.pool_map())


class ChaosTests(unittest.TestCase):
    def test_same_seed_produces_the_same_injections(self):
        def run():
            scheduler = ChaosScheduler(seed=7, mean_interval_s=10, max_concurrent=2, ttl_s=20)
            result = []
            for elapsed in range(0, 121):
                result.extend((item.fault, item.target)
                              for item in scheduler.tick(elapsed, {"a": 3, "b": 4, "c": 2}))
            return result

        self.assertEqual(run(), run())
        self.assertTrue(run())

    def test_once_injects_immediately_and_only_once(self):
        scheduler = ChaosScheduler(seed=1, mean_interval_s=60, once=True, ttl_s=10)
        first = scheduler.tick(0.0, {"a": 3, "b": 2})
        self.assertEqual(len(first), 1)
        self.assertEqual(len(scheduler.active()), 1)
        self.assertEqual(scheduler.tick(5.0, {"a": 3, "b": 2}), [])
        self.assertEqual(scheduler.tick(60.0, {"a": 3, "b": 2}), [])  # cleared, never re-injected

    def test_concurrency_cap_holds(self):
        scheduler = ChaosScheduler(seed=3, mean_interval_s=2, max_concurrent=2, ttl_s=60)
        for elapsed in range(0, 120):
            scheduler.tick(elapsed, {"a": 2, "b": 3})
            self.assertLessEqual(len(scheduler.active()), 2)

    def test_protected_and_blast_radius_are_respected(self):
        scheduler = ChaosScheduler(seed=5, mean_interval_s=2, protected={"a"},
                                   blast_radius_ues=5)
        targets = {"a": 1, "big": 100, "ok": 4}
        seen = set()
        for elapsed in range(0, 120):
            seen.update(item.target for item in scheduler.tick(elapsed, targets))
        self.assertNotIn("a", seen)
        self.assertNotIn("big", seen)
        self.assertIn("ok", seen)

    def test_ttl_auto_clears_and_records_the_answer(self):
        scheduler = ChaosScheduler(seed=1, mean_interval_s=1000, max_concurrent=2, ttl_s=10)
        scheduler.storm(0, {"a": 2}, 1)
        self.assertEqual(len(scheduler.active()), 1)
        scheduler.tick(11, {"a": 2})
        self.assertEqual(len(scheduler.active()), 0)
        self.assertIsNotNone(scheduler.answer.all()[0].cleared_at)

    def test_scheduler_records_the_expected_action(self):
        scheduler = ChaosScheduler(seed=1, mean_interval_s=1000, faults=("gnb-down",))
        added = scheduler.storm(0, {"a": 1}, 1)
        self.assertEqual(added[0].expected_action, "restart_gnb")

    def test_storm_respects_the_concurrency_cap(self):
        scheduler = ChaosScheduler(seed=2, mean_interval_s=1000, max_concurrent=2)
        added = scheduler.storm(0, {"a": 1, "b": 1}, 5)
        self.assertEqual(len(added), 2)
        self.assertEqual(len({item.target for item in added}), 2)

    def test_active_targets_are_not_injected_twice(self):
        scheduler = ChaosScheduler(seed=1, mean_interval_s=1000, max_concurrent=3)
        added = scheduler.storm(0, {"a": 1, "b": 1}, 2)
        self.assertEqual(len({item.target for item in added}), 2)
        self.assertEqual(scheduler.storm(0, {"a": 1, "b": 1}, 1), [])


class CorrelationTests(unittest.TestCase):
    def setUp(self):
        self.document = managed_document()
        self.store = IncidentStore()

    def test_two_gnbs_under_one_cran_open_one_incident_at_the_cran(self):
        touched = self.store.observe([
            Symptom("probe_failure", "gnb-west-1"),
            Symptom("probe_failure", "gnb-west-2"),
        ], self.document)
        self.assertEqual(len(touched), 1)
        self.assertEqual(touched[0].scope, "cran-west")
        self.assertEqual(set(touched[0].scope_ids), {"gnb-west-1", "gnb-west-2"})

    def test_west_and_east_share_the_core_dependency(self):
        touched = self.store.observe([
            Symptom("probe_failure", "gnb-west-1"),
            Symptom("probe_failure", "gnb-east-1"),
        ], self.document)
        self.assertEqual(len(touched), 1)
        self.assertEqual(touched[0].scope, "core-lab")

    def test_two_regions_open_two_incidents(self):
        def entries(prefix, lat, gnb):
            location = Location(lat=lat, lon=-96.0)
            return [
                Region(id=f"region-{prefix}", name=prefix, location=location),
                CoreSite(id=f"core-{prefix}", name=f"core {prefix}",
                         region_id=f"region-{prefix}", location=location),
                CranSite(id=f"cran-{prefix}", name=f"cran {prefix}",
                         region_id=f"region-{prefix}", core_site_id=f"core-{prefix}",
                         location=location),
                CellSite(id=f"site-{prefix}", name=f"site {prefix}",
                         cran_site_id=f"cran-{prefix}", location=location),
                GNodeB(id=f"gnb-{prefix}", name=f"gnb {prefix}",
                       cell_site_id=f"site-{prefix}", cu_site_id=f"cran-{prefix}",
                       gnb_id=gnb, plmn="99970", tac=gnb, location=location),
                Cell(id=f"cell-{prefix}", name=f"cell {prefix}",
                     gnb_id=f"gnb-{prefix}", nci=gnb << 4, tac=gnb),
            ]

        document = InventoryDocument(entities=[*entries("a", 32.0, 1), *entries("b", 40.0, 2)])
        touched = self.store.observe([
            Symptom("probe_failure", "gnb-a"), Symptom("probe_failure", "gnb-b")], document)
        self.assertEqual(len(touched), 2)
        self.assertEqual({incident.scope for incident in touched}, {"gnb-a", "gnb-b"})

    def test_unrelated_entities_open_separate_incidents(self):
        document = InventoryDocument(entities=[
            Host(id="h1", name="h1", cpu=1, memory_gb=1, roles=["ran"]),
            Host(id="h2", name="h2", cpu=1, memory_gb=1, roles=["ran"]),
        ])
        touched = self.store.observe([
            Symptom("cpu", "h1"), Symptom("cpu", "h2")], document)
        self.assertEqual(len(touched), 2)
        self.assertEqual({incident.scope for incident in touched}, {"h1", "h2"})

    def test_repeated_symptoms_merge_into_the_same_incident(self):
        first = self.store.observe([Symptom("probe_failure", "gnb-west-1")], self.document)
        second = self.store.observe([Symptom("probe_failure", "gnb-west-1")], self.document)
        self.assertEqual(first[0].id, second[0].id)
        self.assertEqual(second[0].symptoms[0].count, 2)

    def test_closing_an_incident(self):
        incident = self.store.observe([Symptom("probe_failure", "gnb-west-1")], self.document)[0]
        closed = self.store.close(incident.id, "restarted the gNodeB")
        self.assertEqual(closed.status, "closed")
        self.assertIsNotNone(closed.closed_at)


class ExecutorTests(unittest.TestCase):
    def action(self, certified=True, verify=True):
        events = []

        def apply(params):
            events.append("apply")

        def check(params):
            events.append("verify")
            return verify

        spec = ActionSpec(
            name="restart_gnb", target_kind="gnb", certified=certified,
            preconditions=[lambda params: True], apply=apply, verify=check,
            rollback=lambda params: events.append("rollback"))
        catalog = ActionCatalog()
        catalog.register(spec)
        return catalog, events

    def test_l3_waits_for_a_named_approval(self):
        catalog, events = self.action()
        executor = Executor(catalog, AuditLog(), revision=lambda: 3)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=3, policy=AutonomyPolicy(default_level=3))
        self.assertEqual(proposal.state, "awaiting_approval")
        self.assertEqual(events, [])
        approved = executor.approve(proposal.id, "alice")
        self.assertEqual(approved.state, "verified")
        self.assertEqual(events, ["apply", "verify"])
        self.assertEqual(approved.approved_by, "alice")
        self.assertEqual(executor.audit.all()[-1]["outcome"], "verified")

    def test_two_person_rule_needs_two_distinct_approvers(self):
        catalog, events = self.action()
        executor = Executor(catalog, AuditLog(), revision=lambda: 1)
        policy = AutonomyPolicy(default_level=3, two_person=True)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=policy)
        self.assertEqual(proposal.state, "awaiting_approval")
        first = executor.approve(proposal.id, "alice", policy=policy)
        self.assertEqual(first.state, "awaiting_approval")
        self.assertEqual(first.approvals, ["alice"])
        self.assertEqual(events, [])
        with self.assertRaises(ValueError):
            executor.approve(proposal.id, "alice", policy=policy)
        self.assertEqual(events, [])
        second = executor.approve(proposal.id, "bob", policy=policy)
        self.assertEqual(second.state, "verified")
        self.assertEqual(second.approvals, ["alice", "bob"])
        self.assertEqual(events, ["apply", "verify"])
        outcomes = [entry["outcome"] for entry in executor.audit.all()]
        self.assertIn("approved (1/2)", outcomes)
        self.assertIn("approved (2/2)", outcomes)

    def test_one_person_policy_still_executes_on_the_first_approval(self):
        catalog, events = self.action()
        executor = Executor(catalog, AuditLog(), revision=lambda: 1)
        policy = AutonomyPolicy(default_level=3)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=policy)
        approved = executor.approve(proposal.id, "alice", policy=policy)
        self.assertEqual(approved.state, "verified")
        self.assertEqual(approved.approvals, ["alice"])

    def test_l4_auto_executes_only_certified_actions(self):
        catalog, events = self.action(certified=True)
        executor = Executor(catalog, revision=lambda: 1)
        policy = AutonomyPolicy(levels={"fibre-cut": 4})
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=policy, context={"scenario": "fibre-cut"})
        self.assertEqual(proposal.state, "verified")
        self.assertEqual(events, ["apply", "verify"])

        uncertified, _ = self.action(certified=False)
        executor = Executor(uncertified, revision=lambda: 1)
        proposal = executor.submit("inc2", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=policy, context={"scenario": "fibre-cut"})
        self.assertEqual(proposal.state, "awaiting_approval")

    def test_kill_switch_forces_l3(self):
        catalog, events = self.action(certified=True)
        executor = Executor(catalog, revision=lambda: 1)
        policy = AutonomyPolicy(levels={"fibre-cut": 4})
        policy.kill()
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=policy, context={"scenario": "fibre-cut"})
        self.assertEqual(proposal.state, "awaiting_approval")
        self.assertEqual(events, [])

    def test_failed_verification_rolls_back(self):
        catalog, events = self.action(verify=False)
        executor = Executor(catalog, revision=lambda: 1)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=AutonomyPolicy(default_level=3))
        result = executor.approve(proposal.id, "alice")
        self.assertEqual(result.state, "rolled_back")
        self.assertEqual(events, ["apply", "verify", "rollback"])

    def test_precondition_failure_rejects_without_applying(self):
        catalog, events = self.action()
        catalog.actions["restart_gnb"].preconditions = [lambda params: "target is locked"]
        executor = Executor(catalog, revision=lambda: 1)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=AutonomyPolicy(default_level=3))
        result = executor.approve(proposal.id, "alice")
        self.assertEqual(result.state, "rejected")
        self.assertEqual(events, [])

    def test_stale_revision_is_rejected(self):
        catalog, _ = self.action()
        executor = Executor(catalog, revision=lambda: 5)
        with self.assertRaises(ValueError):
            executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                            revision=4, policy=AutonomyPolicy(default_level=3))

    def test_double_approval_executes_once(self):
        catalog, events = self.action()
        executor = Executor(catalog, revision=lambda: 1)
        first = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                revision=1, policy=AutonomyPolicy(default_level=3))
        executor.approve(first.id, "alice")
        second = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                 revision=1, policy=AutonomyPolicy(default_level=3))
        executor.approve(second.id, "alice")
        self.assertEqual(events.count("apply"), 1)

    def test_decline_never_executes(self):
        catalog, events = self.action()
        executor = Executor(catalog, revision=lambda: 1)
        proposal = executor.submit("inc1", "restart_gnb", {"target": "gnb-west-1"},
                                   revision=1, policy=AutonomyPolicy(default_level=3))
        result = executor.decline(proposal.id, "alice", "not authorised")
        self.assertEqual(result.state, "declined")
        self.assertEqual(events, [])


class EvaluationTests(unittest.TestCase):
    def test_score_uses_the_answer_key(self):
        incident = Incident(
            id="inc1", scope="gnb-west-1", scope_ids=["gnb-west-1"],
            opened_at="2026-12-11T00:00:05+00:00",
            symptoms=[Symptom("probe_failure", "gnb-west-1",
                              first_seen="2026-12-11T00:00:10+00:00")],
            closed_at="2026-12-11T00:01:00+00:00")
        injection = type("Injection", (), {
            "injected_at": "2026-12-11T00:00:00+00:00",
            "cleared_at": "2026-12-11T00:00:40+00:00",
            "target": "gnb-west-1"})()
        score = score_incident(incident, injection, expected_action="restart_gnb",
                               actions=["restart_gnb"])
        self.assertEqual(score["detect_s"], 10)
        self.assertTrue(score["rca_correct"])
        self.assertTrue(score["action_correct"])
        self.assertEqual(score["mttr_s"], 60)


if __name__ == "__main__":
    unittest.main()