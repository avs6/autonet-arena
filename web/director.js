/* Director console for the expo show app. */
(() => {
  const el = (id) => document.getElementById(id);
  const state = { show: null, storylines: [], recordings: [] };

  async function json(url, options = {}) {
    const response = await fetch(url, {
      headers: { "Content-Type": "application/json", "X-ANL4-Console": "1" },
      ...options,
    });
    if (!response.ok) {
      let detail = `${response.status}`;
      try {
        const body = await response.json();
        detail = body.detail || detail;
      } catch (error) { /* keep the status */ }
      throw new Error(detail);
    }
    return response.json();
  }

  function hint(text, error = false) {
    const node = el("hint");
    node.textContent = text;
    node.style.color = error ? "var(--red)" : "";
  }

  async function loadCatalog() {
    const [catalog, recordings] = await Promise.all([
      json("/api/show/storylines"),
      json("/api/show/recordings"),
    ]);
    state.storylines = catalog.storylines || [];
    state.recordings = recordings || [];
    const story = el("storyline");
    story.innerHTML = "";
    for (const item of state.storylines) {
      const option = document.createElement("option");
      option.value = item.id;
      option.textContent = `${item.title} · ${Math.round(item.duration_s)}s`;
      story.appendChild(option);
    }
    const recording = el("recording");
    recording.innerHTML = "";
    for (const item of state.recordings) {
      const option = document.createElement("option");
      option.value = item.run_id;
      const when = item.started_at ? new Date(item.started_at).toLocaleString() : item.run_id;
      option.textContent = `${item.title || item.storyline} · ${when}`;
      recording.appendChild(option);
    }
    if (state.recordings.length === 0) {
      const option = document.createElement("option");
      option.textContent = "No recording yet";
      option.disabled = true;
      recording.appendChild(option);
    }
  }

  function renderSteps(show) {
    const list = el("steps");
    list.innerHTML = "";
    const steps = (show.storyline && show.storyline.steps) || [];
    steps.forEach((step, index) => {
      const item = document.createElement("li");
      const current = show.step === index && show.status !== "idle";
      item.className = index < show.step ? "done" : current ? "current" : "";
      const tick = document.createElement("span");
      tick.className = "tick";
      tick.textContent = index < show.step ? "✓" : current ? "•" : "";
      const body = document.createElement("div");
      const title = document.createElement("b");
      title.textContent = `${index + 1}. ${step.title}`;
      const detail = document.createElement("small");
      detail.textContent = `${step.action} · ${step.detail}`;
      body.append(title, detail);
      item.append(tick, body);
      list.appendChild(item);
    });
  }

  function renderCards(container, items, empty, factory) {
    container.innerHTML = "";
    if (!items || items.length === 0) {
      container.innerHTML = `<p class="empty">${empty}</p>`;
      return;
    }
    for (const item of items) container.appendChild(factory(item));
  }

  function card(html) {
    const node = document.createElement("div");
    node.className = "card";
    node.innerHTML = html;
    return node;
  }

  function render(show) {
    state.show = show;
    const storyline = show.storyline;
    el("scene-title").textContent = storyline ? storyline.title : "No scene running";
    el("scene-sub").textContent = storyline
      ? storyline.summary
      : "Pick a storyline and start the wall.";
    const lab = show.lab || {};
    el("lab-health").textContent = lab.ues ? `${lab.probes_ok}/${lab.ues}` : "–";
    const badge = el("mode-badge");
    const replay = String(show.mode || "").startsWith("replay");
    badge.textContent = show.status ? show.status.toUpperCase() : "IDLE";
    badge.className = `mode ${replay ? "replay" : show.status === "playing" ? "live" : ""}`;
    el("stat-step").textContent = show.step >= 0 ? show.step + 1 : "–";
    el("stat-elapsed").textContent = `${Math.round(show.elapsed || 0)}s`;
    el("stat-incidents").textContent = (show.incidents || []).length;
    el("stat-scorecards").textContent = (show.scorecards || []).length;

    renderSteps(show);
    renderCards(el("incidents"), show.incidents, "None.", (incident) =>
      card(`<div class="row"><span class="scope">${incident.scope}</span>` +
        `<span class="state ${incident.status}">${incident.status}</span></div>` +
        `<div class="score"><span>${incident.symptoms} symptoms</span></div>`));
    renderCards(el("proposals"), show.proposals, "None.", (proposal) =>
      card(`<div class="row"><span class="scope">${proposal.action}</span>` +
        `<span class="state ${proposal.state}">${proposal.state.replace(/_/g, " ")}</span></div>` +
        `<div class="score"><span>${proposal.target || ""}</span>` +
        (proposal.approved_by ? `<span>by <b>${proposal.approved_by}</b></span>` : "") + `</div>`));
    renderCards(el("scorecards"), show.scorecards, "None.", (score) =>
      card(`<div class="row"><span class="scope">${score.scope}</span>` +
        `<span class="state ${score.rca_correct ? "closed" : "failed"}">${score.rca_correct ? "RCA" : "miss"}</span></div>` +
        `<div class="score"><span>detect <b>${score.detect_s == null ? "–" : score.detect_s.toFixed(1) + "s"}</b></span>` +
        `<span>MTTR <b>${score.mttr_s == null ? "–" : score.mttr_s.toFixed(1) + "s"}</b></span></div>`));

    const log = el("log");
    log.innerHTML = "";
    for (const message of show.messages || []) {
      const line = document.createElement("div");
      line.textContent = `${(message.at || "").slice(11, 19)}  ${message.text}`;
      if (/failed/i.test(message.text)) line.className = "err";
      log.appendChild(line);
    }
    log.scrollTop = log.scrollHeight;
  }

  async function poll() {
    try {
      const show = await json("/api/show/state");
      render(show);
    } catch (error) {
      hint(`Cannot reach the show service: ${error.message}`, true);
    }
  }

  async function start() {
    const mode = el("mode").value;
    const payload = {
      storyline: el("storyline").value,
      mode,
      rate: Number(el("rate").value),
      loop: el("loop").checked,
    };
    if (mode === "replay") {
      const recording = el("recording").value;
      if (!recording || el("recording").selectedOptions[0]?.disabled) {
        hint("No recording to replay yet. Run a live scene first.", true);
        return;
      }
      payload.recording_id = recording;
    }
    try {
      hint(mode === "replay" ? "Replaying…" : "Starting the lab scene…");
      render(await json("/api/show/start", { method: "POST", body: JSON.stringify(payload) }));
      hint(mode === "replay"
        ? "Replay running. The wall looks the same without Docker."
        : "Live scene running. The first fault can take a few seconds.");
    } catch (error) {
      hint(`Start failed: ${error.message}`, true);
    }
  }

  async function post(url, label) {
    try {
      render(await json(url, { method: "POST" }));
      hint(label);
    } catch (error) {
      hint(`${label} failed: ${error.message}`, true);
    }
  }

  function syncMode() {
    const replay = el("mode").value === "replay";
    el("recording-row").hidden = !replay;
    el("loop").disabled = replay;
  }

  el("start").addEventListener("click", start);
  el("stop").addEventListener("click", () => post("/api/show/stop", "Stopped."));
  el("skip").addEventListener("click", () => post("/api/show/skip", "Skipped to the next step."));
  el("mode").addEventListener("change", syncMode);
  el("rate").addEventListener("input", () => {
    el("rate-label").textContent = `${el("rate").value}×`;
  });

  loadCatalog().then(poll).catch((error) => hint(`Catalog failed: ${error.message}`, true));
  setInterval(poll, 1000);
})();