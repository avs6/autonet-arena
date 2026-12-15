"""The remediation actions the executor can run against the lab."""

from __future__ import annotations

from anl4.executor.core import Action
from anl4.faults.mechanisms import clear_impairments, reprovision, restart_amf, restart_upf, restore_route
from anl4.lab.deployer import wait_until


def build_actions(lab_factory, topology_provider) -> dict[str, Action]:
    def topo():
        topology = topology_provider()
        if topology is None:
            raise RuntimeError("no topology is deployed")
        return topology

    def restart_gnb(target):
        topology = topo()
        with lab_factory() as lab:
            key = topology.get(target).attrs["container"]
            lab.restart_gnb(key)
            wait_until(lambda: lab.ng_up(key), f"NG Setup for {target}", 60)
            for block in topology.children(target, "ue_block"):
                lab.restart_ue(block.attrs["container"], block.attrs["probe_container"])
        return f"restarted {target} and re-attached its UEs"

    def restart_nf(target):
        topology = topo()
        entity = topology.get(target)
        with lab_factory() as lab:
            if entity.kind == "nf" and entity.attrs.get("nf_type") == "amf":
                restart_amf(lab, topology)
            elif entity.kind == "upf":
                restart_upf(lab, topology, target)
            else:
                container = lab.get(entity.attrs["container"])
                container.reload()
                container.restart(timeout=3) if container.status == "running" else container.start()
        return f"restarted {target}"

    def restore(target):
        topology = topo()
        with lab_factory() as lab:
            restore_route(lab, topology, target)
        return f"restored the edge route on {target}"

    def clear_link(target):
        topology = topo()
        entity = topology.get(target)
        if entity.kind == "link":
            target = entity.attrs["a"]
        with lab_factory() as lab:
            done = clear_impairments(lab, topology, target)
        return "; ".join(done) or "no impairment found"

    def reprovision_subscriber(target):
        topology = topo()
        with lab_factory() as lab:
            reprovision(lab, topology, target)
        return f"re-provisioned {topology.get(target).attrs['count']} subscribers and re-attached them"

    return {
        "restart_gnb": Action("restart_gnb", ("gnb",), True, restart_gnb,
                              "Restart the gNodeB software (or power it on) and re-attach its UEs."),
        "restart_nf": Action("restart_nf", ("nf", "upf", "edge", "router"), True, restart_nf,
                             "Restart a network function, UPF or edge application."),
        "restore_route": Action("restore_route", ("upf",), True, restore,
                                "Re-add the UPF's route to the C-RAN edge network."),
        "clear_link_impairment": Action("clear_link_impairment", ("gnb", "cran", "upf", "link"), True, clear_link,
                                        "Switch the entity's transport paths to protection (removes "
                                        "filters, delay and fronthaul cuts)."),
        "reprovision_subscriber": Action("reprovision_subscriber", ("ue_block",), False, reprovision_subscriber,
                                         "Re-provision the UE block's subscriber records and re-attach."),
    }
