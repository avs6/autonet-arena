const element = (id) => document.getElementById(id);
const at = (timestamp) => new Date(timestamp).toLocaleTimeString();
const diagnostic = {
  session: { match: /check_subscriber|Registration and PDU/, nodes: ["amf", "smf"] },
  edge: { match: /check_edge_path|UPF route and edge/, nodes: ["upf", "router", "edge"] },
  n3: { match: /observe_n3|N3 GTP-U/, nodes: ["ran", "upf"] },
};
let live = {};
let actionPending = false;
let actionError = "";
let flowStart;
let eventsSeen = 0;
let renderedFeed;

function evidenceOf(event) {
  if (typeof event?.evidence !== "string") return event?.evidence;
  try { return JSON.parse(event.evidence); }
  catch { return undefined; }
}

function status(id, label, state) {
  const node = element(id);
  if (label !== undefined && node.textContent !== label) node.textContent = label;
  if (node.dataset.state !== state) node.dataset.state = state;
}

function step(id, state, detail) {
  status(id, undefined, state);
  const label = element(id).querySelector("small");
  if (label.textContent !== detail) label.textContent = detail;
}

function renderChapters(simulation, incident, working) {
  const phase = simulation?.phase;
  const repair = incident?.repair?.status;
  const recovered = incident?.recovered_at || simulation?.recovered_at;
  step("chapter-fault", simulation?.injected_at ? "fault" : phase === "applying" ? "working" : "pending",
    simulation?.injected_at ? at(simulation.injected_at) : phase === "applying" ? "Applying scenario" : "Awaiting simulation");
  step("chapter-probe", incident?.opened_at ? "fault" : phase === "injected" ? "working" : "pending",
    incident?.opened_at ? at(incident.opened_at) : "Monitoring subscriber");
  step("chapter-agent", incident?.agent_finished_at ? "done" : incident?.agent_started_at ? "working" : "pending",
    incident?.agent_started_at ? at(incident.agent_started_at) : "Awaiting incident");
  step("chapter-diagnosis", incident?.agent_finished_at ? incident.status === "diagnosed" ? "done" : "fault" : "pending",
    incident?.agent_finished_at ? at(incident.agent_finished_at) : "Awaiting evidence");
  step("chapter-recovery", recovered ? "done" : working ? "working" : "pending",
    recovered ? at(recovered) : phase === "recovering" ? "Verifying all subscribers" : phase === "resetting" ? "Operator reset"
    : repair === "applying" ? "Applying approved repair" : repair === "awaiting approval" ? "Awaiting approval" : "Awaiting reset");
}

function renderNetwork(observation, incident, n3Evidence, telemetryError) {
  const { subscriber, n6, ue_http: probe } = telemetryError ? {} : observation || {};
  const registered = subscriber?.registered;
  const session = subscriber?.session_active;
  const dnnFault = Boolean(registered && !session && subscriber.session_events.length);
  const accessFault = !telemetryError && observation?.ran?.gnb_running === false;
  const edge = n6?.edge_http_healthy;
  const edgeFault = edge === false && n6?.observed_routes.length > 0;
  const n6Fault = edge && n6?.upf_http_healthy === false;
  const probeHealthy = probe?.status === "healthy";
  const workingPeer = observation?.subscribers?.some(({ probe: peer }) => peer.status === "healthy");
  const unavailable = !observation || Boolean(telemetryError);
  const investigating = incident?.status === "investigating";

  status("probe-result", unavailable ? "Awaiting probe" : probeHealthy ? "Subscriber HTTP " + probe.http_status
    : probe?.status === "missing_tunnel" ? "No subscriber tunnel" : "Subscriber unreachable",
  unavailable ? "pending" : probeHealthy ? "healthy" : "fault");
  const impact = observation?.impact;
  status("ue-status", unavailable || !impact ? "—" : impact.affected + "/" + impact.total + " affected", impact?.affected ? "fault" : "healthy");
  status("map-ue", undefined, impact?.affected && !n6Fault && !edgeFault ? "fault" : "pending");
  status("map-ran", undefined, accessFault ? "fault" : "pending");
  status("ran-status", accessFault ? "gNodeB stopped" : "UERANSIM", accessFault ? "fault" : "pending");
  status("amf-status", registered ? "UE registered" : "—", registered ? "healthy" : "pending");
  status("smf-status", session ? "PDU active" : dnnFault ? "DNN rejected" : "—", dnnFault ? "fault" : "pending");
  status("map-smf", undefined, dnnFault ? "fault" : "pending");
  status("upf-status", n6Fault && !n6.observed_routes.length ? "N6 route missing" : n6Fault ? "N6 unreachable" : n6?.upf_http_healthy ? "N6 reachable" : "—", n6Fault ? "fault" : "pending");
  status("map-upf", undefined, n6Fault ? "fault" : "pending");
  status("n6-label", n6Fault ? "N6 fault" : "N6", n6Fault ? "fault" : "pending");
  status("edge-status", edge == null ? "—" : edge ? "App healthy" : "App offline", edge ? "healthy" : "pending");
  status("map-edge", undefined, edgeFault ? "fault" : "pending");
  status("agent-node-status", investigating ? "Investigating" : incident?.status === "diagnosed" ? "Diagnosis ready" : "Watching",
    investigating ? "working" : "pending");
  status("map-agent", undefined, investigating ? "working" : "pending");
  element("network-story").textContent = telemetryError || (accessFault
    ? "The shared gNodeB is down. The edge application is still reachable from the UPF."
    : edgeFault ? "The N6 route is installed, but the edge application health check fails."
    : n6Fault
    ? session ? "N6 is interrupted. The subscriber session and edge application remain healthy."
      : "The edge application is healthy, but the UPF cannot reach it over N6."
    : dnnFault ? "Registration succeeded. The requested DNN was rejected before a data session could form."
    : probeHealthy ? "The subscriber probe reached the edge application through the 5G tunnel."
    : probe ? "The subscriber probe is waiting for a usable data path." : "Waiting for telemetry…");
  expoMap.update({
    registered: registered || workingPeer, session: session || workingPeer, dnnFault, accessFault, edge, edgeFault,
    n3: workingPeer || session && n3Evidence?.status === "observed",
    n6: n6Fault ? "fault" : workingPeer || edgeFault && session ? "live" : "idle",
  });
}

function renderAgent(incident, settings, checks, modelRequested) {
  const active = incident?.status === "investigating";
  const provider = incident ? incident.provider : providerLabels[settings?.provider];
  element("provider").textContent = [provider, incident?.model || settings?.model].filter(Boolean).join(" · ") || "Awaiting model";
  status("agent-state", active ? "Working" : incident?.status === "diagnosed" ? "Complete" :
    incident?.agent_finished_at ? "Review" : "Standby", active ? "working" : incident?.status === "diagnosed" ? "healthy" : "pending");

  const sessionEvidence = evidenceOf(checks.session);
  const sessionValue = sessionEvidence?.session_active;
  const edgeEvidence = evidenceOf(checks.edge);
  const n3Evidence = evidenceOf(checks.n3);
  const sessionNote = sessionValue ? "Registered session inspected" : sessionEvidence?.registered
    ? "Registered · no active PDU" : "No active subscriber session";
  step("check-session", checks.session ? sessionEvidence?.status === "unavailable" ? "fault" : "done" : active ? "working" : "pending",
    checks.session ? sessionEvidence?.status === "unavailable" ? "Telemetry unavailable" : sessionNote
    : active ? "Checking subscriber state" : "Awaiting incident");
  for (const [name, event, result] of [["edge", checks.edge, edgeEvidence], ["n3", checks.n3, n3Evidence]]) {
    let note = "Awaiting incident";
    if (event) {
      if (result?.status === "unavailable") note = "Telemetry unavailable";
      else if (name === "edge") note = result?.upf_http_healthy ? "Edge path reachable" : "Path evidence collected";
      else note = result?.status === "observed" ? "Uplink packets observed" : "No uplink packets observed";
    } else if (sessionValue === false) note = "Skipped · affected UE has no PDU";
    else if (active) note = "Awaiting diagnostic result";
    const state = event ? result?.status === "unavailable" ? "fault" : "done"
      : active && Boolean(sessionValue) ? "working" : "pending";
    step("check-" + name, state, note);
  }
  step("check-model", incident?.agent_finished_at ? incident.status === "diagnosed" ? "done" : "fault"
    : modelRequested ? "working" : "pending", incident?.agent_finished_at ? incident.status === "diagnosed"
    ? "Finding published" : "Operator review" : modelRequested ? "Model request in progress" : "Awaiting evidence");

  const summary = incident?.summary;
  element("finding").hidden = !summary;
  if (summary) {
    const lines = summary.split("\n").map((line) => line.trim())
      .filter((line) => line && !line.endsWith(":") && !/^#|^based on (the|my)|^here('?s| is)/i.test(line));
    const excerpt = lines.slice(0, 2).join("\n").replace(/\*\*|\x60/g, "");
    element("finding-text").textContent = excerpt || summary;
  }
  return n3Evidence;
}

function diagnosticChecks(flow) {
  const recent = flow.slice(flowStart === flow[0]?.at ? eventsSeen : 0);
  if (flowStart !== flow[0]?.at) {
    flowStart = flow[0]?.at;
    expoMap.clear();
  }
  eventsSeen = flow.length;
  const checks = {};
  for (const [name, config] of Object.entries(diagnostic)) {
    checks[name] = flow.findLast((event) => event.source === "tool" && config.match.test(event.title)
      && event.evidence != null);
    const newEvent = recent.findLast((event) => event.source === "tool" && config.match.test(event.title));
    if (newEvent && Date.now() - Date.parse(newEvent.at) < 6500) {
      expoMap.signal(config.nodes, newEvent.evidence == null);
    }
  }
  return checks;
}

function renderFeed(events) {
  const latest = events.slice(-4);
  const signature = JSON.stringify(latest.map(({ at: time, title }) => [time, title]));
  if (signature === renderedFeed) return;
  renderedFeed = signature;
  element("feed-empty").hidden = latest.length > 0;
  element("feed").replaceChildren(...latest.map((event) => {
    const item = document.createElement("li");
    item.dataset.source = event.source;
    const meta = document.createElement("div");
    meta.className = "feed-meta";
    const actor = document.createElement("span");
    actor.textContent = flowLabels[event.source];
    const time = document.createElement("time");
    time.dateTime = event.at;
    time.textContent = at(event.at);
    const title = document.createElement("strong");
    title.textContent = event.title;
    meta.append(actor, time);
    item.append(meta, title);
    return item;
  }));
}

function render() {
  const { observation, incident, simulation, flow = [], settings, error } = live;
  const phase = simulation?.phase;
  const working = actionPending || incident?.repair?.status === "applying" || ["applying", "resetting", "recovering"].includes(phase);
  const active = incident?.status === "investigating";
  const waitingForProbe = phase === "injected" && !incident;
  const healthy = !error && observation?.ue_http.status === "healthy";
  element("fault").disabled = working || active || waitingForProbe;
  element("simulate").disabled = working || active || waitingForProbe || !healthy || !faults[element("fault").value];
  element("reset").disabled = working || active || !observation || healthy && phase !== "error";
  element("simulate").textContent = phase === "applying" ? "Simulating…" : "Simulate fault";
  element("reset").textContent = ["resetting", "recovering"].includes(phase) ? "Resetting…" : "Reset lab";
  const notice = actionError || simulation?.error;
  element("action-message").hidden = !notice;
  element("action-message").textContent = notice || "";
  status("connection", error ? "Lab unavailable" : observation ? "Live lab" : "Connecting",
    error ? "fault" : observation ? "healthy" : "pending");
  renderChapters(simulation, incident, working);
  const checks = diagnosticChecks(flow);
  const n3Evidence = renderAgent(incident, settings, checks, flow.some(({ title }) => title === "Model diagnosis requested"));
  renderNetwork(observation, incident, n3Evidence, error);
  renderFeed(flow);
  incidentExtras.render(live);
}

async function labAction(path, payload) {
  actionPending = true;
  actionError = "";
  render();
  try {
    const simulation = await request(path, "POST", payload);
    live = payload ? { ...live, simulation, incident: null, flow: [] } : { ...live, simulation };
  } catch (error) {
    actionError = error.message;
  } finally {
    actionPending = false;
    render();
  }
}

function describeScenario() {
  element("scenario-detail").textContent = faults[element("fault").value]?.description || "Loading scenarios…";
}

element("fault").addEventListener("change", describeScenario);
element("simulate").addEventListener("click", () => labAction("/api/simulations", { fault: element("fault").value }));
element("reset").addEventListener("click", () => {
  if (window.confirm("Reset the Compose lab and clear the current fault?")) labAction("/api/reset");
});
element("fullscreen").addEventListener("click", async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await document.documentElement.requestFullscreen();
  } catch {
    actionError = "Full screen is unavailable in this browser. Open Expo view in a standalone browser window.";
    render();
  }
});
document.addEventListener("fullscreenchange", () => {
  element("fullscreen").textContent = document.fullscreenElement ? "Exit full screen" : "Full screen";
});
loadFaults(element("fault")).then(describeScenario).catch((error) => {
  actionError = "Could not load scenarios: " + error.message;
  render();
});
arenaLive.subscribe((state, connected, changed) => {
  if (connected && !changed.has("status")) return;
  live = connected ? state.status : {...live, error: "Console connection unavailable. Reconnecting…"};
  render();
});
