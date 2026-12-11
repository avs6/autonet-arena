"""Deployment profiles: which hosts, network driver, pools and rollout knobs.

A scenario says *what* network to build. A profile says *where* and *how* to
build it. The laptop is simply a one-host profile; the on-prem file lists the
same fields for 1..N hosts.
"""

from ipaddress import IPv4Network
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from anl4.domain.models import Host, Slug


ROOT = Path(__file__).resolve().parents[2]
PROFILE_DIR = ROOT / "profiles"
Role = Literal["control", "core", "ran"]


class HostSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Slug
    docker: str = "default"
    lab_nic: str | None = None
    cpu: int = Field(ge=1)
    memory_gb: int = Field(ge=1)
    roles: list[Role] = Field(min_length=1)
    labels: dict[str, str] = Field(default_factory=dict)


class NetworkSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    multi_host_driver: Literal["none", "overlay", "ipvlan-l2", "macvlan"] = "none"
    force_multi_host_networks: bool = False
    mtu: int = Field(default=1500, ge=1280, le=9000)
    lab_nic: str | None = None


class PoolSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    core: IPv4Network
    n3: IPv4Network
    n6: IPv4Network
    fronthaul: IPv4Network
    ue: IPv4Network

    @model_validator(mode="after")
    def no_overlap(self):
        pools = {"core": self.core, "n3": self.n3, "n6": self.n6,
                 "fronthaul": self.fronthaul, "ue": self.ue}
        items = list(pools.items())
        for index, (left_name, left) in enumerate(items):
            for right_name, right in items[index + 1:]:
                if left.overlaps(right):
                    raise ValueError(f"Profile pools overlap: {left_name} and {right_name}")
        return self

    def pool_map(self) -> dict[str, IPv4Network]:
        """Map profile pools to the address-plan keys used by domain.addressing."""
        return {"core": self.core, "n3": self.n3, "n6": self.n6,
                "fh": self.fronthaul, "ue": self.ue}


class RolloutSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_size: int = Field(default=10, ge=1)
    ue_attach_per_second: int = Field(default=5, ge=1)


class DeploymentProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Slug
    format_version: Literal["1"] = "1"
    hosts: list[HostSpec] = Field(min_length=1, max_length=32)
    network: NetworkSettings = Field(default_factory=NetworkSettings)
    pools: PoolSettings
    placement: Literal["pack", "spread-cran-pods", "pinned"] = "pack"
    pinned: dict[str, str] = Field(default_factory=dict)
    rollout: RolloutSettings = Field(default_factory=RolloutSettings)
    registry: str | None = None

    @model_validator(mode="after")
    def valid_layout(self):
        names = [host.name for host in self.hosts]
        if len(names) != len(set(names)):
            raise ValueError("Profile host names must be unique")
        roles = {role for host in self.hosts for role in host.roles}
        missing = {"control", "core", "ran"} - roles
        if missing:
            raise ValueError(f"Profile needs host roles: {', '.join(sorted(missing))}")
        if self.network.multi_host_driver in {"ipvlan-l2", "macvlan"}:
            if not self.network.lab_nic and any(not host.lab_nic for host in self.hosts):
                raise ValueError("ipvlan/macvlan requires lab_nic on the profile or every host")
        if self.placement == "pinned" and not self.pinned:
            raise ValueError("pinned placement needs a pod-to-host map")
        unknown = sorted(set(self.pinned.values()) - set(names))
        if unknown:
            raise ValueError(f"pinned placement names unknown hosts: {', '.join(unknown)}")
        for pod, host in self.pinned.items():
            if not pod or not host:
                raise ValueError("pinned placement entries need a pod and a host")
        return self


def profile_path(name: str) -> Path:
    path = Path(name)
    if path.is_file():
        return path
    if path.suffix in {".yaml", ".yml", ".example"}:
        candidate = PROFILE_DIR / path.name
        return candidate if candidate.is_file() else path
    return PROFILE_DIR / f"{name}.yaml"


def load_profile(name: str) -> DeploymentProfile:
    return DeploymentProfile.model_validate(
        yaml.safe_load(profile_path(name).read_text(encoding="utf-8")))


def profile_names() -> list[str]:
    if not PROFILE_DIR.exists():
        return []
    return sorted(path.stem for path in PROFILE_DIR.glob("*.yaml"))


def host_entities(profile: DeploymentProfile) -> list[Host]:
    """Turn the profile's hosts into inventory entities, in profile order."""
    return [
        Host(id=host.name, name=host.name, docker_endpoint=host.docker, lab_nic=host.lab_nic,
             cpu=host.cpu, memory_gb=host.memory_gb, roles=host.roles, labels=host.labels)
        for host in profile.hosts
    ]