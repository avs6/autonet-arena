"""Post-incident reports and runbook memory."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from anl4.assurance.incidents import Incident, Symptom
from anl4.assurance.reporting import ReportService, build_report, render_markdown
from anl4.assurance.runbooks import RunbookStore
from anl4.assurance.executor import Proposal


def proposal(incident_id, action, target, state="verified", approved_by="nadia.ops"):
    return Proposal(id=f"p-{action}-{target}", incident_id=incident_id, action=action,
                    params={"target": target}, revision=0, target=target, state=state,
                    approved_by=approved_by)


def incident(incident_id="inc-1", scope="gnb-west-1", fault="gnb-down", correct=True):
    item = Incident(id=incident_id, scope=scope, scope_ids=[scope], status="closed",
                    opened_at="2026-12-11T10:00:00+00:00",
                    closed_at="2026-12-11T10:00:24+00:00", resolution="show scene cleared")
    item.symptoms = [Symptom("probe_failure", scope, detail=fault)]
    item.timeline = [{"at": item.opened_at, "event": "incident opened"},
                     {"at": item.closed_at, "event": "incident closed"}]
    item.scorecard = {"detect_s": 0.4, "rca_correct": correct, "action_correct": correct,
                      "mttr_s": 24.0, "human_touches": 1}
    return item


class FakeAssurance:
    def __init__(self, item, proposals):
        self.incident = item
        self.store = type("Store", (), {
            "get": staticmethod(lambda key: item if key == item.id else None)})()
        self.executor = type("Executor", (), {
            "proposals": {entry.id: entry for entry in proposals}})()


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.runbooks = RunbookStore(self.tmp.name, stack="test")
        self.item = incident()
        self.proposals = [proposal(self.item.id, "restart_gnb", "gnb-west-1")]
        self.service = ReportService(FakeAssurance(self.item, self.proposals),
                                     self.runbooks,
                                     Path(self.tmp.name) / "reports", stack="test")

    def tearDown(self):
        self.tmp.cleanup()

    def test_report_matches_runbook_and_recommends_certification(self):
        report = build_report(self.item, self.proposals, self.runbooks)
        self.assertEqual(report["fault_class"], "gnb-down")
        self.assertEqual(report["root_cause"]["title"], "gNodeB unavailable")
        self.assertEqual(report["actions"][0]["action"], "restart_gnb")
        self.assertEqual(report["runbook"]["id"], "rb-gnb-down")
        self.assertTrue(any("Certify" in note for note in report["recommendations"]))
        self.assertNotIn("signed", report)

    def test_digest_covers_the_unsigned_payload(self):
        report = build_report(self.item, self.proposals, self.runbooks, signed_by="nadia.ops")
        body = {key: value for key, value in report.items()
                if key not in {"integrity", "signed"}}
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"),
                                           default=str).encode()).hexdigest()
        self.assertEqual(report["integrity"]["digest"], digest)
        self.assertEqual(report["signed"]["by"], "nadia.ops")

    def test_signing_saves_json_and_markdown(self):
        report = self.service.build(self.item.id, signed_by="nadia.ops")
        self.assertTrue((Path(self.tmp.name) / "reports" / "inc-1.json").exists())
        markdown = self.service.markdown(self.item.id)
        self.assertIn("Incident report — gnb-west-1", markdown)
        self.assertIn("SHA-256", markdown)
        self.assertIn("Signed by **nadia.ops**", markdown)
        self.assertIn("rb-gnb-down", markdown)
        listed = self.service.list()
        self.assertEqual(listed[0]["incident_id"], "inc-1")
        self.assertEqual(listed[0]["signed_by"], "nadia.ops")

    def test_successful_incident_teaches_a_runbook(self):
        self.item.symptoms = [Symptom("probe_failure", "cran-east-edge", detail="edge-down")]
        self.proposals = [proposal(self.item.id, "restart_nf", "cran-east-edge")]
        service = ReportService(FakeAssurance(self.item, self.proposals), self.runbooks,
                                Path(self.tmp.name) / "reports", stack="test")
        report = service.build(self.item.id, signed_by="nadia.ops")
        learned = report["learned_runbook"]
        self.assertEqual(learned["source"], "learned")
        self.assertEqual(learned["uses"], 1)
        matches = self.runbooks.match("edge-down")
        self.assertEqual(matches[0]["id"], learned["id"])
        self.assertEqual(matches[0]["uses"], 1)

    def test_signing_the_same_fault_reinforces_the_runbook(self):
        self.service.build(self.item.id, signed_by="nadia.ops")
        second = incident("inc-2", scope="gnb-west-2")
        service = ReportService(FakeAssurance(second, [
            proposal("inc-2", "restart_gnb", "gnb-west-2")]), self.runbooks,
            Path(self.tmp.name) / "reports", stack="test")
        report = service.build("inc-2", signed_by="nadia.ops")
        self.assertEqual(report["learned_runbook"]["id"], "rb-gnb-down")
        self.assertEqual(report["learned_runbook"]["uses"], 2)

    def test_failed_action_is_not_learned(self):
        self.item.scorecard["action_correct"] = False
        report = self.service.build(self.item.id, signed_by="nadia.ops")
        self.assertNotIn("learned_runbook", report)
        self.assertTrue(any("No expected action" in note
                            for note in report["recommendations"]))


class RunbookTests(unittest.TestCase):
    def test_seeded_curated_books(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunbookStore(tmp, stack="test")
            faults = {book["fault_class"] for book in store.list()}
            self.assertIn("gnb-down", faults)
            self.assertIn("n6-route-lost", faults)
            self.assertEqual(store.match("gnb-down")[0]["id"], "rb-gnb-down")

    def test_create_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunbookStore(tmp, stack="test")
            first = store.create("Edge restart", "edge-down",
                                 [{"action": "restart_nf", "target_kind": "network_function"}])
            again = store.create("Edge restart", "edge-down",
                                 [{"action": "restart_nf", "target_kind": "network_function"}])
            self.assertEqual(first.id, again.id)
            self.assertEqual(len(store.match("edge-down")), 1)

    def test_store_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunbookStore(tmp, stack="test")
            book = store.create("Edge restart", "edge-down",
                                [{"action": "restart_nf", "target_kind": "network_function"}])
            reopened = RunbookStore(tmp, stack="test")
            self.assertIsNotNone(reopened.get(book.id))
            self.assertEqual(len(reopened.match("edge-down")), 1)

    def test_markdown_renders_without_a_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = RunbookStore(tmp, stack="test")
            item = incident()
            report = build_report(item, [proposal(item.id, "restart_gnb", "gnb-west-1")], store)
            text = render_markdown(report)
            self.assertIn("Not signed (preview)", text)


if __name__ == "__main__":
    unittest.main()