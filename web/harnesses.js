(() => {
  const root = document.getElementById("harness-view");
  if (!root) return;
  const operator = root.dataset.operator === "true";
  root.innerHTML = `<section class="panel harness-panel" aria-labelledby="harness-title">
    <div class="managed-heading"><div><small>HARNESS REGISTRY</small><h2 id="harness-title">Harnesses and A/B replay</h2></div>
      <strong id="harness-summary" role="status">Loading…</strong></div>
    <div id="harness-list" class="harness-list"></div>
    <div class="harness-actions" ${operator ? "" : "hidden"}>
      <label>Incident ID <input id="harness-incident" placeholder="incident-id" autocomplete="off"></label>
      <button id="harness-replay" type="button" class="button primary">Replay with selected</button>
      <button id="harness-conformance" type="button" class="button secondary">Run conformance</button>
    </div>
    <p id="harness-notice" class="managed-notice" role="status"></p>
    <div id="harness-results" class="harness-results"></div>
  </section>`;
  const list = root.querySelector("#harness-list");
  const notice = root.querySelector("#harness-notice");
  const results = root.querySelector("#harness-results");
  const summary = root.querySelector("#harness-summary");
  const incident = root.querySelector("#harness-incident");
  let busy = false;

  async function api(path, method = "GET", body) {
    const headers = method === "GET" ? {} : {"Content-Type": "application/json", "X-ANL4-Console": "1"};
    const response = await fetch(path, {method, headers,
      body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store"});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
    return data;
  }

  function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = value;
    return element;
  }

  function selected() {
    return [...list.querySelectorAll("input[data-harness]:checked")].map(input => input.dataset.harness);
  }

  function renderList(harnesses) {
    list.replaceChildren(...harnesses.map(harness => {
      const row = node("label", "harness-row");
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.dataset.harness = harness.name;
      checkbox.checked = harness.enabled !== false;
      const name = node("strong", "", harness.name);
      const meta = node("small", "", `${harness.kind}${harness.owner ? ` · ${harness.owner}` : ""} · ${harness.description || ""}`);
      row.append(checkbox, name, meta);
      return row;
    }));
    summary.textContent = `${harnesses.length} harness${harnesses.length === 1 ? "" : "es"}`;
  }

  async function load() {
    try {
      renderList(await api("/api/harnesses"));
      if (!incident.value) {
        const incidents = await api("/api/assurance/incidents");
        if (incidents.length) incident.value = incidents[0].id;
      }
    } catch (error) {
      summary.textContent = error.message;
    }
  }

  async function conformance() {
    if (busy) return;
    busy = true;
    notice.textContent = "Running conformance…";
    try {
      const reports = [];
      for (const name of selected()) {
        try {
          reports.push(await api(`/api/harnesses/${encodeURIComponent(name)}/conformance`, "POST", {}));
        } catch (error) {
          reports.push({adapter: name, passed: false, cases: [{name: "request", errors: [error.message]}]});
        }
      }
      results.replaceChildren(...reports.map(report => {
        const box = node("div", "harness-report");
        box.append(node("strong", report.passed ? "pass" : "fail",
          `${report.adapter}: ${report.passed ? "PASS" : "FAIL"}`));
        for (const item of report.cases || []) {
          box.append(node("small", item.passed ? "harness-ok" : "harness-bad",
            `${item.name}: ${item.passed ? "pass" : (item.errors || []).join("; ")}`));
        }
        return box;
      }));
      notice.textContent = "";
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
    }
  }

  async function replay() {
    if (busy) return;
    busy = true;
    notice.textContent = "Replaying…";
    try {
      const report = await api("/api/harness/replay", "POST",
        {incident_id: incident.value.trim(), harnesses: selected()});
      const table = node("table", "harness-table");
      const header = node("tr");
      for (const label of ["Harness", "Status", "Findings", "Proposals", "Latency"]) {
        header.append(node("th", "", label));
      }
      table.append(header);
      for (const result of report.results) {
        const row = node("tr");
        row.append(node("td", "", result.harness), node("td", "", result.status),
          node("td", "", String(result.findings.length)),
          node("td", "", result.proposals.map(item => item.action).join(", ") || "—"),
          node("td", "", `${result.latency_ms} ms`));
        table.append(row);
      }
      const comparison = node("p", "harness-compare",
        `Agreement: ${report.comparison.agreement ? "yes" : "no"} · statuses: ${report.comparison.statuses.join(", ")}`);
      results.replaceChildren(comparison, table);
      notice.textContent = "";
    } catch (error) {
      notice.textContent = error.message;
    } finally {
      busy = false;
    }
  }

  if (operator) {
    root.querySelector("#harness-conformance").addEventListener("click", conformance);
    root.querySelector("#harness-replay").addEventListener("click", replay);
  }
  load();
})();