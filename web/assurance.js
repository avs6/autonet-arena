(() => {
  const root = document.getElementById("assurance-view");
  if (!root) return;
  const operator = root.dataset.operator === "true";
  root.innerHTML = `<section class="panel assurance-panel" aria-labelledby="assurance-title">
    <div class="managed-heading"><div><small>ASSURANCE &amp; AUTONOMY</small><h2 id="assurance-title">Incidents and actions</h2></div>
      <strong id="assurance-summary" role="status">Loading…</strong></div>
    <div class="assurance-controls" ${operator ? "" : "hidden"}>
      <label>Autonomy
        <select id="assurance-level">
          <option value="3">L3 · human approves</option>
          <option value="4">L4 · certified actions auto-run</option>
        </select>
      </label>
      <label>Chaos fault
        <select id="assurance-fault">
          <option value="gnb-down">gNodeB down</option>
          <option value="fiber-cut">C-RAN fronthaul cut</option>
          <option value="upf-down">UPF down</option>
          <option value="edge-down">Edge down</option>
          <option value="n3-blackhole">N3 blackhole</option>
          <option value="n6-route-lost">N6 route lost</option>
          <option value="return-route-lost">Return route lost</option>
          <option value="n2-sctp-loss">N2 SCTP loss</option>
          <option value="n4-pfcp-loss">N4 PFCP loss</option>
          <option value="n3-mtu-mismatch">N3 MTU mismatch</option>
          <option value="nrf-down">NRF down</option>
          <option value="udr-down">UDR down</option>
          <option value="ausf-down">AUSF down</option>
          <option value="pcf-down">PCF down</option>
          <option value="subscriber-deprovisioned">Subscriber deprovisioned</option>
          <option value="wrong-subscriber-key">Wrong subscriber key</option>
          <option value="tac-not-served">TAC not served</option>
          <option value="upf-cpu-starved">UPF CPU starved</option>
          <option value="ue-pool-exhausted">UE pool exhausted</option>
          <option value="n3-reorder-duplicate">N3 duplicate</option>
          <option value="n3-reorder">N3 reorder</option>
          <option value="registration-storm">Registration storm</option>
        </select>
      </label>
      <button id="assurance-kill" type="button" class="button secondary">Engage kill switch</button>
      <button id="assurance-start" type="button" class="button secondary">Start chaos</button>
      <button id="assurance-stop" type="button" class="button secondary">Stop chaos</button>
    </div>
    <p id="assurance-notice" class="managed-notice" role="status"></p>
    <div id="assurance-incidents" class="assurance-incidents"></div>
  </section>`;
  const summary = root.querySelector("#assurance-summary");
  const notice = root.querySelector("#assurance-notice");
  const list = root.querySelector("#assurance-incidents");
  const level = root.querySelector("#assurance-level");
  const fault = root.querySelector("#assurance-fault");
  const kill = root.querySelector("#assurance-kill");
  let state = null;
  let busy = false;

  async function api(path, method = "GET", body) {
    const headers = method === "GET" ? {} : {"Content-Type": "application/json", "X-ANL4-Console": "1"};
    const response = await fetch(path, {method, headers,
      body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store"});
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
    }
    return data;
  }

  function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = value;
    return element;
  }

  function scorecard(incident) {
    const score = incident.scorecard || {};
    if (!Object.keys(score).length) return "Not scored yet";
    const detect = score.detect_s === null || score.detect_s === undefined ? "—" : `${Number(score.detect_s).toFixed(1)} s`;
    const mttr = score.mttr_s === null || score.mttr_s === undefined ? "—" : `${Number(score.mttr_s).toFixed(1)} s`;
    const rca = score.rca_correct ? "RCA correct" : "RCA unknown";
    return `Detect ${detect} · ${rca} · MTTR ${mttr}`;
  }

  function proposalRow(proposal) {
    const row = node("div", "assurance-proposal");
    row.append(node("span", "", `${proposal.action} · ${proposal.state}`));
    if (proposal.state === "awaiting_approval" && operator) {
      const approve = node("button", "button primary", "Approve");
      approve.type = "button";
      approve.addEventListener("click", () => act(
        `/api/assurance/proposals/${proposal.id}/approve`, {user: "operator"}));
      const decline = node("button", "button secondary", "Decline");
      decline.type = "button";
      decline.addEventListener("click", () => act(
        `/api/assurance/proposals/${proposal.id}/decline`,
        {user: "operator", reason: "declined in console"}));
      row.append(approve, decline);
    }
    return row;
  }

  function incidentCard(incident) {
    const card = node("article", "assurance-card");
    const header = node("header");
    header.append(node("strong", "", incident.scope), node("small", "", incident.status));
    card.append(header);
    card.append(node("p", "assurance-score", scorecard(incident)));
    card.append(node("p", "assurance-meta",
      `${incident.symptoms.length} symptom${incident.symptoms.length === 1 ? "" : "s"} · opened ${new Date(incident.opened_at).toLocaleTimeString()}`));
    const proposals = (state?.proposals || []).filter(item => item.incident_id === incident.id);
    for (const proposal of proposals) card.append(proposalRow(proposal));
    if (operator && incident.status === "open" && String(incident.scope).startsWith("gnb-")) {
      const propose = node("button", "button secondary", "Propose restart gNodeB");
      propose.type = "button";
      propose.addEventListener("click", () => act(
        `/api/assurance/incidents/${incident.id}/proposals`,
        {action: "restart_gnb", params: {target: incident.scope}}));
      card.append(propose);
    }
    if (operator && incident.status === "open" && String(incident.scope).startsWith("cran-")) {
      const propose = node("button", "button secondary", "Propose restore N6 route");
      propose.type = "button";
      propose.addEventListener("click", () => act(
        `/api/assurance/incidents/${incident.id}/proposals`,
        {action: "restore_route", params: {target: incident.scope}}));
      card.append(propose);
    }
    return card;
  }

  function render() {
    if (!state) return;
    const open = state.incidents.filter(incident => incident.status === "open").length;
    const awaiting = state.proposals.filter(proposal => proposal.state === "awaiting_approval").length;
    const chaos = state.chaos || {};
    summary.textContent = `${open} open · ${awaiting} awaiting · chaos ${chaos.running ? "on" : "off"} · ` +
      `L${state.autonomy.default_level}${state.autonomy.kill_switch ? " · KILL" : ""}`;
    summary.dataset.state = awaiting || chaos.running ? "fault" : "healthy";
    level.value = String(state.autonomy.default_level);
    kill.textContent = state.autonomy.kill_switch ? "Release kill switch" : "Engage kill switch";
    root.querySelector("#assurance-start").disabled = busy || chaos.running;
    root.querySelector("#assurance-stop").disabled = busy || !chaos.running;
    list.replaceChildren(...state.incidents.map(incidentCard));
    if (!state.incidents.length) list.append(node("p", "managed-empty", "No incidents yet"));
  }

  async function poll() {
    try {
      state = await api("/api/assurance/state");
      render();
    } catch (error) {
      summary.textContent = error.message;
    }
  }

  async function act(path, body) {
    if (busy) return;
    busy = true;
    notice.textContent = "Applying…";
    try {
      await api(path, "POST", body);
      await poll();
      notice.textContent = "";
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
      render();
    }
  }

  if (operator) {
    level.addEventListener("change", async () => {
      try {
        await api("/api/assurance/autonomy", "PUT", {default_level: Number(level.value)});
        await poll();
      } catch (error) {
        notice.textContent = error.message;
      }
    });
    kill.addEventListener("click", () => {
      const engage = !state?.autonomy.kill_switch;
      act("/api/assurance/kill-switch", {engage});
    });
    root.querySelector("#assurance-start").addEventListener("click", () => act(
      "/api/assurance/chaos/start",
      {seed: 42, mean_interval_s: 2, ttl_s: 20, max_concurrent: 2,
       faults: [fault.value]}));
    root.querySelector("#assurance-stop").addEventListener("click", () =>
      act("/api/assurance/chaos/stop", {}));
  }
  poll();
  setInterval(poll, 2000);
})();