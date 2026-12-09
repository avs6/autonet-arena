const incidentExtras = (() => {
  const fleet = document.getElementById("fleet-view");
  const controls = document.getElementById("incident-controls");
  fleet.innerHTML = '<section class="fleet-panel" aria-label="Subscriber impact"><div><h2>Subscriber impact</h2><strong id="fleet-count">Awaiting probes</strong></div><ul id="fleet-list"></ul></section>';
  controls.innerHTML = `<div class="incident-extras">
    <section class="extras-panel" aria-labelledby="score-title">
      <div class="extras-heading"><h2 id="score-title">Incident scorecard</h2><div id="report-links" hidden>
        <a href="/api/incident/export?format=brief">Download brief</a>
        <a href="/api/incident/export?format=json">Evidence JSON</a>
      </div></div>
      <dl class="score-values">
        <div><dt>Detect</dt><dd id="score-detect">—</dd></div>
        <div><dt>Diagnose</dt><dd id="score-diagnose">—</dd></div>
        <div><dt>Approval wait</dt><dd id="score-approval">—</dd></div>
        <div><dt>Verified recovery</dt><dd id="score-recover">—</dd></div>
      </dl>
    </section>
    <section class="extras-panel repair-panel" aria-labelledby="repair-title" hidden>
      <div class="extras-heading"><h2 id="repair-title">N6 repair preview</h2><span id="repair-status"></span></div>
      <p>Restore <strong id="repair-prefix"></strong> via <strong id="repair-hop"></strong> on the UPF.</p>
      <p id="repair-note"></p>
      <div id="repair-actions"><button type="button" id="approve-repair">Approve N6 repair</button>
        <button type="button" id="decline-repair">Decline</button></div>
      <p id="repair-message" role="status" hidden></p>
    </section>
  </div>`;
  const element = (id) => document.getElementById(id);
  let current;
  let lastFleet;
  let busy = false;
  let error = "";
  let settledId;

  function renderFleet(observation) {
    const impact = observation?.impact;
    const subscribers = observation?.subscribers || [];
    const signature = JSON.stringify(subscribers.map(({ subscriber, probe, session }) => [
      subscriber, probe.status, session.session_active, session.registered,
    ]));
    if (lastFleet === signature) return;
    lastFleet = signature;
    element("fleet-count").textContent = impact
      ? impact.affected + " of " + impact.total + " affected" + (impact.unknown ? " · " + impact.unknown + " unknown" : "")
      : "Awaiting probes";
    element("fleet-count").dataset.state = !impact || impact.unknown ? "pending" : impact.affected ? "fault" : "healthy";
    element("fleet-list").replaceChildren(...subscribers.map(({ subscriber, probe, session }) => {
      const item = document.createElement("li");
      const name = document.createElement("strong");
      const detail = document.createElement("small");
      name.textContent = subscriber;
      item.dataset.state = probe.status === "healthy" ? "healthy" : probe.status === "unavailable" ? "pending" : "fault";
      detail.textContent = probe.status === "healthy" ? "HTTP " + probe.http_status
        : probe.status === "missing_tunnel" ? session.registered ? "Registered · no PDU" : "No UE tunnel"
        : probe.status === "unavailable" ? "Probe unavailable" : "HTTP unavailable";
      item.append(name, detail);
      return item;
    }));
  }

  function render(state) {
    renderFleet(state.error ? null : state.observation);
    element("report-links").hidden = !state.incident;
    for (const key of ["detect", "diagnose", "approval", "recover"]) {
      const seconds = state.scorecard?.[key];
      element("score-" + key).textContent = seconds == null ? "—" : seconds.toFixed(1) + " s";
    }
    const repair = state.incident?.repair;
    if (current?.id !== repair?.id) error = "";
    current = repair;
    controls.querySelector(".repair-panel").hidden = !repair;
    if (!repair) return;
    element("repair-prefix").textContent = repair.prefix;
    element("repair-hop").textContent = repair.next_hop;
    element("repair-status").textContent = repair.status;
    element("repair-note").textContent = {
      "awaiting approval": "The live route is missing. Approval applies only to this lab route.",
      applying: "Checking live preconditions before changing the route.",
      applied: "Route restored. Waiting for two passing rounds across the subscriber fleet.",
      verified: "Route restored and recovery verified from all subscribers.",
      declined: "The operator declined this change.",
      stale: "The live conditions changed before execution.",
      failed: "The executor could not restore the route.",
      "verification failed": "The route was applied, but subscriber recovery could not be confirmed.",
      expired: "The incident changed before this proposal was used.",
    }[repair.status] || "";
    element("repair-actions").hidden = repair.status !== "awaiting approval";
    for (const id of ["approve-repair", "decline-repair"]) element(id).disabled = busy || settledId === repair.id;
    element("repair-message").textContent = error;
    element("repair-message").hidden = !error;
  }

  async function decide(decision) {
    if (!current || busy || current.status !== "awaiting approval") return;
    const proposalId = current.id;
    busy = true;
    for (const id of ["approve-repair", "decline-repair"]) element(id).disabled = true;
    try {
      await request("/api/repair", "POST", { proposal_id: proposalId, decision });
      settledId = proposalId;
      error = "";
    } catch (failed) {
      error = failed.message;
      element("repair-message").textContent = error;
      element("repair-message").hidden = false;
    } finally {
      busy = false;
    }
  }

  element("approve-repair").addEventListener("click", () => decide("approve"));
  element("decline-repair").addEventListener("click", () => decide("decline"));
  return { render };
})();
