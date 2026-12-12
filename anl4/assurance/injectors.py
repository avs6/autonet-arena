"""Real fault application for the chaos runner on the managed lab."""

import time

from anl4.orchestrator.managed_core import ManagedCore, ng_setup_ready


SUPPORTED = {"gnb-down"}


class ManagedInjector:
    def __init__(self, design, stack: str = "anl4-inventory"):
        self.design = design
        self.stack = stack

    def _core(self):
        return ManagedCore(self.design, stack=self.stack)

    def apply(self, fault: str, target: str):
        if fault not in SUPPORTED:
            raise ValueError(f"Unsupported live fault: {fault}")
        core = self._core()
        try:
            if fault == "gnb-down":
                core.get(f"{target}-gnb").stop(timeout=2)
        finally:
            core.close()

    def clear(self, fault: str, target: str):
        if fault not in SUPPORTED:
            raise ValueError(f"Unsupported live fault: {fault}")
        core = self._core()
        try:
            if fault == "gnb-down":
                container = core.get(f"{target}-gnb")
                if container.status != "running":
                    container.start()
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and not ng_setup_ready(container):
                    time.sleep(1)
                core.restart_ue(target)
        finally:
            core.close()