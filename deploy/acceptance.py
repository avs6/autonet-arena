"""Read-only end-to-end checks for the laptop profile and first VM ramp."""

import argparse
import json
from urllib.request import urlopen

import docker


def get_json(url: str) -> dict:
    with urlopen(url, timeout=15) as response:
        return json.load(response)


def check(base_url: str, expected_ues: int, expected_gnbs: int) -> dict:
    checks = []

    def record(name: str, passed: bool, evidence):
        checks.append({"name": name, "passed": bool(passed), "evidence": evidence})

    client = docker.from_env(timeout=15)
    try:
        for service in ("probe", "probe2", "probe3"):
            matches = client.containers.list(all=True, filters={
                "label": ["com.docker.compose.project=anl4-5g",
                          f"com.docker.compose.service={service}"]})
            if len(matches) != 1 or matches[0].status != "running":
                record(f"baseline {service} UE tunnel", False, "probe container missing or stopped")
                continue
            result = matches[0].exec_run(["python", "/lab/probe.py"])
            try:
                observation = json.loads(result.output.decode().strip().splitlines()[-1])
            except (ValueError, IndexError):
                observation = {"error": result.output.decode(errors="replace")[-300:]}
            record(f"baseline {service} UE tunnel",
                   result.exit_code == 0 and observation.get("status") == "healthy"
                   and observation.get("http_status") == 200, observation)
    finally:
        client.close()

    deployment = get_json(f"{base_url}/api/deployments")
    actual = deployment.get("actual", {})
    blocks = actual.get("blocks", [])
    managed_total = sum(block["expected_ues"] for block in blocks)
    managed_healthy = sum(sum(p.get("status") == "healthy" for p in block["probes"])
                          for block in blocks)
    managed_gnbs = {block["gnb_id"] for block in blocks}
    record("deployment converged", deployment["job"]["status"] == "ready",
           deployment["job"]["status"])
    record("managed UE tunnel HTTP probes", managed_total == expected_ues - 3
           and managed_healthy == managed_total,
           {"healthy": managed_healthy, "total": managed_total})
    record("gNodeB inventory", len(managed_gnbs) + 1 == expected_gnbs,
           {"managed": sorted(managed_gnbs), "compose": 1})

    samples = get_json(f"{base_url}/api/deployments/telemetry?history=1").get("samples", [])
    if samples:
        sample = samples[-1]
        amf = sample.get("nfs", {}).get("amf", {})
        ran_ues = amf.get("values", {}).get("ran_ue", 0)
        ran_gnbs = amf.get("values", {}).get("gnb", 0)
        record("AMF live registrations", amf.get("status") == "ok"
               and ran_ues >= expected_ues and ran_gnbs >= expected_gnbs,
               {"UEs": ran_ues, "gNodeBs": ran_gnbs})
        n6 = sample.get("n6", {})
        expected_route = n6.get("expected_route", {})
        route_present = expected_route in [
            {key: route.get(key) for key in ("dst", "gateway")}
            for route in n6.get("observed_routes", [])]
        record("N6 route and edge path", route_present and n6.get("edge_http_healthy")
               and n6.get("upf_http_healthy"), n6)
    else:
        record("telemetry available", False, "No sample yet; retry after 15 seconds")
    return {"status": "passed" if all(item["passed"] for item in checks) else "failed",
            "expected_ues": expected_ues, "expected_gnbs": expected_gnbs, "checks": checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8184")
    parser.add_argument("--ues", type=int, default=9)
    parser.add_argument("--gnbs", type=int, default=3)
    args = parser.parse_args()
    result = check(args.url.rstrip("/"), args.ues, args.gnbs)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "passed" else 1)
