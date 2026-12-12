"""Conformance-lite for the tier-1 facade against the published TMF v4 schemas.

This is not the TM Forum CTK. It downloads the public Swagger documents, then
checks operation coverage, model fields and live payloads (unknown fields,
required fields, scalar types and enums). Results are honest: an operation we do
not expose is a gap, and a payload field the schema does not define is a fail.
"""
from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SPEC_FILES = {
    "TMF639": ("tmf639.json",
               "https://raw.githubusercontent.com/tmforum-apis/TMF639_ResourceInventory/"
               "main/TMF639-ResourceInventory-v4.0.0.swagger.json"),
    "TMF642": ("tmf642.json",
               "https://raw.githubusercontent.com/tmforum-apis/TMF642_AlarmManagement/"
               "main/TMF642-Alarm-v4.0.0.swagger.json"),
    "TMF652": ("tmf652.json",
               "https://raw.githubusercontent.com/tmforum-apis/TMF652_ResourceOrderManagement/"
               "main/TMF652-ResourceOrder-v4.0.0.swagger.json"),
    "TMF656": ("tmf656.json",
               "https://raw.githubusercontent.com/tmforum-apis/TMF656_ServiceProblemManagement/"
               "main/TMF656-ServiceProblem-v4.0.0.swagger.json"),
    "TMF688": ("tmf688.json",
               "https://raw.githubusercontent.com/tmforum-apis/TMF688-Event/"
               "master/TMF688-Event-v4.0.0.swagger.json"),
}

PREFIXES = {
    "TMF639": "/tmf-api/resourceInventoryManagement/v4",
    "TMF642": "/tmf-api/alarmManagement/v4",
    "TMF652": "/tmf-api/resourceOrderManagement/v4",
    "TMF656": "/tmf-api/serviceProblemManagement/v4",
    "TMF688": "/tmf-api/eventManagement/v4",
}

MAPPINGS = [
    {"api": "TMF639", "spec": "/resource", "ours": "/resource",
     "methods": ["get", "post"], "definition": "Resource"},
    {"api": "TMF639", "spec": "/resource/{id}", "ours": "/resource/{resource_id}",
     "methods": ["get", "patch", "delete"], "definition": "Resource"},
    {"api": "TMF642", "spec": "/alarm", "ours": "/alarm",
     "methods": ["get"], "definition": "Alarm"},
    {"api": "TMF642", "spec": "/alarm/{id}", "ours": "/alarm/{alarm_id}",
     "methods": ["get", "patch"], "definition": "Alarm"},
    {"api": "TMF656", "spec": "/serviceProblem", "ours": "/serviceProblem",
     "methods": ["get"], "definition": "ServiceProblem"},
    {"api": "TMF656", "spec": "/serviceProblem/{id}", "ours": "/serviceProblem/{problem_id}",
     "methods": ["get", "patch"], "definition": "ServiceProblem"},
    {"api": "TMF652", "spec": "/resourceOrder", "ours": "/resourceOrder",
     "methods": ["get", "post"], "definition": "ResourceOrder"},
    {"api": "TMF652", "spec": "/resourceOrder/{id}", "ours": "/resourceOrder/{order_id}",
     "methods": ["get"], "definition": "ResourceOrder"},
    {"api": "TMF688", "spec": "/hub", "ours": "/hub",
     "methods": ["post"], "definition": "EventSubscription"},
    {"api": "TMF688", "spec": "/hub/{id}", "ours": "/hub/{hub_id}",
     "methods": ["delete"], "definition": "EventSubscription"},
]

LIVE_PATHS = {
    "TMF639": "/resource?limit=100",
    "TMF642": "/alarm?limit=100",
    "TMF656": "/serviceProblem?limit=100",
    "TMF652": "/resourceOrder?limit=100",
    "TMF688": "/hub",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_specs(directory: Path, fetch: bool = True) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    specs = {}
    for api, (filename, url) in SPEC_FILES.items():
        path = directory / filename
        if not path.exists() and fetch:
            try:
                urllib.request.urlretrieve(url, path)
            except Exception:  # noqa: BLE001 - offline is a supported mode
                continue
        if path.exists():
            try:
                specs[api] = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
    return specs


def _resolve(spec: dict, node: dict) -> dict:
    ref = node.get("$ref")
    if not ref:
        return node
    name = ref.rsplit("/", 1)[-1]
    return spec.get("definitions", {}).get(name, {})


def definition(spec: dict, name: str) -> tuple[dict, list[str]]:
    """Merged properties and required list, following allOf refs."""
    node = spec.get("definitions", {}).get(name, {})
    return _merge_node(spec, node)


def _merge_node(spec: dict, node: dict) -> tuple[dict, list[str]]:
    props = dict(node.get("properties") or {})
    required = list(node.get("required") or [])
    for part in node.get("allOf") or []:
        resolved = _resolve(spec, part)
        if resolved:
            sub_props, sub_required = _merge_node(spec, resolved)
            props.update(sub_props)
            required += [item for item in sub_required if item not in required]
    return props, required


def _value_problems(value, prop: dict, spec: dict, where: str) -> list[str]:
    if value is None:
        return []
    resolved = _resolve(spec, prop) if prop.get("$ref") else prop
    kind = resolved.get("type")
    if not kind and "properties" in resolved:
        kind = "object"
    problems: list[str] = []
    if kind == "array":
        if not isinstance(value, list):
            return [f"{where}: expected array, got {type(value).__name__}"]
        items = prop.get("items") or resolved.get("items") or {}
        for index, item in enumerate(value):
            problems += _value_problems(item, items, spec, f"{where}[{index}]")
        return problems
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{where}: expected object, got {type(value).__name__}"]
        props, required = _merge_node(spec, resolved)
        if props:
            for item in required:
                if item not in value:
                    problems.append(f"{where}: missing required {item}")
            for key, item in value.items():
                if key in props:
                    problems += _value_problems(item, props[key], spec, f"{where}.{key}")
                elif not key.startswith("@"):
                    problems.append(f"{where}.{key}: field not in the definition")
        return problems
    expected = {"string": str, "integer": int, "number": (int, float),
                "boolean": bool}.get(kind)
    if expected is not None and not isinstance(value, expected):
        problems.append(f"{where}: expected {kind}, got {type(value).__name__}")
    if kind == "integer" and isinstance(value, bool):
        problems.append(f"{where}: expected integer, got boolean")
    enum = resolved.get("enum")
    if enum and value not in enum:
        problems.append(f"{where}: {value!r} not in {enum}")
    return problems


def validate_sample(spec: dict, definition_name: str, sample: dict) -> list[str]:
    props, required = definition(spec, definition_name)
    problems = [f"missing required {name}" for name in required if name not in sample]
    for key, value in sample.items():
        if key in props:
            problems += _value_problems(value, props[key], spec, key)
        elif key.startswith("@"):
            continue
        else:
            problems.append(f"{key}: field not in {definition_name}")
    return problems


def model_problems(model, spec: dict, definition_name: str) -> list[str]:
    props, required = definition(spec, definition_name)
    fields = set()
    for name, field in getattr(model, "model_fields", {}).items():
        fields.add(field.alias or name)
    problems = [f"{name}: model is missing a required field" for name in required
                if name not in fields]
    problems += [f"{name}: model field is not in {definition_name}" for name in fields
                 if name not in props and not name.startswith("@")]
    return problems


def check_operations(our_openapi: dict, specs: dict) -> list[dict]:
    checks = []
    paths = our_openapi.get("paths", {})
    for mapping in MAPPINGS:
        spec = specs.get(mapping["api"])
        if spec is None:
            checks.append({"api": mapping["api"], "name": f"schema {mapping['spec']}",
                           "status": "gap", "detail": "the published schema is not cached"})
            continue
        spec_paths = spec.get("paths", {})
        if mapping["spec"] not in spec_paths:
            checks.append({"api": mapping["api"], "name": f"schema {mapping['spec']}",
                           "status": "gap", "detail": "the mapping names a path not in the schema"})
            continue
        ours = mapping["ours"]
        our_paths = paths.get(PREFIXES[mapping["api"]] + ours, {})
        for method in mapping["methods"]:
            in_spec = method in spec_paths[mapping["spec"]]
            in_ours = bool(our_paths) and method in our_paths
            if in_ours and in_spec:
                checks.append({"api": mapping["api"],
                               "name": f"{method.upper()} {mapping['spec']}",
                               "status": "pass", "detail": ""})
            elif in_ours and not in_spec:
                checks.append({"api": mapping["api"],
                               "name": f"{method.upper()} {mapping['spec']}",
                               "status": "gap", "detail": "not in the published schema"})
            else:
                checks.append({"api": mapping["api"],
                               "name": f"{method.upper()} {mapping['spec']}",
                               "status": "gap", "detail": "not exposed by the facade"})
    return checks


def check_models(specs: dict) -> list[dict]:
    from anl4.tmf.models import (Alarm, EventSubscription, Resource, ResourceOrder,
                                 ServiceProblem)
    models = {"Resource": Resource, "Alarm": Alarm, "ServiceProblem": ServiceProblem,
              "ResourceOrder": ResourceOrder, "EventSubscription": EventSubscription}
    checks = []
    for name, model in models.items():
        api = {"Resource": "TMF639", "Alarm": "TMF642", "ServiceProblem": "TMF656",
               "ResourceOrder": "TMF652", "EventSubscription": "TMF688"}[name]
        spec = specs.get(api)
        if spec is None:
            continue
        problems = model_problems(model, spec, name)
        checks.append({"api": api, "name": f"model {name}",
                       "status": "fail" if problems else "pass",
                       "detail": "; ".join(problems[:8])})
    return checks


def check_samples(specs: dict, samples: dict) -> list[dict]:
    checks = []
    definitions = {"TMF639": "Resource", "TMF642": "Alarm", "TMF656": "ServiceProblem",
                   "TMF652": "ResourceOrder", "TMF688": "EventSubscription"}
    for api, definition_name in definitions.items():
        spec = specs.get(api)
        if spec is None:
            continue
        items = samples.get(api) or []
        if not items:
            checks.append({"api": api, "name": f"live {definition_name} payloads",
                           "status": "gap", "detail": "no samples returned"})
            continue
        problems: list[str] = []
        for index, item in enumerate(items[:100]):
            found = validate_sample(spec, definition_name, item)
            problems += [f"[{index}] {problem}" for problem in found]
        checks.append({"api": api, "name": f"live {definition_name} payloads ({len(items)})",
                       "status": "fail" if problems else "pass",
                       "detail": "; ".join(problems[:8])})
    resources = samples.get("TMF639") or []
    if resources:
        def view_type(item: dict) -> str | None:
            return (item.get("resourceSpecification") or {}).get("id") or item.get("resourceType")
        for resource_type in ("Cell", "UPF"):
            present = [item for item in resources if view_type(item) == resource_type]
            checks.append({"api": "TMF639", "name": f"{resource_type} resource present",
                           "status": "pass" if present else "fail",
                           "detail": "" if present else f"no {resource_type} resource in the inventory"})
            if present:
                linked = all(item.get("resourceRelationship") for item in present)
                checks.append({"api": "TMF639",
                               "name": f"{resource_type} has a resourceRelationship",
                               "status": "pass" if linked else "fail",
                               "detail": "" if linked else "no containedBy relationship"})
    return checks


def fetch_samples(base_url: str) -> dict:
    samples = {}
    for api, path in LIVE_PATHS.items():
        url = base_url.rstrip("/") + PREFIXES[api] + path
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
        except Exception:  # noqa: BLE001 - a missing endpoint is reported as no samples
            continue
        if isinstance(body, dict):
            body = [body]
        samples[api] = body
    return samples


def run(our_openapi: dict, specs: dict, samples: dict | None = None) -> dict:
    checks = check_operations(our_openapi, specs)
    checks += check_models(specs)
    if samples is not None:
        checks += check_samples(specs, samples)
    counts = {"pass": 0, "gap": 0, "fail": 0}
    for check in checks:
        counts[check["status"]] = counts.get(check["status"], 0) + 1
    return {"generated_at": _now(), "checks": checks, "summary": counts,
            "mode": "live" if samples is not None else "schema"}


def render_markdown(result: dict) -> str:
    summary = result["summary"]
    lines = ["# TMF tier-1 conformance (lite)", "",
             f"Generated {result['generated_at']} · mode **{result['mode']}**", "",
             f"**{summary.get('pass', 0)} pass · {summary.get('gap', 0)} gap · "
             f"{summary.get('fail', 0)} fail**", "",
             "| API | Check | Status | Detail |", "| --- | --- | --- | --- |"]
    for check in result["checks"]:
        detail = (check.get("detail") or "").replace("|", "\\|")[:160]
        lines.append(f"| {check['api']} | {check['name']} | {check['status']} | {detail} |")
    lines += ["", "`gap` means the facade does not expose it (or the published schema "
              "does not define it); `fail` means a payload or model does not match."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="TMF tier-1 conformance (lite)")
    parser.add_argument("--specs", default=".anl4-runtime/tmf-specs")
    parser.add_argument("--url", help="live console, e.g. http://127.0.0.1:8184")
    parser.add_argument("--offline", action="store_true", help="do not download schemas")
    parser.add_argument("--out", default=".anl4-runtime/tmf-conformance.json")
    parser.add_argument("--md", default=".anl4-runtime/tmf-conformance.md")
    args = parser.parse_args(argv)
    specs = ensure_specs(Path(args.specs), fetch=not args.offline)
    if not specs:
        raise SystemExit("No schemas available; run online once or pass --specs")
    from console import app
    samples = fetch_samples(args.url) if args.url else None
    result = run(app.openapi(), specs, samples)
    Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    Path(args.md).write_text(render_markdown(result), encoding="utf-8")
    summary = result["summary"]
    print(f"{summary.get('pass', 0)} pass, {summary.get('gap', 0)} gap, "
          f"{summary.get('fail', 0)} fail -> {args.out}")
    return 0 if summary.get("fail", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())