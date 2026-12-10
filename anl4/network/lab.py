"""Operate the isolated 5G lab from the Docker host."""

import argparse
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EDGE_URL = "http://10.203.30.10:8080/health"
SUBSCRIBERS = ("UE-01", "UE-02", "UE-03")
PROBE_FAILURES = {"unreachable", "missing_tunnel", "unexpected_response"}


def compose(*args, env=None, check=True, timeout=15):
    result = subprocess.run(
        ["docker", "compose", *args], cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", timeout=timeout, env=env,
    )
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result


def subscriber_services(subscriber):
    index = SUBSCRIBERS.index(subscriber) + 1
    suffix = "" if index == 1 else str(index)
    return f"ue{suffix}", f"probe{suffix}", f"imsi-99970000000000{index}"


def subscriber_probe(subscriber=SUBSCRIBERS[0]):
    _, probe, _ = subscriber_services(subscriber)
    result = compose("exec", "-T", probe, "python", "/lab/probe.py", check=False)
    if result.returncode not in (0, 1) or not result.stdout.strip():
        raise RuntimeError(result.stderr.strip() or "Subscriber probe did not run")
    return json.loads(result.stdout)


def session_status(subscriber=SUBSCRIBERS[0]):
    ue, _, imsi = subscriber_services(subscriber)
    parts = compose(
        "exec", "-T", ue, "sh", "-ec",
        'cli=/UERANSIM/build/nr-cli; "$cli" "$1" -e status; printf "\\n---\\n"; '
        '"$cli" "$1" -e ps-list; printf "\\n---\\n%s\\n" "$LAB_DNN"',
        "--", imsi,
    ).stdout.split("\n---\n")
    if len(parts) != 3 or "rm-state:" not in parts[0]:
        raise RuntimeError(f"Registration telemetry unavailable for {subscriber}")
    registration, sessions, requested_dnn = parts
    requested_dnn = requested_dnn.strip()
    active = bool(re.search(r"^\s*state: PS-ACTIVE\s*$", sessions, re.M))
    recent_log = "" if active else compose("logs", "--no-color", "--tail", "35", ue).stdout
    return {
        "subscriber": subscriber,
        "registered": bool(re.search(r"^rm-state: RM-REGISTERED\s*$", registration, re.M)),
        "session_active": active,
        "requested_dnn": requested_dnn,
        "provisioned_dnn": "internet",
        "session_details": sessions.strip(),
        "session_events": [
            line.partition(" | ")[2]
            for line in recent_log.splitlines()
            if any(marker in line for marker in (
                "PDU Session Establishment Reject",
                "PDU Session establishment failure",
                "DNN_NOT_SUPPORTED_OR_NOT_SUBSCRIBED",
            ))
        ],
    }


def n6_status():
    route = compose("exec", "-T", "upf", "sh", "/lab/n6-route.sh", "status")
    edge = compose("exec", "-T", "n6-router", "wget", "-qO-", "-T", "2", EDGE_URL, check=False)
    upf = compose("exec", "-T", "upf", "curl", "-fsS", "--max-time", "2", EDGE_URL, check=False)
    return {
        "expected_route": {"dst": "10.203.30.0/24", "gateway": "10.203.20.2"},
        "observed_routes": json.loads(route.stdout),
        "edge_http_healthy": edge.returncode == 0 and edge.stdout.strip() == "anl4-edge-ok",
        "upf_http_healthy": upf.returncode == 0 and upf.stdout.strip() == "anl4-edge-ok",
    }


def set_route(action):
    compose("exec", "-T", "upf", "sh", "/lab/n6-route.sh", action)


def configure_dnn(dnn):
    # Recreate the probe with the UE so it follows the new tunnel namespace.
    env = {**os.environ, "ANL4_LAB_DNN_UE2": dnn}
    compose("up", "-d", "--no-deps", "--force-recreate", "ue2", "probe2", env=env, timeout=60)


def running_services():
    return set(compose("ps", "--status", "running", "--services").stdout.splitlines())


def subscriber_observation(subscriber):
    try:
        session = session_status(subscriber)
    except (RuntimeError, subprocess.TimeoutExpired):
        session = {"subscriber": subscriber, "registered": None, "session_active": None}
    try:
        probe = subscriber_probe(subscriber)
    except (RuntimeError, subprocess.TimeoutExpired, ValueError):
        probe = {"status": "unavailable"}
    _, _, imsi = subscriber_services(subscriber)
    return {"subscriber": subscriber, "imsi": imsi.removeprefix("imsi-"),
            "session": session, "probe": probe}


def snapshot():
    with ThreadPoolExecutor(max_workers=5) as pool:
        subscribers = [pool.submit(subscriber_observation, name) for name in SUBSCRIBERS]
        edge = pool.submit(n6_status)
        services = pool.submit(running_services)
        fleet = [task.result() for task in subscribers]
        path = edge.result()
        running = services.result()
    affected = [entry for entry in fleet if entry["probe"]["status"] in PROBE_FAILURES]
    unknown = [entry for entry in fleet if entry["probe"]["status"] == "unavailable"]
    focus = (affected or unknown or fleet)[0]
    return {
        "subscriber": focus["session"],
        "ue_http": focus["probe"],
        "subscribers": fleet,
        "impact": {"total": len(fleet), "affected": len(affected), "unknown": len(unknown),
                   "affected_ues": [entry["subscriber"] for entry in affected]},
        "n6": path,
        "ran": {"gnb_running": "gnb" in running},
        "edge_running": "edge" in running,
    }


def fleet_healthy():
    with ThreadPoolExecutor(max_workers=len(SUBSCRIBERS)) as pool:
        try:
            return all(probe["status"] == "healthy" for probe in pool.map(subscriber_probe, SUBSCRIBERS))
        except (RuntimeError, subprocess.TimeoutExpired):
            return False


def wait_for(predicate, description):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(1)
    raise RuntimeError(f"Timed out waiting for {description}")


def simulate_fault(action):
    wait_for(fleet_healthy, "healthy baseline for all subscribers")
    if action == "n6-outage":
        set_route("fail")
    elif action == "dnn-mismatch":
        configure_dnn("invalid-lab")
        wait_for(dnn_mismatch_observed, "registered UE with a rejected PDU session")
    elif action == "edge-app-down":
        compose("stop", "-t", "2", "edge")
    elif action == "gnb-down":
        compose("stop", "-t", "2", "gnb")
    else:
        raise ValueError("Unknown lab fault")


def reset_lab():
    set_route("restore")
    running = running_services()
    if "edge" not in running:
        compose("start", "edge")
    if "gnb" not in running:
        env = {**os.environ, "ANL4_LAB_DNN_UE2": "internet"}
        compose("up", "-d", "--no-deps", "--force-recreate", "gnb", "ue", "ue2", "ue3",
                "probe", "probe2", "probe3", env=env, timeout=60)
    elif session_status("UE-02")["requested_dnn"] != "internet":
        configure_dnn("internet")
    wait_for(fleet_healthy, "subscriber HTTP recovery")


def dnn_mismatch_observed():
    try:
        status = session_status("UE-02")
    except (RuntimeError, subprocess.TimeoutExpired):
        return False
    return status["registered"] and not status["session_active"] and bool(status["session_events"])


def main():
    from anl4.faults.catalog import FAULTS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("status", "reset", *FAULTS))
    action = parser.parse_args().action
    if action == "reset":
        reset_lab()
    elif action != "status":
        simulate_fault(action)
    print(json.dumps(snapshot(), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error)) from error
