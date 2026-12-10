const topologyView = (() => {
  const element = (id) => document.getElementById(id);
  const parts = [...document.querySelectorAll("[data-part]")];
  const views = [...document.querySelectorAll("[data-view]")];
  const unknown = "Awaiting telemetry";
  const yesNo = (value, yes, no) => value == null ? unknown : value ? yes : no;

  const topology = {
    ue: ["Subscriber · UERANSIM UE", "The simulated handset registers with the core and sends the HTTP probe through its subscriber tunnel.", ({ subscriber, ue_http: probe }) => [
      ["Registration", yesNo(subscriber?.registered, "Registered", "Deregistered")],
      ["Subscriber tunnel", probe?.interface || "uesimtun0"],
      ["Subscriber IP", probe?.source_ip || subscriber?.session_details?.match(/\baddress:\s+(\d[\d.]+)/)?.[1] || "Unavailable"],
      ["Probe result", probe?.http_status ? "HTTP " + probe.http_status : probe?.status?.replaceAll("_", " ") || unknown],
    ]],
    radio: ["Uu · Simulated radio", "UERANSIM emulates the radio leg between the UE and gNodeB.", () => [
      ["Path", "Subscriber ↔ gNodeB"], ["Transport", "UERANSIM radio link simulation"],
    ]],
    gnb: ["gNodeB · UERANSIM RAN", "Terminates the simulated radio link. The gNodeB sends signaling to the AMF and user packets to the UPF.", ({ subscriber }) => [
      ["gNodeB address", "10.203.10.131"], ["PLMN / TAC", "999-70 / 1"],
      ["Subscriber session", yesNo(subscriber?.session_active, "Active", "Unavailable")],
    ]],
    amf: ["AMF · Access and Mobility Management Function", "Handles registration, mobility, and NAS signaling for the subscriber.", ({ subscriber }) => [
      ["NGAP endpoint", "10.203.10.130:38412 / SCTP"],
      ["UE registration", yesNo(subscriber?.registered, "Registered", "Deregistered")],
    ]],
    n2: ["N2 · RAN signaling", "Carries NGAP signaling between the gNodeB and AMF.", () => [
      ["Path", "gNodeB ↔ AMF"], ["Protocol", "NGAP over SCTP · 38412"],
    ]],
    n11: ["N11 · AMF to SMF", "Carries session management requests between the AMF and SMF through the service-based architecture.", () => [
      ["Path", "AMF ↔ SMF"], ["Protocol", "HTTP/2 SBI · SCP in this lab"],
    ]],
    smf: ["SMF · Session Management Function", "Processes PDU session requests and configures forwarding rules on the UPF.", ({ subscriber }) => [
      ["Requested DNN", subscriber?.requested_dnn || unknown],
      ["Provisioned DNN", subscriber?.provisioned_dnn || unknown],
      ["PDU session", yesNo(subscriber?.session_active, "Active", "Unavailable")],
      ["Session cause", subscriber?.session_events?.at(-1)?.match(/cause \[([^\]]+)\]/)?.[1] || "—"],
    ]],
    n4: ["N4 · UPF control", "Carries PFCP control messages from the SMF to the UPF. This view shows the configured interface.", () => [
      ["Path", "SMF ↔ UPF"], ["Protocol", "PFCP over UDP · 8805"],
    ]],
    services: ["Open5GS core services", "Supporting functions in the Compose lab. Individual service health is evaluated outside this topology view.", () => [
      ["Authentication and data", "AUSF, UDM, UDR + MongoDB"], ["Discovery and proxy", "NRF, SCP"],
      ["Policy and selection", "PCF, BSF, NSSF"],
    ]],
    n3: ["N3 · GTP-U user plane", "Carries encapsulated subscriber packets between the gNodeB and UPF.", ({ ue_http: probe }, incident) => {
      const evidence = incident?.evidence?.find(({ tool }) => tool === "observe_n3");
      let observed = "Awaiting diagnostic capture";
      if (evidence && !incident.recovered_at) {
        try { observed = JSON.parse(evidence.result).status?.replaceAll("_", " ") || observed; }
        catch { observed = "Capture result unavailable"; }
      }
      return [["Path", "gNodeB ↔ UPF"], ["Protocol", "GTP-U over UDP · 2152"],
        ["Traffic evidence", probe?.status === "healthy" ? "Subscriber path verified" : observed]];
    }],
    upf: ["UPF · User Plane Function", "Decapsulates subscriber traffic and forwards it over N6 to the edge data network.", ({ n6 }) => [
      ["Subscriber subnet", "10.45.0.0/16"], ["N6 address", "10.203.20.10"],
      ["UPF-to-edge HTTP", yesNo(n6?.upf_http_healthy, "Reachable", "Unreachable")],
    ]],
    n6: ["N6 · UPF to edge router", "Carries IP traffic from the UPF toward the edge application. The N6 scenario removes the dedicated edge prefix from the UPF.", ({ n6 }) => [
      ["Expected edge prefix", n6?.expected_route?.dst || "10.203.30.0/24"],
      ["Expected next hop", n6?.expected_route?.gateway || "10.203.20.2"],
      ["Observed next hop", n6 ? n6.observed_routes.map(({ gateway }) => gateway).filter(Boolean).join(", ") || "Route missing" : unknown],
      ["UPF-to-edge HTTP", yesNo(n6?.upf_http_healthy, "Reachable", "Unreachable")],
    ]],
    router: ["Edge router · Linux forwarding", "Routes between the N6 transport network and the application LAN, with a return path to the subscriber subnet.", () => [
      ["N6 facing", "10.203.20.2"], ["Edge LAN facing", "10.203.30.2"], ["Subscriber return subnet", "10.45.0.0/16"],
    ]],
    "edge-link": ["Edge LAN · Data network", "Carries forwarded IP packets between the edge router and the edge service.", () => [
      ["Network", "10.203.30.0/24"], ["Application endpoint", "10.203.30.10:8080"],
    ]],
    edge: ["Edge app · HTTP health endpoint", "An independent probe checks the application while the subscriber probe checks the complete 5G path.", ({ n6 }) => [
      ["Endpoint", "10.203.30.10:8080/health"], ["Local health check", yesNo(n6?.edge_http_healthy, "Healthy", "Unreachable")],
    ]],
  };

  const mappings = {
    anl3: {
      title: "TM Forum AN Level 3 · Conditional autonomy",
      scope: "Operator in the loop",
      description: "Automation handles defined conditions. Operators retain oversight of decisions and changes.",
      tags: ["Probe detects", "Agent diagnoses", "Operator approves", "Probes verify"],
      stages: [
        ["Sense", "Live", "The UE tunnel probe opens an incident after consecutive failures."],
        ["Analyze", "Live", "Deep Agents correlates registration, PDU session, and N3 or N6 evidence."],
        ["Decide and act", "Operator", "The operator approves the fixed N6 route repair or resets the lab for other faults."],
        ["Verify", "Live", "Two successful probe rounds across the subscriber fleet confirm recovery."],
      ],
    },
    anl4: {
      title: "TM Forum AN Level 4 · High autonomy",
      scope: "Target design",
      description: "A service intent guides decisions and closed-loop action across domains within defined policy.",
      tags: ["Service intent", "Cross-domain decision", "Policy-gated repair", "Verify and roll back"],
      stages: [
        ["Service intent", "Target", "Define the expected subscriber experience as HTTP reachability through an active PDU session."],
        ["Decide", "Target", "Use RAN, core, and edge evidence to select an action within a preapproved policy."],
        ["Execute", "Target", "Restore the approved N6 route automatically when guard conditions pass. Escalate DNN exceptions."],
        ["Verify and govern", "Live + target", "Reuse the subscriber probe. Add automated rollback or escalation if verification fails."],
      ],
    },
  };

  let selected = "ue";
  let state = {};
  let previousDetail = "";

  function renderDetail() {
    const [title, role, describe] = topology[selected];
    const values = describe(state.error ? {} : state.observation || {}, state.incident);
    const signature = JSON.stringify([selected, values]);
    if (signature === previousDetail) return;
    previousDetail = signature;
    element("detail-title").textContent = title;
    element("detail-role").textContent = role;
    element("detail-values").replaceChildren(...values.map(([key, value]) => {
      const metric = document.createElement("div");
      const term = document.createElement("dt");
      const detail = document.createElement("dd");
      term.textContent = key;
      detail.textContent = value;
      metric.append(term, detail);
      return metric;
    }));
  }

  function selectPart(name) {
    selected = name;
    for (const part of parts) part.setAttribute("aria-pressed", String(part.dataset.part === name));
    renderDetail();
  }

  function selectView(name) {
    for (const view of views) view.setAttribute("aria-pressed", String(view.dataset.view === name));
    const mapping = mappings[name];
    const panel = element("autonomy-panel");
    const overlay = element("topology-overlay");
    const context = element("overlay-context");
    panel.hidden = overlay.hidden = context.hidden = !mapping;
    if (!mapping) return;
    panel.dataset.level = overlay.dataset.level = name;
    context.textContent = name === "anl4" ? "AN Level 4 target design" : "AN Level 3 scenario mapping";
    element("autonomy-title").textContent = mapping.title;
    element("autonomy-scope").textContent = mapping.scope;
    element("autonomy-description").textContent = mapping.description;
    ["ue", "core", "path", "edge"].forEach((id, index) => {
      element("overlay-" + id).textContent = mapping.tags[index];
    });
    element("autonomy-stages").replaceChildren(...mapping.stages.map(([stage, status, description]) => {
      const item = document.createElement("li");
      const label = document.createElement("span");
      const heading = document.createElement("h3");
      const note = document.createElement("p");
      label.className = "role-label";
      label.dataset.role = status.toLowerCase().split(" ")[0];
      label.textContent = status;
      heading.textContent = stage;
      note.textContent = description;
      item.append(label, heading, note);
      return item;
    }));
  }

  for (const part of parts) {
    part.setAttribute("aria-controls", "topology-inspector");
    part.addEventListener("click", () => selectPart(part.dataset.part));
  }
  for (const view of views) view.addEventListener("click", () => selectView(view.dataset.view));
  selectPart("ue");
  selectView("anl3");
  return { update(live) { state = live; renderDetail(); } };
})();
