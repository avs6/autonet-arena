"""Registry, remote adapter, A/B replay, users and partner-run isolation."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from anl4.api.auth import router as auth_router
from anl4.api.harness import router as harness_router
from anl4.assurance.incidents import Incident, Symptom
from anl4.auth.store import UserStore
from anl4.harness.adapters.remote.adapter import RemoteAdapter
from anl4.harness.conformance import run_conformance
from anl4.harness.contract.v1 import ToolSpec
from anl4.harness.gateway import Provider, ToolGateway
from anl4.harness.registry import HarnessRegistry
from anl4.harness.replay import run_replay
from anl4.harness.runs import RunStore


class RemoteHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        symptoms = body.get("symptoms", [])
        first = symptoms[0] if symptoms else {}
        if str(first.get("entity_id", "")).startswith("gnb-"):
            result = {
                "status": "diagnosed",
                "findings": [{"finding_id": "f1", "root_entity": first["entity_id"],
                              "fault_class": "gnb_unavailable", "confidence": 0.8,
                              "summary": "remote gNodeB diagnosis"}],
                "proposals": [{"proposal_id": "p1", "action": "restart_gnb",
                               "params": {"target": first["entity_id"]}}],
                "summary": "remote gNodeB diagnosis",
            }
        elif first.get("type") in {"route_lost", "n6_route_lost"}:
            result = {
                "status": "diagnosed",
                "findings": [{"finding_id": "f2", "root_entity": first["entity_id"],
                              "fault_class": "n6_route_lost", "confidence": 0.8,
                              "summary": "remote route diagnosis"}],
                "proposals": [{"proposal_id": "p2", "action": "restore_route",
                               "params": {"target": first["entity_id"]}}],
                "summary": "remote route diagnosis",
            }
        else:
            result = {"status": "undetermined", "findings": [], "proposals": [],
                      "summary": "no remote rule matched"}
        payload = json.dumps({"result": result,
                              "events": [{"type": "completed", "data": {}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


def resource_provider(params):
    if params.get("id") == "missing":
        raise KeyError("missing")
    return {"id": params["id"], "kind": "gnodeb"}


def gateway():
    return ToolGateway({"get_resource": Provider(
        ToolSpec(name="get_resource", description="read a resource"),
        resource_provider)})


def incident():
    return Incident(id="inc-1", scope="gnb-west-1", scope_ids=["gnb-west-1"],
                    symptoms=[Symptom("probe_failure", "gnb-west-1")])


class RegistryTests(unittest.TestCase):
    def test_defaults_register_and_remove(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = HarnessRegistry(Path(directory) / "harnesses.json")
            self.assertEqual({entry["name"] for entry in registry.list()},
                             {"rules", "deepagents"})
            registry.register("remote-demo", "remote", endpoint="http://127.0.0.1:9/x")
            self.assertIn("remote-demo", {entry["name"] for entry in registry.list()})
            with self.assertRaises(ValueError):
                registry.register("rules", "in-process")
            with self.assertRaises(ValueError):
                registry.remove("deepagents")
            registry.remove("remote-demo")

    def test_built_in_harnesses_pass_conformance(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = HarnessRegistry(Path(directory) / "harnesses.json")
            for name in ("rules", "deepagents"):
                report = registry.conformance(name)
                self.assertTrue(report["passed"], (name, report))


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), RemoteHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/investigate"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_remote_harness_passes_conformance(self):
        report = run_conformance(RemoteAdapter("remote", self.url))
        self.assertTrue(report["passed"], report)


class ReplayTests(unittest.TestCase):
    def test_two_harnesses_and_partner_run_isolation(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = HarnessRegistry(Path(directory) / "harnesses.json")
            runs = RunStore(Path(directory) / "runs.json")
            report = run_replay(registry, gateway(), incident(),
                                ["rules", "deepagents"], base_url="http://test",
                                runs=runs, partner_id="acme")
            self.assertEqual([result["status"] for result in report["results"]],
                             ["diagnosed", "diagnosed"])
            self.assertEqual({proposal["action"]
                              for result in report["results"]
                              for proposal in result["proposals"]}, {"restart_gnb"})
            self.assertEqual(len(runs.list("acme")), 2)
            self.assertEqual(runs.list("other"), [])


class AuthTests(unittest.TestCase):
    def test_create_and_authenticate(self):
        with tempfile.TemporaryDirectory() as directory:
            users = UserStore(Path(directory) / "users.json")
            created = users.create("partner-1", "partner", "acme")
            self.assertEqual(users.authenticate(created["token"])["partner_id"], "acme")
            self.assertIsNone(users.authenticate("wrong"))
            with self.assertRaises(ValueError):
                users.create("partner-1", "partner", "acme")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        root = Path(self.directory.name)
        self.registry = HarnessRegistry(root / "harnesses.json")
        self.runs = RunStore(root / "runs.json")
        self.users = UserStore(root / "users.json")
        self.gateway = gateway()
        app = FastAPI()
        app.include_router(harness_router)
        app.include_router(auth_router)

        class Store:
            def get(self, incident_id):
                return incident() if incident_id == "inc-1" else None

        class Assurance:
            store = Store()

        app.state.harness_registry = self.registry
        app.state.harness_runs = self.runs
        app.state.harness_gateway = self.gateway
        app.state.users = self.users
        app.state.assurance = Assurance()
        self.client = TestClient(app)
        self.console = {"X-ANL4-Console": "1"}

    def tearDown(self):
        self.directory.cleanup()

    def test_harness_list_conformance_and_replay(self):
        self.assertIn("rules", [entry["name"]
                                for entry in self.client.get("/api/harnesses").json()])
        report = self.client.post("/api/harnesses/rules/conformance").json()
        self.assertTrue(report["passed"])
        replay = self.client.post("/api/harness/replay", headers=self.console,
                                  json={"incident_id": "inc-1", "harnesses": ["rules"]})
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json()["results"][0]["status"], "diagnosed")

    def test_partner_sees_only_its_own_runs(self):
        partner = self.client.post("/api/auth/users", headers=self.console,
                                   json={"name": "partner-1", "role": "partner",
                                         "partner_id": "acme"}).json()
        operator = self.client.post("/api/auth/users", headers=self.console,
                                    json={"name": "operator-1", "role": "operator"}).json()
        partner_headers = {"Authorization": f"Bearer {partner['token']}"}
        operator_headers = {"Authorization": f"Bearer {operator['token']}"}
        self.assertEqual(self.client.get("/api/auth/whoami",
                                         headers=partner_headers).json()["role"], "partner")
        replay = self.client.post("/api/partner/replay", headers=partner_headers,
                                  json={"incident_id": "inc-1",
                                        "harnesses": ["rules"]})
        self.assertEqual(replay.status_code, 200)
        partner_runs = self.client.get("/api/partner/runs", headers=partner_headers).json()
        self.assertTrue(partner_runs)
        self.assertTrue(all(run["partner_id"] == "acme" for run in partner_runs))
        operator_runs = self.client.get("/api/partner/runs", headers=operator_headers).json()
        self.assertGreaterEqual(len(operator_runs), len(partner_runs))


if __name__ == "__main__":
    unittest.main()