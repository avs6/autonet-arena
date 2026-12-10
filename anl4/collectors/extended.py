"""Docker lifecycle, NF logs, resource and N6 link evidence."""

import re
import time
from datetime import datetime, timezone


LOG_PATTERN = re.compile(r"NG Setup|Registration|PFCP|PDU Session|sm-context|GTP-U", re.I)
_event_cursor = 0
_seen_events: set[tuple] = set()
_log_tail: dict[str, str] = {}
_last_resource_at = 0.0
_resources: dict = {}
_links: dict = {}


def _exec_text(container, command):
    try:
        result = container.exec_run(command)
        return result.output.decode(errors="replace") if result.exit_code == 0 else None
    except Exception:
        return None


def _docker_events(driver):
    global _event_cursor
    now = int(time.time())
    since = _event_cursor or now - 10
    _event_cursor = now
    result = []
    try:
        for event in driver.client.events(since=since, until=now, decode=True,
                                          filters={"type": "container"}):
            actor = event.get("Actor", {})
            attrs = actor.get("Attributes", {})
            if attrs.get("anl4.managed") != "true" and attrs.get("com.docker.compose.project") != "anl4-5g":
                continue
            key = (event.get("timeNano"), actor.get("ID"), event.get("Action"))
            if key in _seen_events:
                continue
            _seen_events.add(key)
            result.append({"at": datetime.fromtimestamp(event.get("time", now), timezone.utc).isoformat(),
                           "entity_id": attrs.get("anl4.entity") or attrs.get("com.docker.compose.service") or actor.get("ID", "")[:12],
                           "action": event.get("Action"), "container_id": actor.get("ID"),
                           "role": attrs.get("anl4.role", "compose")})
        if len(_seen_events) > 5000:
            _seen_events.clear()
    except Exception as error:
        return {"status": "unavailable", "detail": type(error).__name__, "events": []}
    return {"status": "ok", "events": result[-200:]}


def _nf_logs(services):
    result = []
    for service, container in services.items():
        if container is None:
            continue
        output = _exec_text(container, ["tail", "-n", "80",
                                        f"/opt/open5gs/var/log/open5gs/{service}.log"])
        if output is None:
            continue
        lines = output.splitlines()
        old = _log_tail.get(service)
        start = max((index + 1 for index, line in enumerate(lines) if line == old), default=0)
        _log_tail[service] = lines[-1] if lines else old or ""
        for line in lines[start:]:
            if LOG_PATTERN.search(line):
                result.append({"service": service, "line": line[-700:]})
    return result[-100:]


def _stats(container):
    try:
        if container.status != "running":
            return {"status": container.status}
        raw = container.stats(stream=False, one_shot=True)
        memory = raw.get("memory_stats", {})
        cpu = raw.get("cpu_stats", {})
        return {"status": "ok", "memory_bytes": memory.get("usage"),
                "memory_limit_bytes": memory.get("limit"),
                "cpu_usage_ns": cpu.get("cpu_usage", {}).get("total_usage")}
    except Exception as error:
        return {"status": "unavailable", "detail": type(error).__name__}


def _link_state(services):
    upf = services.get("upf")
    if upf is None:
        return {"status": "unavailable"}
    route = _exec_text(upf, ["ip", "-j", "route", "show", "10.203.30.0/24"])
    qdisc = _exec_text(upf, ["tc", "-s", "qdisc", "show"])
    rx = _exec_text(upf, ["cat", "/sys/class/net/eth0/statistics/rx_bytes"])
    tx = _exec_text(upf, ["cat", "/sys/class/net/eth0/statistics/tx_bytes"])
    return {"status": "ok" if route is not None else "unavailable",
            "route_json": route, "qdisc": qdisc,
            "rx_bytes": int(rx.strip()) if rx and rx.strip().isdigit() else None,
            "tx_bytes": int(tx.strip()) if tx and tx.strip().isdigit() else None}


def sample_extended(driver, managed, services):
    global _last_resource_at, _resources, _links
    events = _docker_events(driver)
    logs = _nf_logs(services)
    if time.monotonic() - _last_resource_at >= 60:
        _resources = {entity_id: _stats(container) for entity_id, container in managed.items()}
        _resources.update({f"nf-{service}-live": _stats(container)
                           for service, container in services.items() if container})
        _links = _link_state(services)
        _last_resource_at = time.monotonic()
    return {"docker_events": events, "nf_logs": logs,
            "container_resources": _resources, "link_state": _links}
