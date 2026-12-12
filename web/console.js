const byId = (id) => document.getElementById(id);
const modelStates = {
  investigating: "Deep Agents is investigating",
  diagnosed: "Diagnosis available",
  undetermined: "Diagnosis undetermined",
  review_needed: "Operator review needed",
  healthy: "Subscriber recovered before investigation",
};
const clockTime = (timestamp) => new Date(timestamp).toLocaleTimeString();
let live = {};
let actionPending = false;
let actionError = "";
let renderedReport = "";
let firstFlowEvent;
let flowLength = 0;

function health(id, status, label) {
  const element = byId(id);
  element.dataset.health = status;
  if (label && element.textContent !== label) element.textContent = label;
}

function renderTopology(observation, unavailable, incident) {
  if (!observation || unavailable) {
    for (const id of ["registration", "session", "n6", "edge", "http"]) health(id, "pending", "—");
    for (const id of ["ue-node", "gnb-node", "smf-node", "upf-node", "edge-node", "radio-link", "n3-link", "n6-link"]) {
      health(id, "pending");
    }
    return;
  }
  const { subscriber, ue_http: probe, n6 } = observation;
  const registered = subscriber.registered;
  const session = subscriber.session_active;
  const sessionRejected = registered && !session && subscriber.session_events.length > 0;
  const edgeHealthy = n6.edge_http_healthy;
  const upfReachable = n6.upf_http_healthy;
  const n6Failed = edgeHealthy && !upfReachable;
  const accessFault = observation.ran?.gnb_running === false;
  health("registration", registered ? "ok" : "failed", subscriber.subscriber + (registered ? " registered" : " unavailable"));
  health("ue-node", registered ? "ok" : "failed");
  health("gnb-node", accessFault ? "failed" : "pending");
  health("radio-link", accessFault ? "failed" : registered ? "ok" : "pending");
  health("session", session ? "ok" : sessionRejected ? "failed" : "pending",
    session ? "PDU active" : sessionRejected ? "PDU rejected" : "No PDU session");
  health("smf-node", sessionRejected ? "failed" : "pending");
  const confirmedN3 = incident?.evidence?.some(({ tool, result }) => {
    if (tool !== "observe_n3") return false;
    try { return JSON.parse(result).status === "observed"; }
    catch { return false; }
  });
  const workingPeer = observation.subscribers?.some(({ probe: subscriberProbe }) => subscriberProbe.status === "healthy");
  health("n3-link", accessFault ? "failed" : workingPeer || session && confirmedN3 ? "ok" : "pending");
  health("n6", upfReachable ? "ok" : n6Failed ? "failed" : "pending",
    upfReachable ? "N6 reachable" : n6Failed && !n6.observed_routes.length ? "N6 route missing" : "N6 probe failed");
  health("upf-node", n6Failed ? "failed" : "pending");
  health("n6-link", upfReachable ? "ok" : n6Failed ? "failed" : "pending");
  health("edge", edgeHealthy ? "ok" : "failed", edgeHealthy ? "App healthy" : "App unreachable");
  health("edge-node", edgeHealthy ? "ok" : "failed");
  const reached = probe.status === "healthy";
  health("http", reached ? "ok" : "failed",
    reached ? "HTTP " + probe.http_status : probe.status === "missing_tunnel" ? "No UE tunnel" : "Unreachable");
}

function stage(name, state, detail) {
  const element = byId("stage-" + name);
  element.dataset.stage = state;
  element.querySelector("small").textContent = detail;
}

function formatFindings(text) {
  return (text || "").split("\n").filter((line) => line.trim()).map((line) => {
    const heading = line.match(/^#{1,6}\s+(.+)/);
    const block = document.createElement(heading ? "h4" : "p");
    block.textContent = (heading?.[1] || line)
      .replace(/^\s*[-*]\s+/, "• ")
      .replace(/\*\*(.+?)\*\*|\x60([^\x60]+)\x60/g, (_, bold, code) => bold || code);
    return block;
  });
}

function showReport(incident) {
  const summary = incident?.summary;
  const evidence = incident?.evidence || [];
  const report = JSON.stringify([summary, evidence]);
  if (report === renderedReport) return;
  renderedReport = report;
  byId("incident-report").hidden = !summary;
  byId("summary").replaceChildren(...formatFindings(summary));
  byId("evidence").replaceChildren(...evidence.map(({ tool, result }) => {
    const item = document.createElement("li");
    const details = document.createElement("details");
    const label = document.createElement("summary");
    const content = document.createElement("pre");
    label.textContent = tool?.replaceAll("_", " ") || "Tool result";
    try { content.textContent = JSON.stringify(JSON.parse(result), null, 2); }
    catch { content.textContent = result; }
    details.append(label, content);
    item.append(details);
    return item;
  }));
}

function renderIncident(incident, simulation) {
  const phase = simulation?.phase;
  const injected = simulation?.injected_at;
  const agentStarted = incident?.agent_started_at;
  const agentFinished = incident?.agent_finished_at;
  const recovered = incident?.recovered_at || simulation?.recovered_at;
  stage("fault", injected ? "fault" : phase === "applying" ? "active" : "waiting",
    injected ? clockTime(injected) : phase === "applying" ? "Applying scenario…" : "Awaiting simulation");
  stage("detected", incident ? "fault" : injected && !recovered ? "active" : "waiting",
    incident ? clockTime(incident.opened_at) : "Awaiting probe");
  stage("agent", agentFinished ? "done" : agentStarted ? "active" : "waiting",
    agentStarted ? clockTime(agentStarted) : "Awaiting incident");
  stage("result", agentFinished ? incident.status === "diagnosed" ? "done" : "fault" : "waiting",
    agentFinished ? clockTime(agentFinished) : "Awaiting investigation");
  stage("recovered", recovered ? "done" : phase === "recovering" ? "active" : "waiting",
    recovered ? clockTime(recovered) : phase === "recovering" ? "Checking subscriber…" : "Awaiting reset");

  const faultName = faults[simulation?.fault]?.name;
  const summary = recovered ? "Subscriber recovered"
    : modelStates[incident?.status] || (injected ? "Waiting for the probe to detect the fault" : "Waiting for a fault");
  const headline = [faultName, summary].filter(Boolean).join(" · ");
  if (byId("incident-state").textContent !== headline) byId("incident-state").textContent = headline;
  byId("incident-model").hidden = !incident?.model;
  byId("incident-model").textContent = [incident?.provider, incident?.model].filter(Boolean).join(" · ");
  showReport(incident);
}

function renderFlow(events = []) {
  const list = byId("flow-events");
  if (firstFlowEvent !== events[0]?.at || flowLength > events.length) {
    firstFlowEvent = events[0]?.at;
    flowLength = 0;
    list.replaceChildren();
  }
  byId("flow-empty").hidden = events.length > 0;
  byId("flow-count").textContent = events.length ? events.length + " events" : "";
  for (const event of events.slice(flowLength)) {
    const item = document.createElement("li");
    item.dataset.source = event.source;
    const time = document.createElement("time");
    time.dateTime = event.at;
    time.textContent = clockTime(event.at);
    const body = document.createElement("div");
    const source = document.createElement("span");
    source.className = "flow-source";
    source.textContent = flowLabels[event.source];
    const title = document.createElement("strong");
    title.textContent = event.title;
    const detail = document.createElement("p");
    detail.textContent = event.detail;
    body.append(source, title, detail);
    if (event.evidence != null) {
      const details = document.createElement("details");
      const label = document.createElement("summary");
      label.textContent = "Inspect evidence";
      const value = document.createElement("pre");
      let evidence = event.evidence;
      if (typeof evidence === "string") {
        try { evidence = JSON.parse(evidence); } catch { /* Keep the tool's text intact. */ }
      }
      value.textContent = typeof evidence === "string" ? evidence : JSON.stringify(evidence, null, 2);
      details.append(label, value);
      body.append(details);
    }
    item.append(time, body);
    list.append(item);
  }
  flowLength = events.length;
}

function render() {
  const { observation, incident, simulation, error, settings } = live;
  const phase = simulation?.phase;
  const working = actionPending || incident?.repair?.status === "applying" || ["applying", "resetting", "recovering"].includes(phase);
  const investigating = incident?.status === "investigating";
  const baseline = !error && observation?.ue_http.status === "healthy";
  const waitingForDetection = phase === "injected" && !incident;
  health("connection", error ? "failed" : observation ? "ok" : "pending",
    error ? "Telemetry unavailable" : observation ? "Lab connected" : "Connecting");
  byId("notice").hidden = !error;
  byId("notice").textContent = error || "";
  byId("current-model").textContent = settings ? providerLabels[settings.provider] + " · " + settings.model : "—";
  byId("fault").disabled = working || investigating || waitingForDetection;
  byId("simulate").disabled = working || investigating || waitingForDetection || !baseline || !faults[byId("fault").value];
  byId("reset").disabled = working || investigating || !observation || baseline && phase !== "error";
  byId("simulate").textContent = phase === "applying" ? "Simulating…" : "Simulate fault";
  byId("reset").textContent = ["resetting", "recovering"].includes(phase) ? "Resetting…" : "Reset lab";
  const errorMessage = actionError || simulation?.error;
  const hint = working ? "The lab action is running."
    : investigating ? "The agent is collecting diagnostic evidence."
    : waitingForDetection ? "Waiting for consecutive failed probes."
    : baseline ? "The subscriber is ready for a simulation." : "Reset the lab to restore the baseline.";
  health("action-state", errorMessage ? "failed" : "pending", errorMessage || hint);
  renderTopology(observation, error, incident);
  topologyView.update(live);
  renderIncident(incident, simulation);
  incidentExtras.render(live);
  renderFlow(live.flow);
}

async function labAction(path, payload) {
  actionPending = true;
  actionError = "";
  render();
  try {
    const simulation = await request(path, "POST", payload);
    live = path.endsWith("simulations")
      ? { ...live, simulation, incident: null, flow: [] }
      : { ...live, simulation };
  } catch (error) {
    actionError = error.message;
  } finally {
    actionPending = false;
    render();
  }
}

function updateFaultDescription() {
  byId("fault-description").textContent = faults[byId("fault").value]?.description || "Loading scenarios…";
}

byId("fault").addEventListener("change", updateFaultDescription);
byId("simulate").addEventListener("click", () => labAction("/api/simulations", { fault: byId("fault").value }));
byId("reset").addEventListener("click", () => {
  if (window.confirm("Reset the Compose lab and clear the current fault?")) labAction("/api/reset");
});
loadFaults(byId("fault")).then(updateFaultDescription).catch((error) => {
  actionError = "Could not load scenarios: " + error.message;
  render();
});
arenaLive.subscribe((state, connected, changed) => {
  if (connected && !changed.has("status")) return;
  live = connected ? state.status : {...live, error: "Console connection unavailable. Reconnecting…"};
  render();
});
