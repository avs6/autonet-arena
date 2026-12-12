"""Use the same lab profile bundle and preview as the operator console."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import yaml

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.lab_profiles import LabProfile, load_profile
from anl4.domain.models import InventoryDocument, Subscriber
from anl4.domain.profile import load_profile as load_deployment_profile
from anl4.domain.scenario import dump_inventory, generate, load_scenario
from anl4.network.changes import add_gnb, append_ues, remove_gnb
from anl4.orchestrator.design import design_from_inventory
from anl4.orchestrator.managed_core import ManagedCore
from anl4.orchestrator.placement import place
from anl4.orchestrator.render import remove_js


ROOT = Path(__file__).resolve().parents[1]
DESIGNS = ROOT / ".anl4-runtime" / "deployments"


def _save_deployment(stack, document, design):
    DESIGNS.mkdir(parents=True, exist_ok=True)
    (DESIGNS / f"{stack}.json").write_text(
        json.dumps(design.model_dump(mode="json"), indent=2), encoding="utf-8")
    (DESIGNS / f"{stack}.inventory.yaml").write_text(dump_inventory(document), encoding="utf-8")


def _load_deployment(stack, deployment):
    path = DESIGNS / f"{stack}.inventory.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No saved inventory for {stack}; run `anl4 up` first")
    document = InventoryDocument.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    document.address_plan = allocate(document, document.address_plan,
                                     pools=deployment.pools.pool_map())
    validate_plan(document.address_plan)
    return document


def _remove_containers(core, keys):
    for container in core.client.containers.list(
            all=True, filters={"label": f"anl4.stack={core.stack}"}):
        if container.labels.get("anl4.entity") in keys:
            container.remove(force=True)


def request(base, path, method="GET", body=None, revision=None):
    headers = {"X-ANL4-Console": "1", "Content-Type": "application/json"}
    if revision is not None:
        headers["If-Match"] = f'"{revision}"'
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(f"{base}{path}", data=data, method=method, headers=headers), timeout=30) as response:
        return json.load(response)


def _scenario(name, ues):
    scenario = load_scenario(name)
    if ues is not None:
        if not 6 <= ues <= 10:
            raise ValueError("--ues must be between 6 and 10 for dev-managed")
        scenario = scenario.model_copy(
            update={"ues": scenario.ues.model_copy(update={"count": ues})})
    return scenario


def plan_command(args):
    """Generate an inventory, place it on a deployment profile, print the plan."""
    try:
        document = generate(_scenario(args.scenario, getattr(args, "ues", None)))
        placed, report = place(document, load_deployment_profile(args.profile))
    except (ValueError, FileNotFoundError) as error:
        print(f"Plan failed: {error}")
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print(f"Scenario {args.scenario} on profile {report['profile']}: "
          f"{len(placed.entities)} entities, {len(report['placements'])} placed")
    print("Pods:")
    for pod, host in report["pods"].items():
        print(f"  {pod:24} -> {host}")
    print("Hosts:")
    for host, use in report["hosts"].items():
        print(f"  {host:12} {use['cpu']:6.1f}/{use['cpu_budget']} CPU   "
              f"{use['memory_mb']:6}/{use['memory_budget_mb']} MB")
    return 0


def inventory_up(args):
    """Generate, place, derive the managed design and deploy it."""
    try:
        deployment = load_deployment_profile(args.profile or "laptop")
        if len(deployment.hosts) > 1 or deployment.network.multi_host_driver != "none":
            print("This build deploys one Docker Engine. Multi-host profiles need the "
                  "driver-based reconciler; use the laptop profile for now.")
            return 2
        document = generate(_scenario(args.scenario, args.ues), pools=deployment.pools.pool_map())
        placed, report = place(document, deployment)
        design = design_from_inventory(placed)
    except (ValueError, FileNotFoundError) as error:
        print(f"Deployment plan failed: {error}")
        return 1
    print(f"Scenario {args.scenario} on profile {deployment.name}: "
          f"{len(placed.entities)} entities, {len(report['placements'])} placed")
    for site in design.sites:
        print(f"  {site.id:16} {site.fronthaul}  {site.n3}  {site.n6}  {site.edge}  "
              f"cells={len(site.cells)} ues={sum(cell.ues for cell in site.cells)}")
    for host, use in report["hosts"].items():
        print(f"  host {host:12} {use['cpu']:6.1f}/{use['cpu_budget']} CPU   "
              f"{use['memory_mb']:6}/{use['memory_budget_mb']} MB")
    if args.plan_only:
        return 0
    if not args.yes and input("Deploy this design? [y/N] ").strip().lower() != "y":
        return 0
    core = ManagedCore(design, stack=args.stack)
    try:
        baseline = core.deploy()
    except Exception as error:
        print(f"Deployment failed: {type(error).__name__}: {error}")
        return 1
    finally:
        core.close()
    _save_deployment(args.stack, placed, design)
    print(json.dumps(baseline, indent=2))
    return 0 if baseline["healthy"] == baseline["total"] else 1


def change_command(args, edit, remove_keys=()):
    """Apply a pure inventory edit, then reconcile the managed stack."""
    try:
        deployment = load_deployment_profile(args.profile)
        document = _load_deployment(args.stack, deployment)
        before = {entity.imsi for entity in document.entities if isinstance(entity, Subscriber)}
        updated = edit(document, deployment.pools.pool_map())
        after = {entity.imsi for entity in updated.entities if isinstance(entity, Subscriber)}
        removed_imsis = sorted(before - after)
        placed, _ = place(updated, deployment)
        design = design_from_inventory(placed)
    except (ValueError, FileNotFoundError) as error:
        print(f"Change failed: {error}")
        return 1
    core = ManagedCore(design, stack=args.stack)
    try:
        if remove_keys:
            _remove_containers(core, set(remove_keys))
        if removed_imsis:
            core.mongosh(remove_js(removed_imsis))
        baseline = core.deploy()
    except Exception as error:
        print(f"Change failed while reconciling: {type(error).__name__}: {error}")
        return 1
    finally:
        core.close()
    _save_deployment(args.stack, placed, design)
    print(json.dumps(baseline, indent=2))
    return 0 if baseline["healthy"] == baseline["total"] else 1


def check_command(args):
    """Check each profile host's Docker endpoint and budget."""
    from anl4.orchestrator.drivers import DockerHostDriver

    deployment = load_deployment_profile(args.profile)
    failures = 0
    for host in deployment.hosts:
        try:
            driver = DockerHostDriver(host.name, host.docker)
            info = driver.client.info()
            driver.close()
        except Exception as error:
            print(f"{host.name:12} FAIL  docker endpoint: {type(error).__name__}: {error}")
            failures += 1
            continue
        cpus = info.get("NCPU", 0)
        memory = info.get("MemTotal", 0) / (1024 ** 3)
        ok = cpus >= host.cpu and memory >= host.memory_gb
        print(f"{host.name:12} {'OK' if ok else 'FAIL'}  Docker {info.get('ServerVersion')}  "
              f"{cpus} CPU / {memory:.1f} GB  (budget {host.cpu} CPU / {host.memory_gb} GB)")
        failures += 0 if ok else 1
    return 0 if failures == 0 else 1


def down_command(args):
    import docker

    client = docker.from_env(timeout=30)
    try:
        containers = client.containers.list(all=True, filters={"label": f"anl4.stack={args.stack}"})
        for container in containers:
            container.remove(force=True)
        networks = client.networks.list(filters={"label": f"anl4.stack={args.stack}"})
        for network in networks:
            network.remove()
    finally:
        client.close()
    (DESIGNS / f"{args.stack}.json").unlink(missing_ok=True)
    (DESIGNS / f"{args.stack}.inventory.yaml").unlink(missing_ok=True)
    print(f"Removed {len(containers)} containers and {len(networks)} networks from {args.stack}")
    return 0


def status_command(args):
    path = DESIGNS / f"{args.stack}.json"
    if not path.exists():
        print(f"No saved design for {args.stack}; run `anl4 up --scenario ... --profile ...` first")
        return 1
    core = ManagedCore(json.loads(path.read_text(encoding="utf-8")), stack=args.stack)
    try:
        sample = core.sample()
    finally:
        core.close()
    print(json.dumps(sample, indent=2))
    return 0 if sample["healthy"] == sample["total"] else 1


def main():
    parser = argparse.ArgumentParser(prog="anl4")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Generate, place and print a deployment plan")
    plan.add_argument("--scenario", default="dev-managed")
    plan.add_argument("--profile", default="laptop")
    plan.add_argument("--ues", type=int, help="Override the managed scenario UE count (6-10)")
    plan.add_argument("--json", action="store_true", help="Print the placement report as JSON")
    up = commands.add_parser("up", help="Deploy a scenario on a deployment profile, or preview a console lab profile")
    up.add_argument("--lab-profile", type=Path)
    up.add_argument("--scenario")
    up.add_argument("--profile", default="laptop")
    up.add_argument("--stack", default="anl4-inventory")
    up.add_argument("--ues", type=int, help="Override the managed scenario UE count (6-10)")
    up.add_argument("--url", default="http://127.0.0.1:8184")
    up.add_argument("--yes", action="store_true", help="Apply after printing the preview")
    up.add_argument("--plan-only", action="store_true")
    check = commands.add_parser("check", help="Check profile hosts' Docker endpoints and budgets")
    check.add_argument("--profile", default="laptop")
    down = commands.add_parser("down", help="Remove a managed inventory deployment")
    down.add_argument("--stack", default="anl4-inventory")
    status = commands.add_parser("status", help="Show a managed inventory deployment")
    status.add_argument("--stack", default="anl4-inventory")
    add_gnb_parser = commands.add_parser("add-gnb", help="Add a gNodeB and UE block, then reconcile")
    add_gnb_parser.add_argument("--stack", default="anl4-inventory")
    add_gnb_parser.add_argument("--profile", default="laptop")
    add_gnb_parser.add_argument("--name", required=True, help="Short name, e.g. demo-1")
    add_gnb_parser.add_argument("--cran", default="cran-west")
    add_gnb_parser.add_argument("--ues", type=int, default=2)
    add_ues_parser = commands.add_parser("add-ues", help="Append UEs to a gNodeB block, then reconcile")
    add_ues_parser.add_argument("--stack", default="anl4-inventory")
    add_ues_parser.add_argument("--profile", default="laptop")
    add_ues_parser.add_argument("--gnb", required=True)
    add_ues_parser.add_argument("--count", type=int, default=1)
    remove_gnb_parser = commands.add_parser("remove-gnb", help="Remove a gNodeB and its UEs, then reconcile")
    remove_gnb_parser.add_argument("--stack", default="anl4-inventory")
    remove_gnb_parser.add_argument("--profile", default="laptop")
    remove_gnb_parser.add_argument("--gnb", required=True)
    args = parser.parse_args()
    if args.command == "plan":
        return plan_command(args)
    if args.command == "check":
        return check_command(args)
    if args.command == "down":
        return down_command(args)
    if args.command == "status":
        return status_command(args)
    if args.command == "add-gnb":
        return change_command(args, lambda document, pools: add_gnb(
            document, args.name, args.cran, args.ues, pools=pools))
    if args.command == "add-ues":
        return change_command(args, lambda document, pools: append_ues(
            document, args.gnb, args.count, pools=pools))
    if args.command == "remove-gnb":
        keys = {f"{args.gnb}-gnb", f"{args.gnb}-ue", f"{args.gnb}-probe"}
        return change_command(args, lambda document, pools: remove_gnb(
            document, args.gnb, pools=pools), remove_keys=keys)
    if args.scenario:
        return inventory_up(args)
    if not args.lab_profile:
        parser.error("up needs --scenario/--profile or --lab-profile")
    base = args.url.rstrip("/")
    try:
        profile = load_profile(args.lab_profile.read_bytes())
        prefix = "/api/lab-profiles"
        path = f"{prefix}/{quote(profile.name)}"
        try:
            current = request(base, path)
        except HTTPError as error:
            if error.code != 404:
                raise
            current = None
        if args.plan_only:
            preview = request(base, f"{prefix}/preview", "POST", {"profile": profile.model_dump(mode="json")})
        else:
            if current is None:
                request(base, prefix, "POST", {"profile": profile.model_dump(mode="json"),
                                                "comment": "Imported by CLI"})
            elif LabProfile.model_validate(current["profile"]) != profile:
                raise ValueError("A different profile already uses this name. Rename the YAML bundle or save it in the console.")
            preview = request(base, f"{path}/plan", "POST")
        print(json.dumps(preview, indent=2), flush=True)
        if preview["blockers"]:
            return 1
        if args.plan_only or not args.yes and input("Apply this profile? [y/N] ").strip().lower() != "y":
            return 0
        result = request(base, f"{path}/apply", "POST", {"token": preview["token"]}, preview["inventory_revision"])
        print(json.dumps(result, indent=2))
        return 0
    except HTTPError as error:
        print(f"Profile request failed ({error.code}): {error.read().decode(errors='replace')}")
    except (ValueError, URLError, OSError, EOFError) as error:
        print(f"Profile command failed: {error}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
