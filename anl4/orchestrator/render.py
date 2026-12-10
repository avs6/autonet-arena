"""Render pinned lab configurations for dynamically managed RAN elements."""

import hashlib
import json
from pathlib import Path

import yaml

from anl4.domain.models import GNodeB, Subscriber
from anl4.network.lab import ROOT


TEMPLATES = ROOT / "lab" / "templates"
RUNTIME = ROOT / ".anl4-runtime"


def _write(name: str, data: dict) -> tuple[Path, str]:
    RUNTIME.mkdir(parents=True, exist_ok=True)
    content = yaml.safe_dump(data, sort_keys=False)
    path = RUNTIME / name
    path.write_text(content, encoding="utf-8")
    return path, hashlib.sha256(content.encode()).hexdigest()


def gnb_config(gnb: GNodeB, core_ip: str, fronthaul_ip: str) -> tuple[Path, str]:
    template = yaml.safe_load((TEMPLATES / "gnb.yaml").read_text(encoding="utf-8"))
    template.update(
        mcc=gnb.plmn[:3], mnc=gnb.plmn[3:],
        nci=f"0x{gnb.gnb_id << (36 - gnb.id_length):09x}", idLength=gnb.id_length,
        tac=gnb.tac, linkIp=fronthaul_ip, ngapIp=core_ip, gtpIp=core_ip,
    )
    return _write(f"{gnb.id}.yaml", template)


def ue_config(block_id: str, first: Subscriber, fronthaul_ip: str) -> tuple[Path, str]:
    template = yaml.safe_load((TEMPLATES / "ue.yaml").read_text(encoding="utf-8"))
    template["supi"] = f"imsi-{first.imsi}"
    template["gnbSearchList"] = [fronthaul_ip]
    template["sessions"][0]["apn"] = "internet"
    return _write(f"{block_id}.yaml", template)


def provision_js(imsis: list[str]) -> str:
    if not imsis or any(len(imsi) != 15 or not imsi.isdigit() for imsi in imsis):
        raise ValueError("Subscriber IMSIs must be 15 digits")
    template = (ROOT / "lab" / "subscriber.js").read_text(encoding="utf-8")
    return f"globalThis.ANL4_IMSIS = {json.dumps(imsis)};\n" + template


def remove_js(imsis: list[str]) -> str:
    return "const result=db.getSiblingDB('open5gs').subscribers.deleteMany({imsi:{$in:IMSIS}}); print(JSON.stringify({deleted: result.deletedCount}));".replace(
        "IMSIS", json.dumps(imsis),
    )
