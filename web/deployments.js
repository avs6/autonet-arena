(() => {
  const root = document.getElementById("managed-view");
  if (!root) return;
  const operator = root.dataset.operator === "true";
  root.innerHTML = `<section class="managed-panel" aria-labelledby="managed-title">
    <div class="managed-heading"><div><small>LIVE DOCKER TOPOLOGY</small><h2 id="managed-title">Radio access network</h2></div>
      <strong id="managed-summary" role="status">Connecting…</strong></div>
    <div class="managed-flow" aria-label="Parallel gNodeB paths between the AMF and UPF, with N6 to the edge">
      <div class="managed-nf"><b>AMF</b><small>N2 · SCTP</small></div>
      <div class="managed-line signal-line"><i></i></div>
      <div class="managed-cells" id="managed-cells"></div>
      <div class="managed-line data-line"><i></i></div>
      <div class="managed-nf upf"><b>UPF</b><small>N3 · GTP-U</small></div>
      <div class="managed-line data-line"><i></i></div>
      <div class="managed-nf edge"><b>EDGE</b><small>N6 · HTTP</small></div>
    </div>
    <div id="managed-controls" class="managed-controls" ${operator ? "" : "hidden"}>
      <form id="managed-add"><label>gNodeB ID <input name="gnb" pattern="[a-z][a-z0-9]*(?:-[a-z0-9]+)*" maxlength="60" placeholder="gnb-demo-1" required></label>
        <label>UEs <input name="ues" type="number" min="1" max="100" value="3" required></label>
        <button type="submit">Add live cell</button></form>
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
      const [deployment, incidents, fleet] = await Promise.all([
        api("/api/deployments"), api("/api/incidents/managed"),
        api("/api/ues?limit=1&include_gnbs=true"),
      ]);
      revision = fleet.revision;
      const incidentByGnb = new Map(incidents.incidents.map(item => [item.gnb_id, item]));
      const waiting = ["queued", "running"].includes(deployment.job.status);
      const cards = fleet.gnbs.map(state => {
        const {id} = state;
        const card = node("article", "managed-cell", "");
        const incident = incidentByGnb.get(id);
        const failed = incident?.status === "detected" || state.fault > 0 || state.status === "failed";
        card.dataset.state = failed ? "fault" : state.healthy < state.expected ? "pending" : "healthy";
        card.append(node("strong", "managed-cell-name", id));
        card.append(node("small", "managed-cell-count", `${state.healthy}/${state.expected} UE probes · ${state.status}`));
        const dots = node("div", "managed-ue-dots", "");
        for (let i = 0; i < Math.min(state.expected, 20); i++) {
          dots.append(node("span", i < state.healthy ? "ue-ok" : i < state.healthy + state.fault ? "ue-fault" : "ue-pending", ""));
        }
        card.append(dots);
        if (operator && state.managed) {
          const actions = node("div", "managed-cell-actions", "");
          const stopped = state.observed && state.observed !== "running";
          const fault = node("button", "managed-fault", stopped ? "Restore gNodeB" : "Simulate gNodeB down");
          fault.type = "button";
          fault.disabled = busy || waiting || !state.observed;
          fault.addEventListener("click", () => {
            if (!stopped && !window.confirm(`Stop ${id}? ${state.expected} UEs may lose service.`)) return;
            change(`/api/deployments/faults/${encodeURIComponent(id)}`, "POST",
              {action: stopped ? "restore" : "stop"});
          });
          const remove = node("button", "managed-remove", "Remove");
          remove.type = "button";
          remove.disabled = busy || waiting;
          remove.addEventListener("click", () => {
            if (!window.confirm(`Remove ${id} and its ${state.expected} UEs from the live lab?`)) return;
            change(`/api/deployments/expansions/${encodeURIComponent(id)}`, "DELETE", undefined, revision);
          });
          actions.append(fault, remove);
          card.append(actions);
        }
        return card;
      });
      cells.replaceChildren(...cards);
      if (!cards.length) cells.append(node("p", "managed-empty", "No managed cells yet"));
      const healthy = fleet.summary.probes_ok;
      const total = fleet.summary.ues;
      summary.textContent = `${healthy}/${total} UE probes · ${fleet.gnbs.length} gNodeBs · ${deployment.job.status}`;
      summary.dataset.state = healthy < total ? "fault" : "healthy";
      incidentList.replaceChildren(...incidents.incidents.slice(0, 3).map(incident =>
        node("p", incident.status === "recovered" ? "incident-recovered" : "incident-active",
          incident.status === "recovered"
            ? `${incident.gnb_id}: recovered · all ${incident.impact.total} UE probes healthy`
            : `${incident.gnb_id}: detected · ${incident.impact.affected}/${incident.impact.total} affected · ${incident.finding}`)));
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
