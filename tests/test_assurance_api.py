"""The assurance API exposes incidents, proposals, autonomy and audit."""
import unittest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from anl4.api.assurance import router
from anl4.assurance.executor import ActionSpec
from anl4.assurance.state import AssuranceState
from anl4.domain.profile import load_profile
from anl4.domain.scenario import generate, load_scenario


class AssuranceApiTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        document = generate(load_scenario("dev-managed"),
                            pools=load_profile("laptop").pools.pool_map())
        state = AssuranceState(document=document, design={}, persist=False)
        state.catalog.register(ActionSpec(
            name="noop", certified=True, preconditions=[lambda params: True],
            apply=lambda params: self.events.append("apply"),
            verify=lambda params: self.events.append("verify") or True,
            rollback=lambda params: self.events.append("rollback")))
        app = FastAPI()
        app.include_router(router)
        app.state.assurance = state
        self.state = state
        self.client = TestClient(app)
        self.headers = {"X-ANL4-Console": "1"}

    def _incident(self):
        response = self.client.post("/api/assurance/symptoms", headers=self.headers, json={
            "symptoms": [{"type": "probe_failure", "entity_id": "gnb-west-1"},
                         {"type": "probe_failure", "entity_id": "gnb-west-2"}]})
        self.assertEqual(response.status_code, 200)
        return response.json()[0]

    def test_symptoms_correlate_to_one_incident(self):
        incident = self._incident()
        self.assertEqual(incident["scope"], "cran-west")
        self.assertEqual(response_count := len(self.client.get("/api/assurance/incidents").json()), 1)
        self.assertEqual(response_count, 1)

    def test_l3_proposal_waits_for_approval_then_verifies(self):
        incident = self._incident()
        proposal = self.client.post(
            f"/api/assurance/incidents/{incident['id']}/proposals", headers=self.headers,
            json={"action": "noop", "params": {"target": "gnb-west-1"}}).json()
        self.assertEqual(proposal["state"], "awaiting_approval")
        self.assertEqual(self.events, [])
        approved = self.client.post(
            f"/api/assurance/proposals/{proposal['id']}/approve", headers=self.headers,
            json={"user": "alice"}).json()
        self.assertEqual(approved["state"], "verified")
        self.assertEqual(approved["approved_by"], "alice")
        self.assertEqual(self.events, ["apply", "verify"])

    def test_l4_auto_executes_certified_actions(self):
        incident = self._incident()
        self.client.put("/api/assurance/autonomy", headers=self.headers,
                        json={"default_level": 4})
        proposal = self.client.post(
            f"/api/assurance/incidents/{incident['id']}/proposals", headers=self.headers,
            json={"action": "noop", "params": {"target": "gnb-west-1"}}).json()
        self.assertEqual(proposal["state"], "verified")

    def test_kill_switch_forces_approval(self):
        incident = self._incident()
        self.client.put("/api/assurance/autonomy", headers=self.headers,
                        json={"default_level": 4})
        self.client.post("/api/assurance/kill-switch", headers=self.headers,
                         json={"engage": True})
        proposal = self.client.post(
            f"/api/assurance/incidents/{incident['id']}/proposals", headers=self.headers,
            json={"action": "noop", "params": {"target": "gnb-west-1"}}).json()
        self.assertEqual(proposal["state"], "awaiting_approval")

    def test_decline_never_executes(self):
        incident = self._incident()
        proposal = self.client.post(
            f"/api/assurance/incidents/{incident['id']}/proposals", headers=self.headers,
            json={"action": "noop", "params": {"target": "gnb-west-1"}}).json()
        declined = self.client.post(
            f"/api/assurance/proposals/{proposal['id']}/decline", headers=self.headers,
            json={"user": "alice", "reason": "not authorised"}).json()
        self.assertEqual(declined["state"], "declined")
        self.assertEqual(self.events, [])

    def test_close_incident(self):
        incident = self._incident()
        closed = self.client.post(f"/api/assurance/incidents/{incident['id']}/close",
                                  headers=self.headers, json={"resolution": "done"})
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(closed.json()["status"], "closed")

    def test_restore_route_is_a_certified_action(self):
        self.assertIn("restore_route", self.state.catalog.names())
        self.assertTrue(self.state.catalog.get("restore_route").certified)

    def test_state_and_audit_are_visible(self):
        incident = self._incident()
        proposal = self.client.post(
            f"/api/assurance/incidents/{incident['id']}/proposals", headers=self.headers,
            json={"action": "noop", "params": {"target": "gnb-west-1"}}).json()
        self.client.post(f"/api/assurance/proposals/{proposal['id']}/approve",
                         headers=self.headers, json={"user": "alice"})
        state = self.client.get("/api/assurance/state").json()
        self.assertEqual(len(state["incidents"]), 1)
        self.assertEqual(state["autonomy"]["default_level"], 3)
        self.assertTrue(self.client.get("/api/assurance/audit").json())


if __name__ == "__main__":
    unittest.main()