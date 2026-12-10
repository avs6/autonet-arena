const incidentExtras = (() => {
  const controls = document.getElementById("incident-controls");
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
  let busy = false;
  let error = "";
  let settledId;

  function render(state) {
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
