(() => {
  const tokenInput = document.getElementById("partner-token");
  const who = document.getElementById("partner-who");
  const harnesses = document.getElementById("partner-harnesses");
  const runs = document.getElementById("partner-runs");
  const notice = document.getElementById("partner-notice");
  const conformanceResults = document.getElementById("partner-conformance-results");
  const replayResults = document.getElementById("partner-replay-results");
  const incident = document.getElementById("partner-incident");
  const harnessSelect = document.getElementById("partner-harness");
  let token = localStorage.getItem("arenaPartnerToken") || "";
  tokenInput.value = token;

  function node(tag, className, value) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (value !== undefined) element.textContent = value;
    return element;
  }

  async function api(path, method = "GET", body) {
    const headers = {Authorization: `Bearer ${token}`};
    if (method !== "GET") headers["Content-Type"] = "application/json";
    const response = await fetch(path, {method, headers,
      body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store"});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
    return data;
  }

  function table(rows, columns) {
    const element = node("table", "partner-table");
    const header = node("tr");
    for (const column of columns) header.append(node("th", "", column.label));
    element.append(header);
    for (const row of rows) {
      const line = node("tr");
      for (const column of columns) line.append(node("td", "", column.value(row)));
      element.append(line);
    }
    return element;
  }

  async function load() {
    token = tokenInput.value.trim();
    localStorage.setItem("arenaPartnerToken", token);
    try {
      const me = await api("/api/auth/whoami");
      who.textContent = `${me.name} · ${me.role}${me.partner_id ? ` · ${me.partner_id}` : ""}`;
      const available = await api("/api/partner/harnesses");
      harnesses.replaceChildren(...available.map(entry => {
        const row = node("div", "partner-harness");
        row.append(node("strong", "", entry.name), node("small", "", `${entry.kind} · ${entry.description || ""}`));
        const button = node("button", "button secondary", "Conformance");
        button.type = "button";
        button.addEventListener("click", () => conformance(entry.name));
        row.append(button);
        return row;
      }));
      harnessSelect.replaceChildren(...available.map(entry => new Option(entry.name, entry.name)));
      await loadRuns();
      notice.textContent = "";
    } catch (error) {
      who.textContent = error.message;
    }
  }

  async function loadRuns() {
    const entries = await api("/api/partner/runs");
    runs.replaceChildren(entries.length ? table(entries, [
      {label: "Harness", value: entry => entry.harness},
      {label: "Incident", value: entry => entry.incident_id},
      {label: "Status", value: entry => entry.status},
      {label: "Latency", value: entry => `${entry.latency_ms} ms`},
      {label: "Created", value: entry => new Date(entry.created_at).toLocaleString()},
    ]) : node("p", "managed-empty", "No runs yet"));
  }

  async function conformance(name) {
    notice.textContent = `Running conformance for ${name}…`;
    try {
      const response = await fetch(`/api/harnesses/${encodeURIComponent(name)}/conformance`, {method: "POST"});
      const report = await response.json();
      if (!response.ok) throw new Error(typeof report.detail === "string" ? report.detail : "Conformance failed");
      const box = node("div", "partner-result");
      box.append(node("strong", "", `${name}: ${report.passed ? "PASS" : "FAIL"}`));
      for (const item of report.cases || []) {
        box.append(node("small", "", `${item.name}: ${item.passed ? "pass" : (item.errors || []).join("; ")}`));
      }
      conformanceResults.replaceChildren(box);
      notice.textContent = "";
    } catch (error) {
      notice.textContent = error.message;
    }
  }

  async function replay() {
    notice.textContent = "Replaying…";
    try {
      const report = await api("/api/partner/replay", "POST",
        {incident_id: incident.value.trim(), harnesses: [harnessSelect.value]});
      replayResults.replaceChildren(...report.results.map(result => {
        const box = node("div", "partner-result");
        box.append(node("strong", "", `${result.harness}: ${result.status}`));
        box.append(node("small", "", result.summary || "No summary"));
        box.append(node("small", "", result.proposals.map(item => item.action).join(", ") || "No proposals"));
        return box;
      }));
      await loadRuns();
      notice.textContent = "";
    } catch (error) {
      notice.textContent = error.message;
    }
  }

  document.getElementById("partner-load").addEventListener("click", load);
  document.getElementById("partner-replay").addEventListener("click", replay);
  tokenInput.addEventListener("keydown", event => {
    if (event.key === "Enter") load();
  });
  if (token) load();
})();