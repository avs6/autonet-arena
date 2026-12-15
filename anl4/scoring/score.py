"""Score a run: join its answer key to what telemetry, harnesses and the executor did.

Nothing here feeds back into detection or diagnosis; it reads their records afterwards.
"""

from __future__ import annotations

import json
from datetime import datetime
from statistics import median

from anl4.faults.catalog import CATALOG
from anl4.faults.engine import program_label
from anl4.topology.models import Topology

MATCH_WINDOW_S = 90


def _t(iso: str | None) -> float | None:
    return datetime.fromisoformat(iso).timestamp() if iso else None


def related(topology: Topology, a: str, b: str) -> bool:
    if not (topology.has(a) and topology.has(b)):
        return a == b
    return a in topology.ancestors(b) or b in topology.ancestors(a)


def rca_score(finding: dict | None, fault: str, target: str) -> float:
    if not finding:
        return 0.0
    entity_ok = finding.get("root_entity") == target
    class_ok = finding.get("fault_class") == fault
    return 1.0 if entity_ok and class_ok else 0.5 if entity_ok or class_ok else 0.0


def score_run(run: dict, incidents: list[dict], proposals: list[dict], harness_runs: list[dict],
              topology: Topology) -> dict:
    """`run`, `incidents`, `proposals` and `harness_runs` are plain dicts (as stored)."""
    started = _t(run["started_at"])
    ended = _t(run.get("ended_at")) or max([_t(i["opened_at"]) for i in incidents] + [started])
    window = [incident for incident in incidents
              if started - 5 <= _t(incident["opened_at"]) <= ended + MATCH_WINDOW_S]
    used: set[str] = set()
    rows = []
    for injection in run["injections"]:
        if injection.get("error"):
            continue
        injected = _t(injection["injected_at"])
        candidates = [incident for incident in window
                      if incident["id"] not in used
                      and injected - 2 <= _t(incident["opened_at"]) <= injected + MATCH_WINDOW_S
                      and related(topology, incident["scope"], injection["target"])]
        incident = min(candidates, key=lambda item: item["opened_at"]) if candidates else None
        row = {"injection": injection["id"], "fault": injection["fault"], "target": injection["target"],
               "injected_at": injection["injected_at"], "detected": incident is not None}
        if incident:
            used.add(incident["id"])
            first_symptom = min(_t(symptom["first_seen"]) for symptom in incident["symptoms"])
            actions = [p for p in proposals if p["incident_id"] == incident["id"] and p.get("executed_at")]
            first_action = min(actions, key=lambda p: p["executed_at"]) if actions else None
            accepted = CATALOG[injection["fault"]].accepted_actions
            row.update(
                incident=incident["id"], scope=incident["scope"],
                detect_s=round(first_symptom - injected, 1),
                diagnose_s=(round(_t(incident["diagnosed_at"]) - _t(incident["opened_at"]), 1)
                            if incident.get("diagnosed_at") else None),
                finding=incident.get("finding"),
                rca=rca_score(incident.get("finding"), injection["fault"], injection["target"]),
                action=(f"{first_action['action']}({first_action['target']})" if first_action else None),
                action_correct=(first_action is not None and first_action["action"] in accepted
                                and related(topology, first_action["target"], injection["target"])),
                action_state=first_action["state"] if first_action else None,
                mttr_s=(round(_t(incident["resolved_at"]) - injected, 1) if incident.get("resolved_at") else None),
                harnesses={item["harness"]: {"rca": rca_score((item.get("findings") or [None])[0],
                                                               injection["fault"], injection["target"]),
                                             "fault_class": ((item.get("findings") or [{}])[0] or {}).get("fault_class"),
                                             "root_entity": ((item.get("findings") or [{}])[0] or {}).get("root_entity"),
                                             "tool_calls": item.get("tool_calls"), "latency_s": item.get("latency_s")}
                           for item in harness_runs if item["incident_id"] == incident["id"]},
            )
        rows.append(row)
    false_positives = [{"incident": incident["id"], "scope": incident["scope"], "opened_at": incident["opened_at"]}
                       for incident in window if incident["id"] not in used
                       and _t(incident["opened_at"]) <= ended]
    detected = [row for row in rows if row["detected"]]

    def mean(values):
        values = [value for value in values if value is not None]
        return round(sum(values) / len(values), 2) if values else None

    harness_names = sorted({name for row in detected for name in row.get("harnesses", {})})
    return {
        "run": run["id"], "kind": run["kind"], "started_at": run["started_at"], "ended_at": run.get("ended_at"),
        "params": run.get("params") or {},
        "injections": rows,
        "false_positives": false_positives,
        "summary": {
            "injected": len(rows), "detected": len(detected), "missed": len(rows) - len(detected),
            "false_positives": len(false_positives),
            "mean_detect_s": mean(row.get("detect_s") for row in detected),
            "mean_diagnose_s": mean(row.get("diagnose_s") for row in detected),
            "rca": mean(row.get("rca") for row in detected),
            "action_correct": mean(1.0 if row.get("action_correct") else 0.0
                                   for row in detected if row.get("action")),
            "mean_mttr_s": mean(row.get("mttr_s") for row in detected),
            "per_harness": {name: {"rca": mean(row["harnesses"][name]["rca"] for row in detected
                                               if name in row["harnesses"]),
                                   "runs": sum(name in row["harnesses"] for row in detected)}
                            for name in harness_names},
        },
    }


def trend_points(reports: list[dict], since: str) -> list[dict]:
    """One point per scored fault injected at or after `since`, oldest first. The values are the report's own."""
    keys = ("fault", "target", "injected_at", "detected", "incident", "diagnose_s", "mttr_s", "rca")
    points = [{"run": report["run"], **{key: row.get(key) for key in keys},
               "harnesses": {name: item["rca"] for name, item in row.get("harnesses", {}).items()}}
              for report in reports for row in report["injections"] if _t(row["injected_at"]) >= _t(since)]
    return sorted(points, key=lambda point: _t(point["injected_at"]))


# What a run records about itself rather than about the faults it was asked to inject.
NOT_THE_PROGRAM = ("harness", "planned", "skipped", "description")


def leaderboard(reports: list[dict]) -> list[dict]:
    """One ranked table per fault program, newest first. Each report is a run with one harness working alone.

    Accuracy ranks first, then verified fixes, then speed, then tool calls. A fault that telemetry never
    turned into an incident gave the harness nothing to look at, so it does not count for or against it.
    """
    programs: dict[str, list[dict]] = {}
    for report in sorted(reports, key=lambda item: item["started_at"], reverse=True):
        program = {key: value for key, value in report["params"].items() if key not in NOT_THE_PROGRAM}
        programs.setdefault(json.dumps([report["kind"], program], sort_keys=True), []).append(report)

    def middle(values):
        values = [value for value in values if value is not None]
        return round(median(values), 1) if values else None

    boards = []
    for group in programs.values():
        seen: dict[str, list[dict]] = {}
        for report in group:
            name = report["params"]["harness"]
            for row in report["injections"]:
                if row["detected"]:
                    finding = row["finding"] or {}
                    mine = finding.get("harness") == name
                    fixed = mine and row["action_state"] == "verified"
                    seen.setdefault(name, []).append({
                        "fault": row["fault"], "rca": row["rca"] if mine else 0.0, "fixed": fixed,
                        "diagnose_s": row["diagnose_s"] if mine else None,
                        "fix_s": row["mttr_s"] if fixed else None,
                        "tool_calls": row["harnesses"].get(name, {}).get("tool_calls")})
        rows = []
        for name, faults in seen.items():
            by_fault = {fault: [item["rca"] for item in faults if item["fault"] == fault]
                        for fault in sorted({item["fault"] for item in faults})}
            rows.append({
                "harness": name, "runs": sum(report["params"]["harness"] == name for report in group),
                "faults": len(faults), "rca": round(sum(item["rca"] for item in faults) / len(faults), 3),
                "fixed": sum(item["fixed"] for item in faults),
                **{key: middle(item[key] for item in faults) for key in ("diagnose_s", "fix_s", "tool_calls")},
                "by_fault": {fault: {"rca": round(sum(scores) / len(scores), 3), "count": len(scores)}
                             for fault, scores in by_fault.items()}})

        def standing(row):
            slow = float("inf")
            return (-row["rca"], -row["fixed"] / row["faults"],
                    *(slow if row[key] is None else row[key] for key in ("fix_s", "diagnose_s", "tool_calls")))

        rows.sort(key=standing)
        for index, row in enumerate(rows):
            tied = index and standing(row) == standing(rows[index - 1])
            row["rank"] = rows[index - 1]["rank"] if tied else index + 1
        if rows:
            boards.append({"program": program_label(group[0]["kind"], group[0]["params"]),
                           "last_run_at": group[0]["started_at"], "rows": rows})
    return boards


def markdown(report: dict) -> str:
    s = report["summary"]
    lines = [f"# Run {report['run']} ({report['kind']})", "",
             f"Started {report['started_at']}, ended {report.get('ended_at') or 'open'}.", "",
             f"- Injected **{s['injected']}**, detected **{s['detected']}**, missed **{s['missed']}**, "
             f"false positives **{s['false_positives']}**",
             f"- Mean detect {s['mean_detect_s']} s, diagnose {s['mean_diagnose_s']} s, MTTR {s['mean_mttr_s']} s",
             f"- RCA score {s['rca']}, action correct {s['action_correct']}", ""]
    for name, values in s["per_harness"].items():
        lines.append(f"- Harness `{name}`: RCA {values['rca']} over {values['runs']} incidents")
    lines += ["", "| Fault | Target | Detected | Detect s | Finding | RCA | Action | MTTR s |",
              "|---|---|---|---|---|---|---|---|"]
    for row in report["injections"]:
        finding = row.get("finding") or {}
        lines.append(f"| {row['fault']} | {row['target']} | {'yes' if row['detected'] else '**no**'} | "
                     f"{row.get('detect_s', '')} | {finding.get('fault_class', '')} @ {finding.get('root_entity', '')} | "
                     f"{row.get('rca', '')} | {row.get('action') or ''} {'✓' if row.get('action_correct') else ''} | "
                     f"{row.get('mttr_s') or ''} |")
    if report["false_positives"]:
        lines += ["", "False positives:", *[f"- {item['incident']} at {item['scope']}" for item in report["false_positives"]]]
    return "\n".join(lines) + "\n"
