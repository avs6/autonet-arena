"""Real fault application for the chaos runner on the managed lab."""

import time

from anl4.orchestrator.managed_core import ManagedCore, address, ng_setup_ready


SUPPORTED = {"gnb-down", "upf-down", "edge-down", "n3-blackhole", "n6-route-lost"}


class ManagedInjector:
    def __init__(self, design, stack: str = "anl4-inventory"):
        self.design = design
        self.stack = stack

    def _core(self):
        return ManagedCore(self.design, stack=self.stack)

    def _site(self, key: str):
        for site in self.design["sites"]:
            if key in {site["id"], f"{site['id']}-upf", f"{site['id']}-edge"}:
                return site
        raise ValueError(f"No managed site owns {key}")

    def _n6(self, site):
        return address(site["n6"], 2)

    def apply(self, fault: str, target: str):
        if fault not in SUPPORTED:
            raise ValueError(f"Unsupported live fault: {fault}")
        core = self._core()
        try:
            if fault == "gnb-down":
                core.get(f"{target}-gnb").stop(timeout=2)
            elif fault in {"upf-down", "edge-down"}:
                core.get(target).stop(timeout=2)
            elif fault == "n3-blackhole":
                core.execute(core.get(f"{target}-gnb"), [
                    "iptables", "-w", "2", "-A", "OUTPUT", "-p", "udp",
                    "--dport", "2152", "-j", "DROP"])
            elif fault == "n6-route-lost":
                site = self._site(target)
                core.execute(core.get(f"{site['id']}-upf"), [
                    "ip", "route", "del", site["edge"], "via", self._n6(site)])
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
            elif fault == "upf-down":
                site = self._site(target)
                container = core.get(target)
                if container.status != "running":
                    container.start()
                index = self.design["sites"].index(site)
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline and not core.pfcp_ready(
                        container, address(self.design["core"], 40 + index)):
                    time.sleep(1)
                for cell in site["cells"]:
                    core.restart_ue(cell["id"])
            elif fault == "edge-down":
                container = core.get(target)
                if container.status != "running":
                    container.start()
            elif fault == "n3-blackhole":
                core.execute(core.get(f"{target}-gnb"), [
                    "iptables", "-w", "2", "-D", "OUTPUT", "-p", "udp",
                    "--dport", "2152", "-j", "DROP"])
            elif fault == "n6-route-lost":
                site = self._site(target)
                core.execute(core.get(f"{site['id']}-upf"), [
                    "ip", "route", "replace", site["edge"], "via", self._n6(site)])
        finally:
            core.close()