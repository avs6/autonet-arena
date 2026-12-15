"""Revisioned topology storage: one JSON file per revision plus a pointer to the deployed one."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from anl4.config import CONFIG
from anl4.topology.models import Topology


def entity_diff(old: Topology | None, new: Topology | None) -> dict:
    before = {entity.id: entity for entity in (old.entities if old else [])}
    after = {entity.id: entity for entity in (new.entities if new else [])}
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(key for key in set(before) & set(after) if before[key] != after[key]),
    }


class TopologyStore:
    def __init__(self, root: Path | None = None):
        self.root = Path(root or CONFIG.runtime_dir / "topology")
        self.root.mkdir(parents=True, exist_ok=True)
        self._current: Topology | None = None
        self._loaded = False

    def _path(self, rev: int) -> Path:
        return self.root / f"{rev:04d}.json"

    def revisions(self) -> list[dict]:
        rows = []
        for path in sorted(self.root.glob("[0-9]*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append({"rev": data["rev"], "name": data["name"], "saved_at": data.get("saved_at"),
                         "crans": len(data["spec"]["crans"])})
        return rows

    def load(self, rev: int) -> Topology:
        data = json.loads(self._path(rev).read_text(encoding="utf-8"))
        data.pop("saved_at", None)
        return Topology.model_validate(data)

    def save(self, topology: Topology) -> Topology:
        rev = max((row["rev"] for row in self.revisions()), default=0) + 1
        topology = topology.model_copy(update={"rev": rev})
        topology.model_post_init(None)
        payload = topology.model_dump(mode="json")
        payload["saved_at"] = datetime.now(timezone.utc).isoformat()
        self._path(rev).write_text(json.dumps(payload), encoding="utf-8")
        return topology

    def current(self) -> Topology | None:
        if not self._loaded:
            pointer = self.root / "current"
            text = pointer.read_text().strip() if pointer.exists() else ""
            self._current = self.load(int(text)) if text.isdigit() else None
            self._loaded = True
        return self._current

    def set_current(self, topology: Topology | None) -> None:
        (self.root / "current").write_text(str(topology.rev) if topology else "")
        self._current = topology
        self._loaded = True
