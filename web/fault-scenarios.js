(() => {
  const root = document.getElementById("fault-library");
  if (!root) return;
  root.innerHTML = `
    <h2 id="fault-library-title">Fault scenarios</h2>
    <p class="action-state">These scenarios target the separate managed core on this laptop.</p>
    <ul id="scenario-health" class="scenario-health" aria-label="Managed UE probes"></ul>
    <div class="profile-controls">
      <label>Group <select id="scenario-group"><option value="">All groups</option></select></label>
      <label>Scenario <select id="scenario-choice"></select></label>
      <label>C-RAN scope <select id="scenario-site"><option value="">From scenario</option></select></label>
      <label>Seed <input id="scenario-seed" type="number" min="0" max="2147483647" value="42" required></label>
      <button type="button" class="button primary" id="scenario-run" disabled>Run scenario</button>
      <button type="button" class="button secondary" id="scenario-deploy">Deploy managed lab</button>
    </div>
    <details><summary>Scenario editor</summary>
      <label for="scenario-yaml">Scenario YAML</label>
      <textarea id="scenario-yaml" spellcheck="false"></textarea>
      <div class="profile-controls">
        <button type="button" class="button secondary" id="scenario-new">New</button>
        <button type="button" class="button secondary" id="scenario-copy">Duplicate</button>
        <button type="button" class="button secondary" id="scenario-save">Save YAML</button>
      </div>
      <p id="scenario-operations" class="action-state"></p>
    </details>
    <p id="scenario-command-error" data-error="true" role="alert"></p>
    <p id="scenario-message" class="action-state" role="status"></p>
    <p id="scenario-score" role="status"></p>
    <ol id="scenario-events" aria-label="Scenario timeline"></ol>`;

  const base = "/api/fault-scenarios";
  const element = id => root.querySelector(`#scenario-${id}`);
  let scenarios = [];
  let pending = false;
  let healthy = false;
  let running = false;

  async function request(path = "", method = "GET", data) {
    const response = await fetch(base + path, {
      method, cache: "no-store",
      headers: method === "GET" ? {} : {"X-ANL4-Console": "1", "Content-Type": "application/json"},
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Request failed");
    return result;
  }

  function item(value) {
    const li = document.createElement("li");
    li.textContent = value;
    return li;
  }

  function editor() {
    const selected = scenarios.find(scenario => scenario.id === element("choice").value);
    element("yaml").value = selected?.yaml_text || "";
  }

  function choices(selected) {
    const group = element("group").value;
    const filtered = scenarios.filter(scenario => !group || scenario.group === group);
    element("choice").replaceChildren(...filtered.map(s => new Option(s.title, s.id)));
    if (filtered.some(scenario => scenario.id === selected)) element("choice").value = selected;
    editor();
  }

  async function load(selected) {
    const data = await request();
    scenarios = data.scenarios;
    const groups = [...new Set(scenarios.map(scenario => scenario.group))].sort();
    element("group").replaceChildren(new Option("All groups", ""), ...groups.map(group => new Option(group, group)));
    element("site").replaceChildren(new Option("From scenario", ""), ...data.sites.map(site => new Option(site, site)));
    element("operations").textContent = `Fault types: ${Object.keys(data.operations).join(", ")}. Use random as the target for seeded selection.`;
    choices(selected);
  }

  function syncControls() {
    element("run").disabled = pending || running || !healthy;
    element("deploy").disabled = pending || running;
  }

  async function refresh() {
    try {
      const [status, probes] = await Promise.all([request("/status"), request("/health")]);
      healthy = probes.healthy === probes.total;
      running = ["deploying", "running"].includes(status.status);
      element("health").replaceChildren(...probes.cells.map(cell => {
        const li = item(`${cell.site} / ${cell.id} · ${cell.healthy}/${cell.expected} probes OK`);
        li.dataset.healthy = String(cell.healthy === cell.expected);
        return li;
      }));
      if (status.status !== "idle") {
        element("message").textContent = status.error || `${status.description} · ${status.status}`;
        element("message").dataset.error = String(status.status === "failed");
      }
      element("events").replaceChildren(...status.events.map(event =>
        item([`${new Date(event.at).toLocaleTimeString()} · ${event.event}`, event.fault,
              event.target || event.cell, event.evidence].filter(Boolean).join(" · "))));
      const result = status.result;
      element("score").textContent = result?.expected_cells
        ? `${result.passed ? "Passed" : "Needs review"} · Detected ${result.detected_cells.length}/${result.expected_cells.length} expected cells · ${result.false_positives.length} unexpected impacts · ${result.recovered_ues} UEs recovered`
        : result?.evidence ? `Passed · ${result.evidence} · ${result.recovered_ues} UEs recovered` : "";
    } catch (error) {
      healthy = false;
      element("message").textContent = error.message;
    } finally {
      syncControls();
    }
  }

  function action(run) {
    return async () => {
      if (pending) return;
      pending = true;
      element("command-error").textContent = "";
      syncControls();
      try { await run(); }
      catch (error) {
        element("command-error").textContent = error.message;
      } finally {
        pending = false;
        syncControls();
      }
    };
  }

  element("group").addEventListener("change", () => choices());
  element("choice").addEventListener("change", editor);
  element("new").addEventListener("click", () => {
    element("yaml").value = "id: custom-scenario\ntitle: Custom scenario\ngroup: Transport\nfaults:\n  - fault: fiber-cut\n    target: random\n";
  });
  element("copy").addEventListener("click", () => {
    const id = element("choice").value;
    editor();
    element("yaml").value = element("yaml").value.replace(/^id: .+$/m, `id: ${id}-copy`);
  });
  element("save").addEventListener("click", action(async () => {
    const result = await request("", "POST", {yaml_text: element("yaml").value});
    await load(result.id);
    element("message").textContent = `Saved ${result.id}.`;
  }));
  element("deploy").addEventListener("click", action(async () => {
    await request("/deploy", "POST");
    await refresh();
  }));
  element("run").addEventListener("click", action(async () => {
    const seed = element("seed");
    if (!seed.reportValidity()) return;
    await request("/run", "POST", {id: element("choice").value, seed: seed.valueAsNumber,
      site: element("site").value || null});
    await refresh();
  }));
  load().catch(error => { element("message").textContent = error.message; });
  async function poll() {
    await refresh();
    setTimeout(poll, 2200);
  }
  poll();
})();
