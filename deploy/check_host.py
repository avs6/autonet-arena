"""Read-only checks before using the dedicated VM fronthaul pool."""

import json
import os
import socket
from ipaddress import ip_network

import docker


def check(pool_cidr: str = "172.17.0.0/16", prefix: int = 24,
          expected_crans: int = 100) -> dict:
    pool = ip_network(pool_cidr, strict=True)
    if prefix < pool.prefixlen or prefix > 29:
        raise ValueError("Fronthaul prefix does not fit the pool")
    capacity = 1 << (prefix - pool.prefixlen)
    problems = []
    if capacity < expected_crans:
        problems.append(f"Pool has {capacity} C-RAN subnets, needs {expected_crans}")
    client = docker.from_env(timeout=15)
    try:
        info = client.info()
        if info.get("OSType") != "linux":
            problems.append("Docker must run Linux containers")
        tun_device = os.path.exists("/dev/net/tun")
        if os.name == "posix" and not tun_device:
            problems.append("/dev/net/tun is missing")
        sctp_ready = False
        if os.name == "posix":
            try:
                probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM, getattr(socket, "IPPROTO_SCTP", 132))
                probe.close()
                sctp_ready = True
            except OSError:
                problems.append("Linux SCTP support is unavailable")
        networks = []
        for network in client.networks.list():
            for setting in network.attrs.get("IPAM", {}).get("Config", []) or []:
                cidr = setting.get("Subnet")
                if not cidr:
                    continue
                subnet = ip_network(cidr, strict=False)
                if subnet.version == pool.version and subnet.overlaps(pool):
                    managed = network.attrs.get("Labels", {}).get("anl4.managed") == "true"
                    networks.append({"name": network.name, "subnet": str(subnet), "managed": managed})
                    if not managed:
                        problems.append(f"{network.name} already uses {subnet} from the reserved pool")
        return {"status": "ready" if not problems else "blocked", "pool": str(pool),
                "prefix": prefix, "cran_capacity": capacity,
                "docker_os": info.get("OSType"), "overlapping_networks": networks,
                "tun_device": tun_device, "sctp_ready": sctp_ready, "problems": problems}
    finally:
        client.close()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", default=os.environ.get("ANL4_FRONTHAUL_POOL", "172.17.0.0/16"))
    parser.add_argument("--prefix", type=int, default=int(os.environ.get("ANL4_FRONTHAUL_PREFIX", "24")))
    parser.add_argument("--crans", type=int, default=100)
    args = parser.parse_args()
    result = check(args.pool, args.prefix, args.crans)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "ready" else 1)
