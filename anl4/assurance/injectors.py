"""Real fault application for the chaos runner, covering the full fault catalog."""

from contextlib import ExitStack
import time

from anl4.faults.advanced import ADVANCED, exercise
from anl4.faults.catalog import MANAGED_CATALOG
from anl4.orchestrator.managed_core import ManagedCore, address, ng_setup_ready, wait_until


SUPPORTED = set(MANAGED_CATALOG)


class ManagedInjector:
    def __init__(self, design, stack: str = "anl4-inventory"):
        self.design = design
        self.stack = stack
        self._pending: dict[tuple[str, str], tuple[ManagedCore, ExitStack, object]] = {}

    def _core(self):
        return ManagedCore(self.design, stack=self.stack)

    def _resolve(self, target: str):
        if target == "managed-region":
            return None, [cell["id"] for site in self.design["sites"] for cell in site["cells"]]
        for site in self.design["sites"]:
            if site["id"] == target or any(cell["id"] == target for cell in site["cells"]):
                return site, [cell["id"] for cell in site["cells"]]
        raise ValueError(f"No managed site owns {target}")

    def _site(self, target: str):
        site, _ = self._resolve(target)
        if site is None:
            raise ValueError("A region target has no single site")
        return site

    def _n6(self, site):
        return address(site["n6"], 2)

    def apply(self, fault: str, target: str):
        if fault not in SUPPORTED:
            raise ValueError(f"Unsupported live fault: {fault}")
        if fault in ADVANCED:
            site, cells = self._resolve(target)
            core = self._core()
            stack = ExitStack()
            try:
                _, restored = exercise(core, fault, site, target, cells, stack)
            except Exception:
                stack.close()
                core.close()
                raise
            self._pending[(fault, target)] = (core, stack, restored)
            return
        core = self._core()
        try:
            if fault == "gnb-down":
                core.get(f"{target}-gnb").stop(timeout=2)
            elif fault == "upf-down":
                core.get(f"{self._site(target)['id']}-upf").stop(timeout=2)
            elif fault == "edge-down":
                core.get(f"{self._site(target)['id']}-edge").stop(timeout=2)
            elif fault == "n3-blackhole":
                core.execute(core.get(f"{target}-gnb"), [
                    "iptables", "-w", "2", "-A", "OUTPUT", "-p", "udp",
                    "--dport", "2152", "-j", "DROP"])
            elif fault == "n6-route-lost":
                site = self._site(target)
                core.execute(core.get(f"{site['id']}-upf"), [
                    "ip", "route", "del", site["edge"], "via", self._n6(site)])
            elif fault == "fiber-cut":
                site = self._site(target)
                network = core.client.networks.get(core.name(f"{site['id']}-fronthaul"))
                for cell in site["cells"]:
                    network.disconnect(core.get(f"{cell['id']}-gnb"))
            elif fault == "return-route-lost":
                site = self._site(target)
                core.execute(core.get(f"{site['id']}-router"), [
                    "ip", "route", "del", self.design["pool"],
                    "via", address(site["n6"], 10)])
        finally:
            core.close()

    def clear(self, fault: str, target: str):
        if fault not in SUPPORTED:
            raise ValueError(f"Unsupported live fault: {fault}")
        if fault in ADVANCED:
            core, stack, restored = self._pending.pop((fault, target))
            try:
                stack.close()
                if restored:
                    wait_until(restored, f"{fault} restored", timeout=45)
            finally:
                core.close()
            return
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
                container = core.get(f"{site['id']}-upf")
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
                container = core.get(f"{self._site(target)['id']}-edge")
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
            elif fault == "fiber-cut":
                site = self._site(target)
                network = core.client.networks.get(core.name(f"{site['id']}-fronthaul"))
                for offset, cell in enumerate(site["cells"]):
                    container = core.get(f"{cell['id']}-gnb")
                    try:
                        network.connect(container, ipv4_address=address(site["fronthaul"], 20 + offset),
                                        aliases=[cell["id"]])
                    except Exception:  # noqa: BLE001 - already connected is fine
                        pass
                    core.restart_ue(cell["id"])
            elif fault == "return-route-lost":
                site = self._site(target)
                core.execute(core.get(f"{site['id']}-router"), [
                    "ip", "route", "replace", self.design["pool"],
                    "via", address(site["n6"], 10)])
        finally:
            core.close()