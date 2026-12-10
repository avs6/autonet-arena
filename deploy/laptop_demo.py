"""Converge the laptop to 6–10 UEs across one Compose and two managed cells."""

import argparse
import json
import socket

from anl4.domain.models import GNodeB
from anl4.domain.scenario import generate, load_scenario
from anl4.domain.store import InventoryStore
from anl4.network.lab import ROOT
from anl4.orchestrator.expansion import expand, remove_expansion
from anl4.orchestrator.reconcile import managed, reconcile


def plan(store: InventoryStore, total_ues: int = 9):
    if not 6 <= total_ues <= 10:
        raise ValueError("The laptop acceptance profile supports 6–10 total UEs")
    document = store.document()
    if not document.entities:
        document = generate(load_scenario("dev-small"))
    old_gnbs = [entity.id for entity in document.entities if isinstance(entity, GNodeB) and managed(entity)]
    for gnb_id in old_gnbs:
        document = remove_expansion(document, gnb_id)
    managed_ues = total_ues - 3
    counts = (managed_ues // 2 + managed_ues % 2, managed_ues // 2)
    for gnb_id, count in zip(("gnb-laptop-a", "gnb-laptop-b"), counts):
        document = expand(document, gnb_id, count)
    return old_gnbs, document


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write inventory and reconcile Docker")
    parser.add_argument("--ues", type=int, default=9, choices=range(6, 11),
                        metavar="{6..10}", help="Total UEs including the three Compose UEs (default: 9)")
    args = parser.parse_args()
    store = InventoryStore(ROOT / ".inventory.sqlite3")
    try:
        old_gnbs, document = plan(store, args.ues)
        print(json.dumps({"remove": old_gnbs, "add": ["gnb-laptop-a", "gnb-laptop-b"],
                          "expected_total_ues": args.ues, "counts": document.counts()}, indent=2))
        if args.apply:
            try:
                with socket.create_connection(("127.0.0.1", 8184), timeout=0.3):
                    raise SystemExit("Stop the console on port 8184 before applying the laptop profile")
            except OSError:
                pass
            revision = store.replace(document, store.revision())
            result = reconcile(store)
            print(json.dumps({"revision": revision, "deployment": result}, indent=2))
            raise SystemExit(0 if result["status"] == "ready" else 1)
    finally:
        store.close()
