"""Open per-gNodeB incidents from real managed UE probe failures."""

from datetime import datetime, timezone
from uuid import uuid4


def _now():
    return datetime.now(timezone.utc).isoformat()


class ManagedIncidentTracker:
    def __init__(self, failure_threshold: int = 3):
        self.failure_threshold = failure_threshold
        self.streaks: dict[str, int] = {}
        self.recovery: dict[str, int] = {}
        self.incidents: dict[str, dict] = {}

    def observe(self, sample: dict, ready: bool = True) -> list[dict]:
        if not ready:
            return []
        grouped: dict[str, dict] = {}
        for block in sample.get("ue_blocks", {}).values():
            gnb_id = block.get("gnb_id")
            if not gnb_id:
                continue
            group = grouped.setdefault(gnb_id, {"total": 0, "healthy": 0})
            expected = block.get("expected_ues", 0)
            probes = block.get("probe", {}).get("probes", [])
            group["total"] += expected
            if block.get("status") == "running":
                group["healthy"] += min(expected, sum(p.get("status") == "healthy" for p in probes))
        changed = []
        for gnb_id, impact in grouped.items():
            if not impact["total"]:
                continue
            affected = impact["total"] - impact["healthy"]
            incident = self.incidents.get(gnb_id)
            if affected:
                self.streaks[gnb_id] = self.streaks.get(gnb_id, 0) + 1
                self.recovery[gnb_id] = 0
                if self.streaks[gnb_id] >= self.failure_threshold and (not incident or incident["status"] == "recovered"):
                    gnb = sample.get("gnbs", {}).get(gnb_id, {})
                    cause = ("gNodeB container is not running" if gnb.get("status") != "running"
                             else "Managed UE probes are failing; root cause requires investigation")
                    incident = {"id": uuid4().hex[:12], "gnb_id": gnb_id,
                                "opened_at": _now(), "status": "detected",
                                "impact": {**impact, "affected": affected},
                                "finding": cause, "source": "managed-probe-detector",
                                "timeline": [{"at": _now(), "event": "probe failure threshold reached",
                                              "affected": affected}]}
                    self.incidents[gnb_id] = incident
                    changed.append(incident.copy())
                elif incident and incident["status"] != "recovered":
                    incident["impact"] = {**impact, "affected": affected}
            else:
                self.streaks[gnb_id] = 0
                self.recovery[gnb_id] = self.recovery.get(gnb_id, 0) + 1
                if incident and incident["status"] != "recovered" and self.recovery[gnb_id] >= 2:
                    incident["status"] = "recovered"
                    incident["recovered_at"] = _now()
                    incident["impact"] = {**impact, "affected": 0}
                    incident["timeline"].append({"at": _now(), "event": "two healthy probe rounds"})
                    changed.append(incident.copy())
        return changed

    def list(self):
        return sorted(self.incidents.values(), key=lambda incident: incident["opened_at"], reverse=True)
