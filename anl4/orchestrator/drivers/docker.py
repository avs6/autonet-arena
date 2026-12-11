"""Docker Engine implementation of the host driver."""

from io import BytesIO
import tarfile

import docker
from docker.errors import NotFound
from docker.types import IPAMConfig, IPAMPool

from anl4.orchestrator.drivers.base import ContainerSpec, NetworkSpec


def archive(files: dict[str, bytes]) -> bytes:
    """Build a tar archive that put_archive can extract at the container root."""
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(name.lstrip("/"))
            info.size = len(content)
            info.mode = 0o644
            tar.addfile(info, BytesIO(content))
    return buffer.getvalue()


class DockerHostDriver:
    """One Docker endpoint. `default` uses the environment's endpoint."""

    def __init__(self, name: str, endpoint: str = "default"):
        self.name = name
        if endpoint in {"", "default"}:
            self.client = docker.from_env(timeout=30)
        else:
            self.client = docker.DockerClient(base_url=endpoint, timeout=30)

    def close(self):
        self.client.close()

    def list_managed(self, stack: str) -> list[dict]:
        containers = self.client.containers.list(
            all=True, filters={"label": [f"anl4.stack={stack}"]})
        return [{"id": container.id, "name": container.name,
                 "labels": container.labels, "status": container.status}
                for container in containers]

    def ensure_network(self, spec: NetworkSpec) -> None:
        try:
            network = self.client.networks.get(spec.name)
        except NotFound:
            network = None
        if network is not None:
            actual = network.attrs["IPAM"]["Config"][0]["Subnet"]
            if actual != spec.subnet:
                raise RuntimeError(f"Network {spec.name} subnet changed: {actual} != {spec.subnet}")
            return
        options = dict(spec.options)
        if spec.mtu:
            options.setdefault("com.docker.network.driver.mtu", str(spec.mtu))
        self.client.networks.create(
            spec.name,
            driver=spec.driver,
            internal=spec.internal,
            attachable=spec.attachable,
            options=options or None,
            ipam=IPAMConfig(pool_configs=[IPAMPool(subnet=spec.subnet, iprange=spec.ip_range)]),
            labels={**spec.labels, "anl4.managed": "true"},
        )

    def remove_network(self, name: str) -> None:
        try:
            self.client.networks.get(name).remove()
        except NotFound:
            pass

    def create_container(self, spec: ContainerSpec) -> str:
        create_options = dict(spec.options)
        if spec.attachments:
            create_options["network"] = spec.attachments[0][0]
        container = self.client.containers.create(
            spec.image, spec.command, name=spec.name, detach=True,
            labels=spec.labels, **create_options)
        try:
            if spec.attachments:
                # The high-level create assigns a DHCP address even with an
                # endpoint config; reconnect before start to reserve each IP.
                self.client.networks.get(spec.attachments[0][0]).disconnect(container)
                for network, ip, alias in spec.attachments:
                    self.client.networks.get(network).connect(
                        container, ipv4_address=ip, aliases=[alias])
            if spec.files:
                container.put_archive("/", archive(spec.files))
        except Exception:
            container.remove(force=True)
            raise
        return container.id

    def copy_files(self, container_id: str, files: dict[str, bytes]) -> None:
        self.client.containers.get(container_id).put_archive("/", archive(files))

    def start(self, container_id: str) -> None:
        self.client.containers.get(container_id).start()

    def remove(self, container_id: str) -> None:
        container = self.client.containers.get(container_id)
        if container.status == "running":
            container.stop(timeout=5)
        container.remove(force=True)

    def exec(self, container_id: str, argv: list[str], timeout: float = 30) -> tuple[int, str]:
        result = self.client.containers.get(container_id).exec_run(argv)
        return result.exit_code, result.output.decode(errors="replace")

    def ensure_image(self, ref: str) -> None:
        try:
            self.client.images.get(ref)
        except NotFound:
            self.client.images.pull(ref)