"""One process samples every UE tunnel in a shared UERANSIM network namespace."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from probe import probe


def sample() -> dict:
    interfaces = sorted((p.name for p in Path("/sys/class/net").glob("uesimtun*")),
                        key=lambda name: int(name.removeprefix("uesimtun")))
    with ThreadPoolExecutor(max_workers=min(16, max(1, len(interfaces)))) as pool:
        observations = list(pool.map(probe, interfaces))
    return {"at": datetime.now(timezone.utc).isoformat(),
            "probes": observations}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    while True:
        print(json.dumps(sample()), flush=True)
        if args.once:
            break
        time.sleep(args.interval)
