import pytest
from fastapi.testclient import TestClient

from anl4.config import CONFIG


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    """A Runtime on a temporary directory with the laptop-3cran topology and no telemetry loop."""
    monkeypatch.setattr(CONFIG, "runtime_dir", tmp_path)
    from anl4.runtime import Runtime
    from anl4.topology.generator import expand, load_spec
    runtime = Runtime(start_loops=False)
    runtime.settings.harnesses_on_open = []  # a harness run would reach for the real lab
    runtime.topologies.set_current(runtime.topologies.save(expand(load_spec("laptop-3cran"))))
    return runtime


@pytest.fixture
def client(runtime):
    from anl4.app import create_app
    return TestClient(create_app(runtime), client=("127.0.0.1", 50000))
