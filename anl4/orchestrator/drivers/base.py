"""Pure driver contracts and network-driver selection.

No Docker import belongs here: the orchestrator can plan and unit-test against
these types, and only the concrete host driver talks to an engine.
"""

from dataclasses import dataclass, field
from typing import Protocol

from anl4.domain.profile import DeploymentProfile, HostSpec


@dataclass(frozen=True)
class NetworkSpec:
    name: str
    subnet: str
    driver: str = "bridge"
    internal: bool = True
    mtu: int | None = None
    parent: str | None = None
    vlan: int | None = None
    ip_range: str | None = None
    attachable: bool = False
    options: dict[str, str] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class ContainerSpec:
    name: str
    image: str
    command: list[str]
    attachments: list[tuple[str, str, str]] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    options: dict = field(default_factory=dict)


class HostDriver(Protocol):
    name: str

    def list_managed(self, stack: str) -> list[dict]: ...
    def ensure_network(self, spec: NetworkSpec) -> None: ...
    def remove_network(self, name: str) -> None: ...
    def create_container(self, spec: ContainerSpec) -> str: ...
    def copy_files(self, container_id: str, files: dict[str, bytes]) -> None: ...
    def start(self, container_id: str) -> None: ...
    def remove(self, container_id: str) -> None: ...
    def exec(self, container_id: str, argv: list[str], timeout: float = 30) -> tuple[int, str]: ...
    def ensure_image(self, ref: str) -> None: ...


class NetworkDriver(Protocol):
    def spec_for(self, name: str, subnet: str, host: HostSpec, *, internal: bool = True,
                 ip_range: str | None = None) -> NetworkSpec: ...


class BridgeNetwork:
    """Every member is on one host: a local, internal bridge."""

    def __init__(self, mtu: int = 1500):
        self.mtu = mtu

    def spec_for(self, name, subnet, host, *, internal=True, ip_range=None):
        return NetworkSpec(name=name, subnet=subnet, driver="bridge", internal=internal,
                           mtu=self.mtu, ip_range=ip_range)


class MultiHostNetwork:
    """A network spanning hosts, built with the profile's multi-host driver."""

    def __init__(self, driver: str, lab_nic: str | None, mtu: int = 1500, vlan: int | None = None):
        if driver not in {"overlay", "ipvlan-l2", "macvlan"}:
            raise ValueError(f"Unsupported multi-host driver: {driver}")
        self.driver = driver
        self.lab_nic = lab_nic
        self.mtu = mtu
        self.vlan = vlan

    def spec_for(self, name, subnet, host, *, internal=True, ip_range=None):
        nic = host.lab_nic or self.lab_nic
        if self.driver == "overlay":
            return NetworkSpec(name=name, subnet=subnet, driver="overlay", internal=False,
                               mtu=self.mtu, ip_range=ip_range, attachable=True)
        if not nic:
            raise ValueError(f"{self.driver} network {name} needs lab_nic on {host.name}")
        parent = f"{nic}.{self.vlan}" if self.vlan is not None else nic
        docker_driver = "ipvlan" if self.driver == "ipvlan-l2" else "macvlan"
        options = {"parent": parent}
        if docker_driver == "ipvlan":
            options["ipvlan_mode"] = "l2"
        return NetworkSpec(name=name, subnet=subnet, driver=docker_driver, internal=False,
                           mtu=self.mtu, parent=parent, vlan=self.vlan, ip_range=ip_range,
                           options=options)


def network_driver(profile: DeploymentProfile, multi_host: bool = False) -> NetworkDriver:
    """Pick bridge for a single-host pod set, the profile driver when spanning."""
    settings = profile.network
    if multi_host or settings.force_multi_host_networks:
        if settings.multi_host_driver == "none":
            raise ValueError("A spanning network needs a multi_host_driver in the profile")
        return MultiHostNetwork(settings.multi_host_driver, settings.lab_nic, settings.mtu)
    return BridgeNetwork(settings.mtu)