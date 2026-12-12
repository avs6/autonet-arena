"""Operate and observe the isolated 5G demo from a local or LAN console."""

import asyncio
import logging
import os
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from ipaddress import IPv4Address, IPv4Network
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from anl4.faults.catalog import CATALOG
from anl4.harness.runner import investigate
from anl4.network.lab import ROOT, reset_lab, set_route, simulate_fault, snapshot
from incident_report import brief, report_data, scorecard, seconds
from anl4.harness.adapters.deepagents.model_config import (
    OLLAMA_URL, OPENROUTER_URL, PROVIDER_LABELS, Settings, SettingsUpdate,
    chat_model, check_key_transport, environment_key,
)
from anl4.api.security import ConsoleNetworkScope, local_write
from anl4.api.inventory import router as inventory_router
from anl4.api.deployments import router as deployments_router, resume_after_start
from anl4.domain.store import InventoryStore
from anl4.orchestrator.reconcile import summarize_sample
from anl4.collectors.live import managed_blocks, sample as sample_deployment
from anl4.telemetry.bus import TelemetryBus
from anl4.show import ShowService
from anl4.assurance.managed import ManagedIncidentTracker
from anl4.api.ues import router as ues_router
from anl4.api.live import LiveHub, router as live_router
from anl4.api.lab_profiles import router as lab_profiles_router
from anl4.api.fault_scenarios import router as fault_scenarios_router, setup as setup_fault_scenarios
from anl4.api.assurance import router as assurance_router
from anl4.api.auth import router as auth_router, setup_auth
from anl4.api.harness import router as harness_router, setup_harness
from anl4.api.managed import router as managed_router
from anl4.api.map import router as map_router
from anl4.api.show import router as show_router
from anl4.api.reporting import router as reporting_router
from anl4.assurance.incidents import Symptom
from anl4.assurance.state import AssuranceState
from anl4.assurance.runbooks import RunbookStore
from anl4.assurance.reporting import ReportService
from anl4.tmf import TmfService, router as tmf_router
from anl4.domain.lab_profiles import templates as lab_profile_templates
from anl4.domain.profile_store import LabProfileStore

logger = logging.getLogger(__name__)
SETTINGS_FILE = ROOT / ".console-settings.json"


class FaultRequest(BaseModel):
    fault: str

    @field_validator("fault")
    @classmethod
    def known_fault(cls, value):
        if value not in CATALOG:
            raise ValueError("Unknown lab fault")
        return value


class RepairDecision(BaseModel):
    proposal_id: str
    decision: Literal["approve", "decline"]


N6_REPAIR = {"device": "UPF", "prefix": "10.203.30.0/24", "next_hop": "10.203.20.2"}


def repair_eligible(observation):
    if not observation:
        return False
    n6 = observation["n6"]
    return (
        observation["ran"]["gnb_running"]
        and observation["edge_running"]
        and observation["impact"]["affected"] > 0
        and observation["impact"]["unknown"] == 0
        and any(entry["session"]["session_active"] for entry in observation["subscribers"])
        and n6["edge_http_healthy"] and not n6["upf_http_healthy"]
        and not n6["observed_routes"]
        and n6["expected_route"] == {"dst": N6_REPAIR["prefix"], "gateway": N6_REPAIR["next_hop"]}
    )


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def record(flow, source, title, detail, evidence=None):
    flow.append({"at": timestamp(), "source": source, "title": title, "detail": detail, "evidence": evidence})


def load_settings():
    try:
        return Settings.model_validate_json(SETTINGS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValidationError):
        logger.exception("Could not load console settings")
        return Settings()


def ollama_json(base_url, path, payload=None):
    url = f"{base_url}{path}"
    response = (
        httpx.get(url, timeout=6, follow_redirects=False) if payload is None
        else httpx.post(url, json=payload, timeout=6, follow_redirects=False)
    )
    response.raise_for_status()
    return response.json()


def store_settings(settings, verify_model):
    if settings.provider == "ollama" and verify_model:
        metadata = ollama_json(settings.base_url, "/api/show", {"model": settings.model})
        if "tools" not in metadata.get("capabilities", []):
            raise ValueError("Choose an installed Ollama model that supports tool calling.")
    draft = SETTINGS_FILE.with_suffix(".tmp")
    draft.write_text(settings.model_dump_json(indent=2) + "\n", encoding="utf-8")
    draft.replace(SETTINGS_FILE)


def key_for(runtime, settings):
    if settings.provider == "ollama":
        return None
    if runtime.credential and runtime.credential[0] == settings.identity:
        return runtime.credential[1]
    return environment_key(settings)


def candidate_key(runtime, settings, payload):
    supplied = payload.api_key.get_secret_value().strip() if payload.api_key else ""
    if settings.provider == "ollama":
        return None
    return supplied or (environment_key(settings) if payload.clear_key else key_for(runtime, settings))


def test_ping() -> str:
    """Return a short acknowledgement for the synthetic connection test."""
    return "ok"


def test_model(settings, key):
    started = time.monotonic()
    with chat_model(settings, key, timeout=18, token_limit=256) as model:
        result = model.bind_tools([test_ping]).invoke(
            "Call the test_ping tool now. This is a connection test and no prose is needed."
        )
    return {
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "tool_call": any(call["name"] == "test_ping" for call in result.tool_calls),
    }


async def diagnose_incident(runtime, incident, settings, key, flow):
    incident["agent_started_at"] = timestamp()
    record(flow, "agent", "Deep Agents picked up the incident",
           f"{PROVIDER_LABELS[settings.provider]} · {settings.model}")
    loop = asyncio.get_running_loop()

    def emit(*args):
        loop.call_soon_threadsafe(record, flow, *args)

    try:
        report = await asyncio.to_thread(investigate, settings, key, emit, incident["id"])
    except Exception as error:
        logger.warning("Deep Agents investigation failed (%s)", type(error).__name__)
        incident.update(
            status="review_needed",
            summary="The investigation could not finish. Test the configured model in Settings.",
        )
        record(flow, "agent", "Investigation needs review", incident["summary"])
    else:
        incident.update(report)
        titles = {"diagnosed": "Diagnosis published", "undetermined": "Diagnosis is inconclusive",
                  "healthy": "Service recovered before investigation"}
        detail = "See Agent findings for the diagnosis and its supporting evidence."
        if report["status"] == "healthy":
            detail = "The UE probe returned HTTP 200."
        record(flow, "agent", titles[report["status"]], detail)
        if report["status"] == "diagnosed" and repair_eligible(runtime.live["observation"]):
            incident["repair"] = {
                **N6_REPAIR, "id": uuid4().hex, "status": "awaiting approval",
                "proposed_at": timestamp(),
            }
            record(flow, "agent", "N6 repair ready for review", "The fixed lab repair matches live route evidence.",
                   {**N6_REPAIR, "observed": "Route missing"})
    finally:
        incident["agent_finished_at"] = timestamp()


async def monitor(runtime):
    state = runtime.live
    failures = successes = 0
    last_transition = None
    first_failed_at = None
    while True:
        async with runtime.lab_lock:
            try:
                observation = await asyncio.to_thread(snapshot)
                observation["sampled_at"] = timestamp()
            except Exception as error:
                if "is not running" in str(error):
                    # The legacy Compose lab is not deployed; the managed lab
                    # has its own collectors. Stay quiet instead of logging.
                    state["error"] = None
                    state["observation"] = None
                    failures = successes = 0
                else:
                    if state["error"] is None:
                        logger.exception("Lab telemetry unavailable")
                    state["error"] = "Lab telemetry unavailable. Check the Compose services."
                    failures = successes = 0
            else:
                state.update(observation=observation, error=None, sampled_at=timestamp())
                incident, simulation = state["incident"], state["simulation"]
                transition = (id(simulation), simulation["phase"]) if simulation else None
                if transition != last_transition:
                    failures = successes = 0
                    last_transition = transition
                impact = observation["impact"]
                failing = impact["affected"] > 0
                healthy = not failing and impact["unknown"] == 0
                repair = incident.get("repair") if incident else None
                if repair and repair["status"] == "applied":
                    healthy = healthy and any(route.get("gateway") == repair["next_hop"]
                                              for route in observation["n6"]["observed_routes"])
                failures = failures + 1 if failing else 0
                successes = successes + 1 if healthy else 0
                active_incident = incident and not incident.get("recovered_at")
                paused = simulation and simulation["phase"] in {"applying", "resetting"}
                if failures == 1 and not active_incident and not paused:
                    first_failed_at = state["sampled_at"]
                    if not simulation or simulation["phase"] == "recovered":
                        state["flow"] = []
                    record(state["flow"], "probe", "Subscriber probe failed",
                           f"{impact['affected']} of {impact['total']} affected.", impact)
                verification_started = (simulation or {}).get("repair_at") or (simulation or {}).get("reset_at")
                if (simulation and simulation["phase"] == "recovering" and not healthy
                    and (failures >= 3 or (seconds(verification_started, state["sampled_at"]) or 0) >= 30)):
                    simulation.update(phase="error", error="Subscriber recovery could not be verified.")
                    if repair and repair["status"] == "applied":
                        repair["status"] = "verification failed"
                    record(state["flow"], "probe", "Recovery check failed", simulation["error"],
                           observation["ue_http"])
                recovering = active_incident or simulation and simulation["phase"] in {"recovering", "injected"}
                if successes == 1 and recovering:
                    record(state["flow"], "probe", "Subscriber HTTP restored",
                           "All subscribers passed the first round. Waiting for confirmation.", impact)
                if successes >= 2:
                    if active_incident:
                        incident["recovered_at"] = timestamp()
                    if repair and repair["status"] in {"applied", "awaiting approval"}:
                        repair["status"] = "verified" if repair["status"] == "applied" else "expired"
                    if simulation and simulation["phase"] in {"recovering", "injected"}:
                        simulation.update(phase="recovered", recovered_at=timestamp())
                    if successes == 2 and recovering:
                        record(state["flow"], "probe", "Recovery verified",
                               "All subscribers passed two consecutive rounds.", observation["subscribers"])
                if (
                    failures >= runtime.settings.failure_threshold
                    and not active_incident
                    and not paused
                    and (runtime.investigation is None or runtime.investigation.done())
                ):
                    incident = {
                        "id": uuid4().hex[:12],
                        "opened_at": timestamp(),
                        "first_failed_at": first_failed_at,
                        "started_at": simulation.get("injected_at") if simulation and simulation["phase"] == "injected"
                        else first_failed_at,
                        "status": "investigating",
                        "initial_probe": observation["ue_http"],
                        "initial_impact": impact,
                        "scenario": CATALOG.get((simulation or {}).get("fault"), {}).get("name", "Observed subscriber outage"),
                        "model": runtime.settings.model,
                        "provider": PROVIDER_LABELS[runtime.settings.provider],
                    }
                    state["incident"] = incident
                    record(state["flow"], "probe", "Incident detected",
                           f"{impact['affected']} of {impact['total']} affected after {failures} failed rounds.", impact)
                    runtime.investigation = asyncio.create_task(
                        diagnose_incident(runtime, incident, runtime.settings,
                                          key_for(runtime, runtime.settings), state["flow"])
                    )
        await asyncio.sleep(2)


async def run_lab_action(runtime, simulation, fault=None):
    async with runtime.lab_lock:
        try:
            if fault:
                await asyncio.to_thread(simulate_fault, fault)
                simulation.update(phase="injected", injected_at=timestamp(), error=None)
                record(runtime.live["flow"], "lab", "Fault applied", "The selected fault is active in the 5G lab.")
            else:
                await asyncio.to_thread(reset_lab)
                simulation.update(phase="recovering", reset_at=timestamp(), error=None)
                record(runtime.live["flow"], "lab", "Lab baseline restored", "The monitor now verifies subscriber recovery.")
        except Exception:
            logger.exception("Lab action failed")
            message = "Fault could not be confirmed." if fault else "Reset could not be confirmed."
            simulation.update(phase="error", error=message + " Check the console logs.")
            record(runtime.live["flow"], "lab", "Lab action failed", simulation["error"])


async def collect_deployment_telemetry(runtime):
    while True:
        try:
            sample = await asyncio.to_thread(sample_deployment)
            # The managed inventory lab is independent of the legacy Compose
            # deployment job, so gate the tracker on its own probe evidence.
            sample["ue_blocks"] = managed_blocks(
                sample, os.environ.get("ANL4_TMF_STACK", "anl4-inventory"))
            sample["managed_incident_events"] = runtime.managed_tracker.observe(
                sample, ready=bool(sample["ue_blocks"]))
            if os.environ.get("ANL4_ASSURANCE_SYMPTOMS") == "1":
                symptoms = []
                for block in sample["ue_blocks"].values():
                    expected = block.get("expected_ues", 0)
                    probes = block.get("probe", {}).get("probes", [])
                    healthy = sum(probe.get("status") == "healthy" for probe in probes)
                    if expected and healthy < expected:
                        symptoms.append(Symptom(
                            type="ue_probe_failure", entity_id=block.get("gnb_id"),
                            detail=f"{healthy}/{expected} probes healthy"))
                if symptoms:
                    runtime.assurance_healthy_streak = 0
                    try:
                        runtime.assurance.observe(symptoms)
                    except Exception:
                        logger.exception("Assurance symptom ingestion failed")
                else:
                    runtime.assurance_healthy_streak = getattr(
                        runtime, "assurance_healthy_streak", 0) + 1
                    if runtime.assurance_healthy_streak >= 2:
                        closed = False
                        for incident in runtime.assurance.store.list():
                            if incident.status == "open" and any(
                                    symptom.type == "ue_probe_failure"
                                    for symptom in incident.symptoms):
                                runtime.assurance.store.close(incident.id, "probes recovered")
                                closed = True
                        if closed:
                            runtime.assurance.save()
            await asyncio.to_thread(runtime.telemetry_bus.publish_sample, sample)
            runtime.deployment_telemetry.append(sample)
            runtime.deployment_actual = summarize_sample(sample, runtime.inventory.revision())
        except Exception:
            logger.exception("Deployment telemetry collection failed")
        await asyncio.sleep(10)


@asynccontextmanager
async def lifespan(app):
    runtime = app.state
    runtime.inventory = InventoryStore(ROOT / ".inventory.sqlite3")
    setup_fault_scenarios(runtime)
    runtime.lab_profiles = LabProfileStore(runtime.inventory.engine, lab_profile_templates())
    runtime.deployment_lock = asyncio.Lock()
    runtime.deployment_task = None
    runtime.deployment_job = {"status": "idle"}
    runtime.deployment_telemetry = deque(maxlen=120)
    runtime.deployment_actual = None
    runtime.telemetry_bus = TelemetryBus(ROOT / ".anl4-runtime" / "telemetry")
    runtime.managed_tracker = ManagedIncidentTracker()
    runtime.tmf = TmfService(
        stack=os.environ.get("ANL4_TMF_STACK", "anl4-inventory"),
        profile=os.environ.get("ANL4_TMF_PROFILE", "laptop"),
        tracker=runtime.managed_tracker)
    runtime.assurance = AssuranceState(
        stack=os.environ.get("ANL4_TMF_STACK", "anl4-inventory"),
        profile=os.environ.get("ANL4_TMF_PROFILE", "laptop"))
    runtime.runbooks = RunbookStore(
        ROOT / ".anl4-runtime" / "runbooks",
        stack=os.environ.get("ANL4_TMF_STACK", "anl4-inventory"))
    runtime.reports = ReportService(
        runtime.assurance, runtime.runbooks,
        ROOT / ".anl4-runtime" / "reports" / os.environ.get("ANL4_TMF_STACK", "anl4-inventory"),
        stack=os.environ.get("ANL4_TMF_STACK", "anl4-inventory"))
    setup_harness(runtime)
    setup_auth(runtime)
    runtime.show = ShowService(runtime)
    runtime.live = {"observation": None, "incident": None, "simulation": None, "error": None, "flow": []}
    runtime.settings = load_settings()
    runtime.credential = None
    runtime.lab_lock = asyncio.Lock()
    runtime.settings_lock = asyncio.Lock()
    runtime.investigation = runtime.operation = None
    runtime.live_hub = LiveHub(runtime)
    await runtime.live_hub.start()
    monitor_task = asyncio.create_task(monitor(runtime))
    resume_task = asyncio.create_task(resume_after_start(runtime))
    telemetry_task = asyncio.create_task(collect_deployment_telemetry(runtime))
    try:
        yield
    finally:
        monitor_task.cancel()
        resume_task.cancel()
        telemetry_task.cancel()
        await runtime.live_hub.stop()
        await asyncio.gather(monitor_task, resume_task, telemetry_task, return_exceptions=True)
        tasks = [task for task in (runtime.operation, runtime.investigation) if task]
        if runtime.managed_scenario_task:
            tasks.append(runtime.managed_scenario_task)
        if runtime.deployment_task:
            tasks.append(runtime.deployment_task)
        await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.assurance.clear_injections()
        await runtime.show.stop()
        runtime.inventory.close()


app = FastAPI(title="AutoNet Arena", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
allowed_hosts = ["127.0.0.1", "localhost"]
lan_address = os.environ.get("ANL4_LAN_ADDRESS")
lan_subnet = os.environ.get("ANL4_LAN_SUBNET")
if lan_address or lan_subnet:
    if not lan_address or not lan_subnet:
        raise ValueError("Set both ANL4_LAN_ADDRESS and ANL4_LAN_SUBNET for LAN access")
    address = IPv4Address(lan_address)
    subnet = IPv4Network(lan_subnet)
    if (address not in subnet or not any(subnet.subnet_of(IPv4Network(private)) for private in
                                       ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))):
        raise ValueError("The console address must be in the configured private LAN subnet")
    allowed_hosts.append(str(address))
app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
app.add_middleware(ConsoleNetworkScope, lan_subnet=lan_subnet)


@app.exception_handler(RequestValidationError)
async def validate_request(request, error):
    # Validation errors must never echo the request or the supplied credential.
    if request.url.path.startswith("/api/lab-profiles"):
        fields = []
        for issue in error.errors():
            location = ".".join(str(part) for part in issue["loc"][1:])
            fields.append(f"{location or 'Profile'}: {issue['msg']}")
        return JSONResponse(status_code=422, content={"detail": "; ".join(fields[:5])})
    return JSONResponse(
        status_code=422, content={"detail": "Check the endpoint URL, model, and numeric settings."},
    )


@app.get("/api/status")
async def status():
    return {**app.state.live, "scorecard": scorecard(app.state.live), "settings": app.state.settings.model_dump()}


@app.get("/api/faults")
async def list_faults():
    return CATALOG


@app.post("/api/simulations", status_code=202, dependencies=[Depends(local_write)])
async def start_simulation(payload: FaultRequest):
    runtime = app.state
    if runtime.operation and not runtime.operation.done():
        raise HTTPException(409, "Wait for the current lab action to finish.")
    if runtime.investigation and not runtime.investigation.done():
        raise HTTPException(409, "Wait for the investigation to finish.")
    if (runtime.live["simulation"] or {}).get("phase") == "recovering":
        raise HTTPException(409, "Wait for subscriber recovery to be verified.")
    observation = runtime.live["observation"]
    if runtime.live["error"] or not observation or any(observation["impact"][key] for key in ("affected", "unknown")):
        raise HTTPException(409, "Restore a healthy lab baseline before simulating a fault.")
    simulation = {"fault": payload.fault, "phase": "applying", "requested_at": timestamp()}
    runtime.live.update(simulation=simulation, incident=None, flow=[])
    record(runtime.live["flow"], "operator", "Simulation requested", payload.fault.replace("-", " "))
    runtime.operation = asyncio.create_task(run_lab_action(runtime, simulation, payload.fault))
    return simulation


@app.post("/api/reset", status_code=202, dependencies=[Depends(local_write)])
async def reset_simulation():
    runtime = app.state
    if runtime.operation and not runtime.operation.done():
        raise HTTPException(409, "Wait for the current lab action to finish.")
    if runtime.investigation and not runtime.investigation.done():
        raise HTTPException(409, "Wait for the investigation to finish.")
    simulation = runtime.live["simulation"] or {}
    if simulation.get("phase") == "recovering":
        raise HTTPException(409, "Wait for subscriber recovery to be verified.")
    simulation.update(phase="resetting", error=None)
    repair = (runtime.live["incident"] or {}).get("repair")
    if repair and repair["status"] == "awaiting approval":
        repair["status"] = "expired"
    runtime.live["simulation"] = simulation
    record(runtime.live["flow"], "operator", "Reset requested", "The operator chose to restore the lab baseline.")
    runtime.operation = asyncio.create_task(run_lab_action(runtime, simulation))
    return simulation


async def apply_approved_repair(runtime, proposal):
    async with runtime.lab_lock:
        flow = runtime.live["flow"]
        simulation = runtime.live["simulation"] or {}
        try:
            current = await asyncio.to_thread(snapshot)
            if not repair_eligible(current):
                proposal["status"] = "stale"
                record(flow, "lab", "Repair stopped", "Live preconditions no longer match the preview.")
                return
            await asyncio.to_thread(set_route, "repair")
        except Exception:
            logger.exception("Approved N6 repair failed")
            proposal["status"] = "failed"
            record(flow, "lab", "Repair failed", "Review the lab state before retrying.")
        else:
            proposal.update(status="applied", applied_at=timestamp())
            simulation.update(phase="recovering", repair_at=proposal["applied_at"], error=None)
            runtime.live["simulation"] = simulation
            record(flow, "lab", "Approved N6 route restored", "Verifying the route and all subscriber probes.", N6_REPAIR)


@app.post("/api/repair", status_code=202, dependencies=[Depends(local_write)])
async def decide_repair(payload: RepairDecision):
    runtime = app.state
    incident = runtime.live["incident"] or {}
    proposal = incident.get("repair")
    if (
        not proposal or proposal["id"] != payload.proposal_id or proposal["status"] != "awaiting approval"
        or incident.get("recovered_at") or (runtime.operation and not runtime.operation.done())
    ):
        raise HTTPException(409, "This repair proposal is no longer pending.")
    proposal.update(decision=payload.decision, decided_at=timestamp())
    if payload.decision == "decline":
        proposal["status"] = "declined"
        record(runtime.live["flow"], "operator", "N6 repair declined", "No network change was made.")
    else:
        proposal["status"] = "applying"
        record(runtime.live["flow"], "operator", "N6 repair approved", "Validating current route and reachability.")
        runtime.operation = asyncio.create_task(apply_approved_repair(runtime, proposal))
    return proposal


@app.get("/api/incident/export")
async def export_incident(format: Literal["brief", "json"] = "brief"):
    state = app.state.live
    if not state["incident"]:
        raise HTTPException(404, "There is no current incident to export.")
    name = "5g-incident-" + state["incident"]["id"]
    if format == "json":
        return JSONResponse(report_data(state), headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
    return Response(brief(state), media_type="text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="{name}.md"'})


@app.get("/api/settings")
async def list_models():
    runtime = app.state
    settings = runtime.settings
    result = {
        "settings": settings.model_dump(), "endpoint": settings.base_url, "models": [],
        "has_key": bool(key_for(runtime, settings)),
        "defaults": {"ollama": OLLAMA_URL, "openrouter": OPENROUTER_URL, "openai": "https://api.openai.com/v1"},
    }
    if settings.provider != "ollama":
        return result
    try:
        payload = await asyncio.to_thread(ollama_json, settings.base_url, "/api/tags")
        result["models"] = sorted(model["name"] for model in payload.get("models", []))
    except (httpx.HTTPError, ValueError):
        result["error"] = "Ollama’s model list is unavailable. Enter a model name or test the connection."
    return result


@app.put("/api/settings", dependencies=[Depends(local_write)])
async def update_settings(payload: SettingsUpdate):
    runtime = app.state
    settings = Settings.model_validate(payload.model_dump(exclude={"api_key", "clear_key"}))
    async with runtime.settings_lock:
        key = candidate_key(runtime, settings, payload)
        try:
            check_key_transport(settings, key)
            verify = (settings.identity, settings.model) != (runtime.settings.identity, runtime.settings.model)
            await asyncio.to_thread(store_settings, settings, verify)
        except httpx.HTTPError as error:
            raise HTTPException(400, "Could not verify the selected Ollama model at this endpoint.") from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except OSError as error:
            logger.exception("Could not save console settings")
            raise HTTPException(500, "Could not save settings.") from error
        runtime.settings = settings
        if payload.api_key and payload.api_key.get_secret_value().strip() and settings.provider != "ollama":
            runtime.credential = (settings.identity, key)
        elif payload.clear_key or (runtime.credential and runtime.credential[0] != settings.identity):
            runtime.credential = None
    return settings


@app.post("/api/settings/test", dependencies=[Depends(local_write)])
async def test_settings(payload: SettingsUpdate):
    settings = Settings.model_validate(payload.model_dump(exclude={"api_key", "clear_key"}))
    key = candidate_key(app.state, settings, payload)
    try:
        check_key_transport(settings, key)
        if settings.provider == "openrouter" and not key:
            raise ValueError("Enter an OpenRouter API key or set OPENROUTER_API_KEY.")
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    try:
        return await asyncio.to_thread(test_model, settings, key)
    except Exception as error:
        logger.warning("Model connection test failed (%s)", type(error).__name__)
        raise HTTPException(502, "The model request failed. Check the base URL, model ID, and API key.") from error


app.include_router(inventory_router)
app.include_router(deployments_router)
app.include_router(ues_router)
app.include_router(live_router)
app.include_router(lab_profiles_router)
app.include_router(fault_scenarios_router)
app.include_router(managed_router)
app.include_router(map_router)
app.include_router(assurance_router)
app.include_router(harness_router)
app.include_router(auth_router)
app.include_router(tmf_router)
app.include_router(show_router)
app.include_router(reporting_router)


@app.get("/", include_in_schema=False)
def home():
    """The React console is the product; the legacy page stays on /index.html."""
    return RedirectResponse(url="/app/")


@app.get("/index.html", include_in_schema=False)
def legacy_console():
    return RedirectResponse(url="/app/")


@app.get("/expo.html", include_in_schema=False)
def legacy_expo():
    """The old expo page is superseded by the recorded show app."""
    return RedirectResponse(url="/show")


@app.get("/show", include_in_schema=False)
def show_page():
    return FileResponse(ROOT / "web" / "show.html")


@app.get("/show/director", include_in_schema=False)
def show_director_page():
    return FileResponse(ROOT / "web" / "director.html")


ARENA_DIST = ROOT / "frontend" / "dist"
if ARENA_DIST.exists():
    app.mount("/app", StaticFiles(directory=ARENA_DIST, html=True), name="arena")
app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="console")
