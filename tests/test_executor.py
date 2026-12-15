import pytest

from anl4.executor.core import Action, Executor, Policy
from anl4.webhooks import alert_body


def make(tmp_path, *, level=3, two_person=False, verified=True, rev=None):
    applied = []
    state = {"rev": 1}
    actions = {"restart_gnb": Action("restart_gnb", ("gnb",), lambda target: applied.append(target) or "ok"),
               "reprovision_subscriber": Action("reprovision_subscriber", ("ue_block",),
                                                lambda target: applied.append(target) or "ok")}
    executor = Executor(actions, Policy(level=level, two_person=two_person),
                        kind_of={"g1": "gnb", "b1": "ue_block"}.get, current_rev=lambda: state["rev"],
                        verify=lambda proposal: verified, path=tmp_path / "executor.json", run_async=False)
    return executor, applied, state


def test_l3_waits_for_approval_and_two_person_needs_two_identities(tmp_path):
    executor, applied, _ = make(tmp_path, two_person=True)
    proposal = executor.submit("inc", "restart_gnb", "g1", source="rules")
    assert proposal.state == "awaiting_approval" and not applied
    executor.approve(proposal.id, "alice")
    with pytest.raises(ValueError):
        executor.approve(proposal.id, "alice")
    assert proposal.state == "awaiting_approval"
    executor.approve(proposal.id, "bob")
    assert proposal.state == "verified" and applied == ["g1"]


def test_l4_runs_every_action_without_approval_and_the_kill_switch_stops_it(tmp_path):
    executor, applied, _ = make(tmp_path, level=4)
    assert executor.submit("inc", "restart_gnb", "g1", source="rules").state == "verified"
    assert executor.submit("inc", "reprovision_subscriber", "b1", source="rules").state == "verified"
    executor.policy.kill_switch = True
    assert executor.submit("inc", "restart_gnb", "g1", source="rules").state == "awaiting_approval"
    assert applied == ["g1", "b1"]


def test_preconditions_reject_a_stale_topology_or_wrong_target_kind(tmp_path):
    executor, applied, state = make(tmp_path)
    stale = executor.submit("inc", "restart_gnb", "g1", source="rules")
    state["rev"] = 2
    executor.approve(stale.id, "alice")
    wrong = executor.submit("inc", "restart_gnb", "b1", source="rules")
    executor.approve(wrong.id, "alice")
    assert (stale.state, wrong.state) == ("rejected", "rejected") and not applied


def test_an_action_whose_symptoms_do_not_clear_is_unverified(tmp_path):
    executor, _, _ = make(tmp_path, level=4, verified=False)
    proposal = executor.submit("inc", "restart_gnb", "g1", source="llm")
    assert proposal.state == "unverified" and "escalated" in proposal.detail
    assert [entry["what"] for entry in executor.audit] == ["proposed", "unverified"]


def test_a_fix_that_waits_sends_one_alert_and_one_for_the_decision_and_hides_the_webhook(runtime, client, monkeypatch):
    sent, secret, console = [], "https://hooks.example/T0/secret", {"x-anl4-console": "1"}
    monkeypatch.setattr(runtime.alerts, "send", lambda incident_id, title, lines, link: sent.append((title, link)))
    alerts = {"kind": "slack", "url": secret, "console_url": "http://console.example/"}
    assert secret not in client.put("/api/settings", json={"alerts": alerts}, headers=console).text
    assert secret not in client.get("/api/settings").text
    client.put("/api/settings", json={"alerts": {**alerts, "url": "set"}}, headers=console)  # what the page sends back
    assert runtime.settings.alerts.url == secret
    bad = client.put("/api/settings", json={"alerts": {**alerts, "url": "secret-typo"}}, headers=console)
    assert bad.status_code == 422 and "secret-typo" not in bad.text
    gnb = runtime.topology().of_kind("gnb")[0]
    incident = runtime.incidents.new(gnb.id, 1)
    proposal = runtime.executor.submit(incident.id, "restart_gnb", gnb.id, "rules")
    runtime.executor.decline(proposal.id, "noc", "not now")
    link = f"http://console.example/#/incidents/{incident.id}"
    assert sent == [(f"Approval needed: restart_gnb on {gnb.name}", link), (f"Declined: restart_gnb on {gnb.name}", link)]
    assert alert_body("slack", "<!channel>", [], link)["text"].startswith("*&lt;!channel&gt;*")
