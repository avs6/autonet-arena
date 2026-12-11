"""In-memory host driver for reconcile and placement tests."""

from anl4.orchestrator.drivers.base import ContainerSpec, NetworkSpec


class FakeHostDriver:
    def __init__(self, name: str = "fake"):
        self.name = name
        self.networks: dict[str, NetworkSpec] = {}
        self.containers: dict[str, dict] = {}
        self.started: list[str] = []
        self.removed: list[str] = []
        self.images: set[str] = set()

    def list_managed(self, stack: str) -> list[dict]:
        return [{"id": container_id, **container} for container_id, container in self.containers.items()
                if container["labels"].get("anl4.stack") == stack]

    def ensure_network(self, spec: NetworkSpec) -> None:
        existing = self.networks.get(spec.name)
        if existing and existing.subnet != spec.subnet:
            raise RuntimeError(f"Network {spec.name} subnet changed")
        self.networks[spec.name] = spec

    def remove_network(self, name: str) -> None:
        self.networks.pop(name, None)

    def create_container(self, spec: ContainerSpec) -> str:
        container_id = f"{self.name}-{len(self.containers) + 1}"
        self.containers[container_id] = {"name": spec.name, "image": spec.image,
                                         "labels": dict(spec.labels), "status": "created"}
        return container_id

    def copy_files(self, container_id: str, files: dict[str, bytes]) -> None:
        self.containers[container_id].setdefault("files", {}).update(files)

    def start(self, container_id: str) -> None:
        self.started.append(container_id)
        self.containers[container_id]["status"] = "running"

    def remove(self, container_id: str) -> None:
        self.removed.append(container_id)
        self.containers.pop(container_id, None)

    def exec(self, container_id: str, argv: list[str], timeout: float = 30) -> tuple[int, str]:
        return 0, ""

    def ensure_image(self, ref: str) -> None:
        self.images.add(ref)