"""Construct a read-only tool client and run the selected in-process adapter."""

import subprocess
from uuid import uuid4

from anl4.harness.contract import IncidentEnvelope
from anl4.network import lab


class LabToolClient:
    def check_subscriber(self, subscriber):
        return lab.session_status(subscriber)

    def check_edge_path(self):
        return lab.n6_status()

    def check_ran(self):
        return {"gnb_running": "gnb" in lab.running_services()}

    def observe_n3(self, subscriber):
        command = [
            "docker", "compose", "exec", "-T", "upf", "timeout", "6", "tcpdump",
            "-i", "any", "-nn", "-c", "1", "udp dst port 2152 and src host 10.203.10.131",
        ]
        with subprocess.Popen(command, cwd=lab.ROOT, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8") as capture:
            startup = []
            try:
                for line in capture.stderr:
                    startup.append(line)
                    if "listening on" in line:
                        break
                observation = lab.subscriber_probe(subscriber)
                packets, diagnostics = capture.communicate(timeout=10)
            except BaseException:
                capture.kill()
                capture.communicate()
                raise
        if not any("listening on" in line for line in startup):
            return {"status": "unavailable", "detail": ("".join(startup) + diagnostics).strip(), "probe": observation}
        if capture.returncode not in (0, 124):
            return {"status": "unavailable", "detail": diagnostics.strip(), "probe": observation}
        if observation["status"] == "missing_tunnel":
            return {"status": "unavailable", "detail": "No UE tunnel for the probe", "probe": observation}
        return {
            "status": "observed" if capture.returncode == 0 and packets.strip() else "not_observed",
            "capture_window_seconds": 6,
            "packet_observation": packets.strip(), "probe": observation,
        }


def investigate(settings=None, key=None, emit=None, incident_id=None):
    from anl4.harness.adapters.deepagents.adapter import DeepAgentsAdapter
    from anl4.harness.adapters.deepagents.model_config import Settings, environment_key

    if settings is None:
        settings = Settings()
        key = environment_key(settings)
    if emit is None:
        emit = lambda *args: None
    envelope = IncidentEnvelope(incident_id or uuid4().hex, lab.snapshot())
    return DeepAgentsAdapter().investigate(envelope, LabToolClient(), emit, settings, key)
