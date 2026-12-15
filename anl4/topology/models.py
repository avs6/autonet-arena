"""Topology spec (what the operator writes) and the expanded topology (what runs)."""

from __future__ import annotations

from ipaddress import IPv4Network
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

Kind = Literal["region", "core", "cran", "nf", "upf", "router", "edge", "gnb", "ue_block", "link"]


class CranSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{1,30}$")
    gnbs: int = Field(ge=1, le=6)
    ues_per_gnb: int = Field(ge=1, le=60)


class Addressing(BaseModel):
    model_config = ConfigDict(extra="forbid")
    core: IPv4Network = IPv4Network("10.60.0.0/24")
    ue_pool: IPv4Network = IPv4Network("10.62.0.0/16")
    transport: IPv4Network = IPv4Network("10.61.0.0/16")  # carved into per-C-RAN /24s


class TopologySpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")
    mcc: str = "999"
    mnc: str = "70"
    city: str = "dallas"
    crans: list[CranSpec] = Field(min_length=1)
    addressing: Addressing = Field(default_factory=Addressing)


class Entity(BaseModel):
    """One node of the topology tree. `attrs` holds kind-specific facts (addresses, IMSIs)."""
    id: str
    kind: Kind
    name: str
    parent: str | None = None
    lat: float | None = None
    lon: float | None = None
    attrs: dict = Field(default_factory=dict)


class Topology(BaseModel):
    name: str
    rev: int = 0
    spec: TopologySpec
    entities: list[Entity]
    _by_id: dict = PrivateAttr(default_factory=dict)
    _children: dict = PrivateAttr(default_factory=dict)

    def model_post_init(self, _context) -> None:
        self._by_id = {entity.id: entity for entity in self.entities}
        self._children: dict[str, list[str]] = {}
        for entity in self.entities:
            if entity.parent:
                self._children.setdefault(entity.parent, []).append(entity.id)

    def get(self, entity_id: str) -> Entity:
        return self._by_id[entity_id]

    def has(self, entity_id: str) -> bool:
        return entity_id in self._by_id

    def of_kind(self, *kinds: str) -> list[Entity]:
        return [entity for entity in self.entities if entity.kind in kinds]

    def children(self, entity_id: str, kind: str | None = None) -> list[Entity]:
        items = [self._by_id[child] for child in self._children.get(entity_id, [])]
        return [item for item in items if kind is None or item.kind == kind]

    def ancestors(self, entity_id: str) -> list[str]:
        """Entity first, root last."""
        chain = []
        current: str | None = entity_id
        while current:
            chain.append(current)
            current = self._by_id[current].parent
        return chain

    def subtree(self, entity_id: str) -> list[Entity]:
        result, stack = [], [entity_id]
        while stack:
            current = stack.pop()
            result.append(self._by_id[current])
            stack.extend(self._children.get(current, []))
        return result

    def lca(self, entity_ids) -> str:
        chains = [self.ancestors(entity_id) for entity_id in entity_ids]
        common = set(chains[0]).intersection(*map(set, chains[1:]))
        return next(entity_id for entity_id in chains[0] if entity_id in common)

    def cran_of(self, entity_id: str) -> Entity | None:
        for ancestor in self.ancestors(entity_id):
            if self._by_id[ancestor].kind == "cran":
                return self._by_id[ancestor]
        return None

    def core_nf(self, nf_type: str) -> Entity:
        return next(entity for entity in self.entities
                    if entity.kind == "nf" and entity.attrs.get("nf_type") == nf_type)

    @property
    def region(self) -> Entity:
        return next(entity for entity in self.entities if entity.kind == "region")
