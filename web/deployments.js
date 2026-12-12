(() => {
  const root = document.getElementById("managed-view");
  if (!root) return;
  const operator = root.dataset.operator === "true";
  root.innerHTML = `<section class="managed-panel" aria-labelledby="managed-title">
    <div class="managed-heading"><div><small>LIVE DOCKER TOPOLOGY</small><h2 id="managed-title">Managed radio access network</h2></div>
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
        <label>gNodeBs <input name="gnbs" type="number" min="1" max="60" value="1" required></label>
        <label>UEs per gNodeB <input name="ues" type="number" min="1" max="100" value="3" required></label>
        <button type="submit" disabled>Add gNodeBs</button></form>
      <form id="managed-append"><label>Managed gNodeB <select name="gnb" required></select></label>
        <label>Additional UEs <input name="ues" type="number" min="1" max="100" value="1" required></label>
        <button type="submit" disabled>Add UEs</button></form>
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
  let connected = false;
  let managed = false;
  let polling = false;
  let fleet;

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

  async function pollManaged() {
    if (polling) return;
    polling = true;
    try {
      const data = await api("/api/managed/status");
      if (data.available) {
        managed = true;
        connected = true;
        fleet = data;
        refresh();
      } else {
        managed = false;
      }
    } catch (error) {
      managed = false;
    } finally {
      polling = false;
    }
  }

  function refresh() {
    if (!fleet) return;
    const {job} = fleet;
    const gnbs = Object.values(fleet.gnbs).sort((a, b) => a.id.localeCompare(b.id));
    const incidents = Object.values(fleet.incidents).sort((a, b) => b.opened_at.localeCompare(a.opened_at));
    const waiting = !connected || busy || ["queued", "running"].includes(job.status);
    if (operator) {
      const target = root.querySelector("#managed-append select");
      const oldValue = target.value;
      const options = gnbs.filter(gnb => gnb.managed).map(({id}) => new Option(id, id));
      target.replaceChildren(...options);
      if (options.some(option => option.value === oldValue)) target.value = oldValue;
      root.querySelector("#managed-add button").disabled = waiting;
      root.querySelector("#managed-append button").disabled = waiting || !options.length;
    }
    revision = fleet.revision;
    const incidentByGnb = new Map(incidents.map(item => [item.gnb_id, item]));
    const cards = gnbs.map(state => {
      const {id} = state;
      const card = node("article", "managed-cell", "");
      const incident = incidentByGnb.get(id);
      const failed = incident?.status === "detected" || state.fault > 0 || state.status === "failed";
      card.dataset.state = failed ? "fault" : state.healthy < state.expected ? "pending" : "healthy";
      card.append(node("strong", "managed-cell-name", id));
      const label = state.status === "planned" ? "pending" : state.status;
      card.append(node("small", "managed-cell-count", `${state.healthy}/${state.expected} UE probes · ${label}`));
      const dots = node("div", "managed-ue-dots", "");
      for (let i = 0; i < Math.min(state.expected, 20); i++) {
        dots.append(node("span", i < state.healthy ? "ue-ok" : i < state.healthy + state.fault ? "ue-fault" : "ue-pending", ""));
      }
      card.append(dots);
      if (operator && state.managed) {
        const actions = node("div", "managed-cell-actions", "");
        if (!managed) {
          const stopped = state.observed && state.observed !== "running";
          const fault = node("button", "managed-fault", stopped ? "Restore gNodeB" : "Simulate gNodeB down");
          fault.type = "button";
          fault.disabled = busy || waiting || !state.observed;
          fault.addEventListener("click", () => {
            if (!stopped && !window.confirm(`Stop ${id}? ${state.expected} UEs may lose service.`)) return;
            change(`/api/deployments/faults/${encodeURIComponent(id)}`, "POST",
              {action: stopped ? "restore" : "stop"});
          });
          actions.append(fault);
        }
        const remove = node("button", "managed-remove", "Remove");
        remove.type = "button";
        remove.disabled = busy || waiting;
        remove.addEventListener("click", () => {
          if (!window.confirm(`Remove ${id} and its ${state.expected} UEs?`)) return;
          if (managed) submitOrders([{action: "delete", gnb: id}]);
          else change(`/api/deployments/expansions/${encodeURIComponent(id)}`, "DELETE", undefined, revision);
        });
        actions.append(remove);
        card.append(actions);
      }
      return card;
    });
    cells.replaceChildren(...cards);
    if (!cards.length) cells.append(node("p", "managed-empty", "No managed cells yet"));
    const healthy = fleet.summary.probes_ok;
    const total = fleet.summary.ues;
    root.querySelector(".managed-flow").dataset.flow = connected && healthy > 0 ? "healthy" : "idle";
    summary.textContent = connected ? `${healthy}/${total} UE probes · ${gnbs.length} gNodeBs · ${job.status}`
      : "Live connection interrupted";
    summary.dataset.state = healthy < total ? "fault" : "healthy";
    incidentList.replaceChildren(...incidents.slice(0, 3).map(incident =>
      node("p", incident.status === "recovered" ? "incident-recovered" : "incident-active",
        incident.status === "recovered"
          ? `${incident.gnb_id}: recovered · all ${incident.impact.total} UE probes healthy`
          : `${incident.gnb_id}: detected · ${incident.impact.affected}/${incident.impact.total} affected · ${incident.finding}`)));
    if (managed && fleet.orders && fleet.orders.length) {
      const latest = fleet.orders[fleet.orders.length - 1];
      if (latest.state === "failed") {
        notice.textContent = `TMF652 order ${latest.id} failed: ${latest.failureReason || "see logs"}`;
      } else if (!busy && (!notice.textContent || notice.textContent.startsWith("TMF652 order"))) {
        notice.textContent = `TMF652 order ${latest.id}: ${latest.state}`;
      }
    }
  }

  async function submitOrders(orders) {
    if (busy || !connected) return;
    busy = true;
    refresh();
    notice.textContent = orders.length === 1 ? "Submitting a TMF652 order…"
      : `Submitting ${orders.length} TMF652 orders…`;
    try {
      let latest;
      for (const body of orders) latest = await api("/api/managed/orders", "POST", body);
      notice.textContent = `TMF652 order ${latest.id}: ${latest.state}`;
      await pollManaged();
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      refresh();
    }
  }

  async function change(path, method, payload, rev) {
    if (busy || !connected) return;
    busy = true;
    refresh();
    notice.textContent = "Applying network change…";
    try {
      const result = await api(path, method, payload, rev);
      if (result.job && result.revision > fleet.revision) {
        fleet = {...fleet, revision: result.revision, job: result.job};
      }
      notice.textContent = "Change submitted. Watching live probes…";
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      refresh();
    }
  }

  if (operator) {
    root.querySelector("#managed-add").addEventListener("submit", event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const base = String(data.get("gnb")).trim();
      const count = Number(data.get("gnbs"));
      const ues = Number(data.get("ues"));
      if (managed) {
        submitOrders(Array.from({length: count}, (_, index) => ({
          action: "add", gnb: count === 1 ? base : `${base}-${index + 1}`, cran: "cran-west", ues,
        })));
      } else {
        change("/api/deployments/expansions/bulk", "POST", {
          gnb_id: base, gnb_count: count, ue_count: ues,
        }, revision);
      }
    });
    root.querySelector("#managed-append").addEventListener("submit", event => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const target = String(data.get("gnb"));
      const ues = Number(data.get("ues"));
      if (managed) submitOrders([{action: "add-ues", gnb: target, ues}]);
      else change(`/api/deployments/expansions/${encodeURIComponent(target)}/ues`, "POST",
        {ue_count: ues}, revision);
    });
  }
  pollManaged();
  setInterval(pollManaged, 2000);
  arenaLive.subscribe((state, online, changed) => {
    if (managed) return;
    const connectionChanged = connected !== online;
    connected = online;
    fleet = state;
    if (connectionChanged || ["gnbs", "job", "incidents", "summary", "revision"].some(key => changed.has(key))) refresh();
  });
})();