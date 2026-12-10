"""Use the same lab profile bundle and preview as the operator console."""

import argparse
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from anl4.domain.lab_profiles import LabProfile, load_profile


def request(base, path, method="GET", body=None, revision=None):
    headers = {"X-ANL4-Console": "1", "Content-Type": "application/json"}
    if revision is not None:
        headers["If-Match"] = f'"{revision}"'
    data = None if body is None else json.dumps(body).encode()
    with urlopen(Request(f"{base}{path}", data=data, method=method, headers=headers), timeout=30) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(prog="anl4")
    commands = parser.add_subparsers(dest="command", required=True)
    up = commands.add_parser("up", help="Preview and apply a lab profile through a running console")
    up.add_argument("--lab-profile", required=True, type=Path)
    up.add_argument("--url", default="http://127.0.0.1:8184")
    up.add_argument("--yes", action="store_true", help="Apply after printing the preview")
    up.add_argument("--plan-only", action="store_true")
    args = parser.parse_args()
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
