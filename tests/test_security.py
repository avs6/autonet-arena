from fastapi.testclient import TestClient

from anl4.executor.core import Action

CONSOLE = {"x-anl4-console": "1"}


def test_every_write_route_has_a_role_guard(client):
    unguarded = [route.path for route in client.app.routes
                 if set(getattr(route, "methods", None) or ()) & {"POST", "PUT", "PATCH", "DELETE"}
                 and not any(getattr(dep.call, "required_role", None) for dep in route.dependant.dependencies)
                 and route.path not in {"/mcp", "/api/tools/{tool}"}]  # these take a per-incident tool token
    assert unguarded == []


def test_writes_need_an_identity_with_the_right_role(client, runtime):
    viewer = runtime.users.create("vic", "viewer")["token"]
    operator = runtime.users.create("olga", "operator")["token"]
    assert client.post("/api/lab/clear-all").status_code == 401
    assert client.post("/api/lab/clear-all", headers={"Authorization": f"Bearer {viewer}"}).status_code == 403
    assert client.post("/api/lab/clear-all", headers={"Authorization": f"Bearer {operator}"}).status_code == 200
    assert client.post("/api/lab/clear-all", headers=CONSOLE).status_code == 200
    assert client.post("/api/lab/clear-all", headers={**CONSOLE, "origin": "http://evil.example"}).status_code == 401
    assert client.post("/api/users", json={"name": "x", "role": "admin"},
                       headers={"Authorization": f"Bearer {operator}"}).status_code == 403


def test_two_person_approval_needs_two_tokens_and_records_who(client, runtime):
    runtime.executor.actions = {"restart_gnb": Action("restart_gnb", ("gnb",), True, lambda target: "ok")}
    runtime.executor.run_async = False
    runtime.executor.verify = lambda proposal: True
    runtime.policy.two_person = True
    a = runtime.users.create("ann", "operator")["token"]
    b = runtime.users.create("ben", "operator")["token"]
    proposal = runtime.executor.submit("inc", "restart_gnb", "cran-1-gnb-1", source="rules")
    url = f"/api/proposals/{proposal.id}/approve"
    assert client.post(url, headers={"Authorization": f"Bearer {a}"}).json()["state"] == "awaiting_approval"
    assert client.post(url, headers={"Authorization": f"Bearer {a}"}).status_code == 409
    done = client.post(url, headers={"Authorization": f"Bearer {b}"}).json()
    assert done["state"] == "verified" and done["approvals"] == ["ann", "ben"]


def test_other_networks_are_refused(runtime):
    from anl4.app import create_app
    outside = TestClient(create_app(runtime), client=("203.0.113.9", 4000))
    assert outside.get("/api/health").status_code == 403
