"""Milestone 4 acceptance against a running console and the managed lab.

Covers the exit criteria:
- two concurrent faults open two incidents;
- at L3 nothing executes before a named approval;
- at L4 a certified action runs automatically and verifies;
- a forced verification failure rolls back and escalates;
- the kill switch forces approval;
- incidents are scored with the expected action.

Run the console against the `anl4-inventory` stack first, then:
    python deploy/m4_acceptance.py --url http://127.0.0.1:8187
"""

import argparse
import json
import subprocess
import sys
import time
import urllib.request


HEADERS = {"Content-Type": "application/json", "X-ANL4-Console": "1"}


def call(base, method, path, body=None, timeout=180):
    data = None if body is None else json.dumps(body).encode()
    headers = HEADERS if body is not None else {}
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def fail(message):
    print(f"FAIL  {message}")
    sys.exit(1)


def check(condition, message):
    if not condition:
        fail(message)
    print(f"PASS  {message}")


def wait_for(check_fn, description, timeout=120):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if check_fn():
            return True
        time.sleep(2)
    fail(f"timed out waiting for {description}")


def status(base):
    return call(base, "GET", "/api/managed/status")


def probes(base):
    summary = status(base)["summary"]
    return summary["probes_ok"], summary["ues"]


def wait_healthy(base, timeout=120):
    wait_for(lambda: probes(base) == (8, 8), "all probes healthy", timeout)


def chaos_incidents(base, detail, open_only=True):
    state = call(base, "GET", "/api/assurance/state")
    return [item for item in state["incidents"]
            if (not open_only or item["status"] == "open")
            and any(symptom["type"] == "chaos_injection"
                    and symptom.get("detail") == detail for symptom in item["symptoms"])]


def propose(base, incident_id, action, target):
    return call(base, "POST", f"/api/assurance/incidents/{incident_id}/proposals",
                {"action": action, "params": {"target": target}})


def scorecard(base, incident_id):
    state = call(base, "GET", "/api/assurance/state")
    return next(item for item in state["incidents"] if item["id"] == incident_id).get("scorecard")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8187")
    parser.add_argument("--stack", default="anl4-inventory")
    args = parser.parse_args()
    base = args.url.rstrip("/")

    if probes(base) != (8, 8):
        fail("the managed lab must be 8/8 before the acceptance run")
    call(base, "PUT", "/api/assurance/autonomy", {"default_level": 3, "kill_switch": False})
    call(base, "POST", "/api/assurance/chaos/stop", {})

    print("== two concurrent faults ==")
    call(base, "POST", "/api/assurance/chaos/start", {
        "seed": 42, "mean_interval_s": 2, "ttl_s": 300,
        "max_concurrent": 2, "faults": ["gnb-down"]})
    wait_for(lambda: len(chaos_incidents(base, "gnb-down")) >= 2,
             "two concurrent incidents", 120)
    incidents = chaos_incidents(base, "gnb-down")
    scopes = {item["scope"] for item in incidents}
    check(len(scopes) == 2, f"two distinct incidents opened: {sorted(scopes)}")
    wait_for(lambda: probes(base)[0] < 8, "probe impact", 30)
    check(probes(base)[0] < 8, f"probes observed impact: {probes(base)}")

    print("== L3 requires a named approval ==")
    first = incidents[0]
    proposal = propose(base, first["id"], "restart_gnb", first["scope"])
    check(proposal["state"] == "awaiting_approval", "L3 proposal waits for approval")
    approved = call(base, "POST", f"/api/assurance/proposals/{proposal['id']}/approve",
                    {"user": "acceptance-operator"})
    check(approved["state"] == "verified" and approved["approved_by"] == "acceptance-operator",
          "L3 approval executes and verifies")

    print("== L4 auto-executes a certified action ==")
    call(base, "PUT", "/api/assurance/autonomy", {"default_level": 4})
    second = incidents[1]
    auto = propose(base, second["id"], "restart_gnb", second["scope"])
    check(auto["state"] == "verified", "L4 certified action runs and verifies")

    call(base, "POST", "/api/assurance/chaos/stop", {})
    wait_healthy(base)
    for incident in (first, second):
        wait_for(lambda incident=incident: chaos_incidents(base, "gnb-down", open_only=False)
                 and next(item for item in chaos_incidents(base, "gnb-down", open_only=False)
                          if item["id"] == incident["id"])["status"] == "closed",
                 "chaos incident closed", 60)
        score = scorecard(base, incident["id"])
        check(score and score.get("action_correct") is True,
              f"{incident['scope']} scored action_correct")

    print("== production rollback on failed verification ==")
    call(base, "PUT", "/api/assurance/autonomy", {"default_level": 4})
    call(base, "POST", "/api/assurance/chaos/start", {
        "seed": 31, "mean_interval_s": 2, "ttl_s": 300,
        "max_concurrent": 1, "faults": ["n6-route-lost"]})
    wait_for(lambda: chaos_incidents(base, "n6-route-lost"), "N6 incident", 120)
    route_incident = chaos_incidents(base, "n6-route-lost")[0]
    site = route_incident["scope"]
    edge = f"{args.stack}-{site}-edge"
    subprocess.run(["docker", "stop", edge], capture_output=True)
    time.sleep(2)
    rolled = propose(base, route_incident["id"], "restore_route", site)
    check(rolled["state"] == "rolled_back", "failed verification rolls back")
    subprocess.run(["docker", "start", edge], capture_output=True)
    time.sleep(3)
    verified = propose(base, route_incident["id"], "restore_route", site)
    check(verified["state"] == "verified", "restored route verifies after the edge returns")
    call(base, "POST", "/api/assurance/chaos/stop", {})
    wait_healthy(base)
    score = scorecard(base, route_incident["id"])
    check(score and score.get("action_correct") is True,
          f"{site} scored action_correct")

    print("== kill switch forces approval ==")
    incident = call(base, "POST", "/api/assurance/symptoms", {
        "symptoms": [{"type": "acceptance", "entity_id": "gnb-west-1"}]})[0]
    call(base, "PUT", "/api/assurance/autonomy", {"default_level": 4})
    call(base, "POST", "/api/assurance/kill-switch", {"engage": True})
    blocked = propose(base, incident["id"], "restart_gnb", "gnb-west-1")
    check(blocked["state"] == "awaiting_approval", "kill switch blocks auto-execution")
    call(base, "POST", f"/api/assurance/proposals/{blocked['id']}/decline",
         {"user": "acceptance-operator", "reason": "kill switch engaged"})
    call(base, "POST", "/api/assurance/kill-switch", {"engage": False})
    call(base, "POST", f"/api/assurance/incidents/{incident['id']}/close",
         {"resolution": "acceptance run complete"})

    call(base, "PUT", "/api/assurance/autonomy", {"default_level": 3})
    wait_healthy(base)
    print("MILESTONE 4 ACCEPTANCE PASSED")


if __name__ == "__main__":
    main()