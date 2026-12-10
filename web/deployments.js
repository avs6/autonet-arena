(() => {
  const root = document.getElementById("managed-view");
  if (!root) return;
  const operator = root.dataset.operator === "true";
  root.innerHTML = `<section class="managed-panel" aria-labelledby="managed-title">
    <div class="managed-heading"><div><small>LIVE DOCKER TOPOLOGY</small><h2 id="managed-title">RAN expansion</h2></div>
      <strong id="managed-summary" role="status">Connecting…</strong></div>
    <div class="managed-flow" aria-label="AMF to managed gNodeBs to UPF and edge">
      <div class="managed-nf"><b>AMF</b><small>N2 · SCTP</small></div>
      <div class="managed-line signal-line"><i></i></div>
      <div class="managed-cells" id="managed-cells"></div>
      <div class="managed-line data-line"><i></i></div>
      <div class="managed-nf upf"><b>UPF</b><small>N3 · GTP-U</small></div>
      <div class="managed-line data-line"><i></i></div>
      <div class="managed-nf edge"><b>EDGE</b><small>N6 · HTTP</small></div>
    </div>
    <div id="managed-controls" class="managed-controls" ${operator ? "" : "hidden"}>
      <form id="managed-add"><label>gNodeB ID <input name="gnb" pattern="[a-z][a-z0-9-]*" maxlength="60" value="gnb-laptop-c" required></label>
        <label>UEs <input name="ues" type="number" min="1" max="100" value="3" required></label>
        <button type="submit">Add live cell</button></form>
      <small>Each managed cell has real subscriber registrations and tunnel probes. The laptop profile uses two cells with three UEs each.</small>
    </div>
    <p id="managed-notice" class="managed-notice" role="status"></p>
    <div id="managed-incidents" class="managed-incidents" aria-live="polite"></div>
  </section>`;
  const cells = root.querySelector("#managed-cells");
  const summary = root.querySelector("#managed-summary");
  const notice = root.querySelector("#managed-notice");
  const incidentList = root.querySelector("#managed-incidents");
  let revision = 0;
  let busy = false;

  async function api(path, method = "GET", body, rev) {
    const headers = method === "GET" ? {} : {"Content-Type": "application/json", "X-ANL4-Console": "1"};
    if (rev !== undefined) headers["If-Match"] = `"${rev}"`;
    const response = await fetch(path, {method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store"});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || `Request failed (${response.status})`);
    return data;
  }

  function node(tag, className, value) {
    const item = document.createElement(tag);
    item.className = className;
    item.textContent = value;
    return item;
  }

  async function refresh() {
    try {
      const [deployment, inventory, incidents, telemetry] = await Promise.all([
        api("/api/deployments"), api("/api/inventory/summary"), api("/api/incidents/managed"),
        api("/api/deployments/telemetry?history=1"),
      ]);
      const gnbs = telemetry.samples?.at(-1)?.gnbs || {};
      revision = inventory.revision;
      const blocks = deployment.actual?.blocks || [];
      const byGnb = new Map();
      for (const block of blocks) {
        const item = byGnb.get(block.gnb_id) || {expected: 0, healthy: 0, status: "running"};
        item.expected += block.expected_ues;
        item.healthy += block.probes.filter(probe => probe.status === "healthy").length;
        if (block.container_status !== "running") item.status = block.container_status;
        byGnb.set(block.gnb_id, item);
      }
      const incidentByGnb = new Map(incidents.incidents.map(item => [item.gnb_id, item]));
      const cards = [...byGnb].sort(([left], [right]) => left.localeCompare(right)).map(([id, state]) => {
        const card = node("article", "managed-cell", "");
        const incident = incidentByGnb.get(id);
        card.dataset.state = incident?.status === "detected" || state.healthy < state.expected ? "fault" : "healthy";
        card.append(node("strong", "managed-cell-name", id));
        card.append(node("small", "managed-cell-count", `${state.healthy}/${state.expected} UE probes · ${state.status}`));
        const dots = node("div", "managed-ue-dots", "");
        for (let i = 0; i < Math.min(state.expected, 20); i++) dots.append(node("span", i < state.healthy ? "ue-ok" : "ue-fault", ""));
        card.append(dots);
        if (operator) {
          const actions = node("div", "managed-cell-actions", "");
        const stopped = gnbs[id]?.status && gnbs[id].status !== "running";
        const fault = node("button", "managed-fault", stopped ? "Restore gNodeB" : "Simulate gNodeB down");
          fault.type = "button";
          fault.disabled = busy || deployment.job.status === "running";
          fault.addEventListener("click", () => change(`/api/deployments/faults/${encodeURIComponent(id)}`, "POST",
            {action: stopped ? "restore" : "stop"}));
          const remove = node("button", "managed-remove", "Remove");
          remove.type = "button";
          remove.disabled = busy || deployment.job.status === "running";
          remove.addEventListener("click", () => change(`/api/deployments/expansions/${encodeURIComponent(id)}`, "DELETE", undefined, revision));
          actions.append(fault, remove);
          card.append(actions);
        }
        return card;
      });
      cells.replaceChildren(...cards);
      if (!cards.length) cells.append(node("p", "managed-empty", "No managed cells yet"));
      const healthy = blocks.reduce((sum, block) => sum + block.probes.filter(probe => probe.status === "healthy").length, 0);
      const total = blocks.reduce((sum, block) => sum + block.expected_ues, 0);
      summary.textContent = `${healthy}/${total} managed UEs · ${deployment.job.status}`;
      summary.dataset.state = healthy < total ? "fault" : "healthy";
      incidentList.replaceChildren(...incidents.incidents.slice(0, 3).map(incident =>
        node("p", incident.status === "recovered" ? "incident-recovered" : "incident-active",
          `${incident.gnb_id}: ${incident.status} · ${incident.impact.affected}/${incident.impact.total} affected · ${incident.finding}`)));
    } catch (error) {
      summary.textContent = "Deployment status unavailable";
      notice.textContent = error.message;
    }
  }

  async function change(path, method, payload, rev) {
    if (busy) return;
    busy = true;
    notice.textContent = "Applying network change…";
    try {
      await api(path, method, payload, rev);
      notice.textContent = "Change submitted. Watching live probes…";
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      refresh();
    }
  }

  if (operator) root.querySelector("#managed-add").addEventListener("submit", event => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    change("/api/deployments/expansions", "POST",
      {gnb_id: String(data.get("gnb")).trim(), ue_count: Number(data.get("ues"))}, revision);
  });
  refresh();
  setInterval(refresh, 5000);
})();
