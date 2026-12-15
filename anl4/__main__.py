"""Command line: python -m anl4 <command>.

    serve [--port 8184] [--host 0.0.0.0]   run the console (API, live socket, UI)
    up <spec>                                deploy or reconcile a topology (e.g. laptop-3cran)
    plan <spec>                              show what `up` would change
    down                                     remove every lab container and network
    status                                   per-entity status from one telemetry sample
    topology <spec>                          print the expanded topology tree
    acceptance [--quick] [--harness rules]   inject every fault, score, write reports/
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

from anl4.config import CONFIG, ROOT


def _event(message: str, started=[time.monotonic()]):
    print(f"{time.monotonic() - started[0]:6.1f}  {message}", flush=True)


def cmd_up(args):
    from anl4.lab.deployer import Lab
    from anl4.topology.generator import expand, load_spec
    from anl4.topology.store import TopologyStore
    store = TopologyStore()
    topology = store.save(expand(load_spec(args.spec)))
    with Lab() as lab:
        lab.apply(topology, on_event=_event)
    store.set_current(topology)
    print(f"Topology revision {topology.rev} is live.")


def cmd_plan(args):
    from anl4.lab.deployer import Lab
    from anl4.topology.generator import expand, load_spec
    with Lab() as lab:
        print(json.dumps(lab.plan(expand(load_spec(args.spec))), indent=1))


def cmd_down(args):
    from anl4.lab.deployer import Lab
    from anl4.topology.store import TopologyStore
    with Lab() as lab:
        lab.down(_event)
    TopologyStore().set_current(None)


def cmd_status(args):
    from anl4.lab.deployer import Lab
    from anl4.telemetry.collector import Collector
    from anl4.topology.store import TopologyStore
    topology = TopologyStore().current()
    if topology is None:
        sys.exit("No topology is deployed. Run: python -m anl4 up laptop-3cran")
    with Lab() as lab:
        sample = Collector().collect(lab, topology)
    for entity in topology.entities:
        signal = sample.get(entity.id)
        if signal is None:
            continue
        extra = (f"  {signal.get('healthy')}/{signal.get('expected')} healthy, {signal.get('latency_ms')} ms"
                 if entity.kind == "ue_block" else "")
        print(f"{'  ' * len(topology.ancestors(entity.id))}{entity.name:<34} {signal.get('status', '?'):<9}{extra}")


def cmd_topology(args):
    from anl4.topology.generator import expand, load_spec
    topology = expand(load_spec(args.spec))

    def walk(entity_id, depth):
        entity = topology.get(entity_id)
        print(f"{'  ' * depth}{entity.id:<26} {entity.kind:<9} {entity.name}")
        for child in topology.children(entity_id):
            if child.kind != "link":
                walk(child.id, depth + 1)
    walk("region", 0)
    print(f"\n{len(topology.of_kind('gnb'))} gNodeBs, "
          f"{sum(b.attrs['count'] for b in topology.of_kind('ue_block'))} UEs, {len(topology.of_kind('link'))} links")


QUICK = ("gnb-down", "n6-route-lost", "subscriber-deprovisioned")


def cmd_acceptance(args):
    """Each fault in turn on the live lab: telemetry must open an incident, the harness must
    diagnose it, the proposed action (approved here) must verify. Then score and report."""
    import httpx
    from anl4.config import AlertSettings
    from anl4.faults.catalog import CATALOG
    from anl4.faults.mechanisms import valid_targets
    from anl4.runtime import Runtime
    from anl4.scoring.score import markdown

    try:
        httpx.get("http://127.0.0.1:8184/api/health", timeout=1)
        sys.exit("Stop the console first: acceptance runs its own runtime on the same lab.")
    except httpx.HTTPError:
        pass
    runtime = Runtime()
    topology = runtime.topology()
    if topology is None:
        sys.exit("No topology is deployed. Run: python -m anl4 up laptop-3cran")
    runtime.policy.level = 3  # in this process only: the operator's saved settings stay as they are
    runtime.settings = runtime.settings.model_copy(update={"alerts": AlertSettings()})  # it approves its own fixes
    faults = QUICK if args.quick else tuple(CATALOG)
    _event("waiting for a quiet baseline")
    time.sleep(3 * CONFIG.telemetry_interval_s + 2)
    if runtime.incidents.open():
        _event(f"warning: {len(runtime.incidents.open())} incidents already open")
    run = runtime.faults.start_run("scenario", {"acceptance": list(faults), "harness": args.harness})
    for index, fault in enumerate(faults):
        targets = valid_targets(topology, fault)
        target = targets[index % len(targets)]
        _event(f"inject {fault} on {target}")
        try:
            injection = runtime.faults.inject(fault, target, ttl_s=420, run=run)
        except Exception as error:  # noqa: BLE001
            _event(f"  inject failed: {error}")
            continue
        deadline = time.time() + 360
        while time.time() < deadline:
            mine = [i for i in runtime.incidents.list() if i.opened_at >= injection.injected_at]
            for proposal in list(runtime.executor.proposals.values()):
                if proposal.state == "awaiting_approval" and proposal.created_at >= injection.injected_at:
                    _event(f"  approve {proposal.action}({proposal.target})")
                    runtime.executor.approve(proposal.id, "acceptance")
            finished = [p for p in runtime.executor.proposals.values() if p.created_at >= injection.injected_at
                        and p.state in {"verified", "unverified", "failed", "rejected", "declined"}]
            if mine and all(i.status != "open" for i in mine) and (finished or not any(i.proposals for i in mine)):
                break
            if mine and finished and time.time() > deadline - 300:
                break
            time.sleep(2)
        runtime.faults.clear(injection.id, by="acceptance")
        for incident in runtime.incidents.open():
            if incident.opened_at >= injection.injected_at:
                runtime.incidents.close(incident.id, "acceptance step ended")
        _event("  settle")
        time.sleep(20)
    runtime.faults.end_run(run.id)
    report = runtime.report(run.id)
    out = ROOT / "reports"
    out.mkdir(exist_ok=True)
    stem = out / f"acceptance-{datetime.now():%Y%m%d-%H%M%S}"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    stem.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    print(f"Wrote {stem}.md")
    summary = report["summary"]
    sys.exit(0 if summary["missed"] == 0 and summary["false_positives"] == 0 else 1)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="anl4")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8184)
    for name in ("up", "plan", "topology"):
        sub.add_parser(name).add_argument("spec")
    sub.add_parser("down")
    sub.add_parser("status")
    acceptance = sub.add_parser("acceptance")
    acceptance.add_argument("--quick", action="store_true")
    acceptance.add_argument("--harness", default="rules")
    args = parser.parse_args(argv)
    if args.command == "serve":
        from anl4.app import serve as run
        run(args.host, args.port)
    else:
        globals()[f"cmd_{args.command}"](args)


if __name__ == "__main__":
    main()
