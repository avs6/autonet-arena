/* Audience wall for the AutoNet Arena expo show. Polls the director state. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const W = 1000;
  const H = 600;
  const view = { show: null, map: null, bounds: null };

  const el = (id) => document.getElementById(id);
  const svg = (name, attrs = {}) => {
    const node = document.createElementNS(NS, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  };

  function bounds(crans) {
    if (!crans || crans.length === 0) {
      return { lonMin: -125, lonMax: -66, latMin: 24, latMax: 50 };
    }
    let lonMin = Infinity, lonMax = -Infinity, latMin = Infinity, latMax = -Infinity;
    for (const cran of crans) {
      lonMin = Math.min(lonMin, cran.lon);
      lonMax = Math.max(lonMax, cran.lon);
      latMin = Math.min(latMin, cran.lat);
      latMax = Math.max(latMax, cran.lat);
    }
    const padLon = Math.max(0.9, (lonMax - lonMin) * 0.55);
    const padLat = Math.max(0.7, (latMax - latMin) * 0.75);
    return {
      lonMin: lonMin - padLon, lonMax: lonMax + padLon,
      latMin: latMin - padLat, latMax: latMax + padLat,
    };
  }

  function project(lon, lat, box) {
    const x = 90 + ((lon - box.lonMin) / (box.lonMax - box.lonMin)) * (W - 180);
    const y = 80 + ((box.latMax - lat) / (box.latMax - box.latMin)) * (H - 170);
    return [x, y];
  }

  function drawGrid() {
    const grid = el("grid");
    grid.innerHTML = "";
    for (let x = 40; x < W; x += 60) {
      grid.appendChild(svg("line", { x1: x, y1: 20, x2: x, y2: H - 20, class: "grid-line" }));
    }
    for (let y = 40; y < H; y += 60) {
      grid.appendChild(svg("line", { x1: 20, y1: y, x2: W - 20, y2: y, class: "grid-line" }));
    }
  }

  function drawScene() {
    const map = view.map;
    const nodes = el("nodes");
    const labels = el("labels");
    const links = el("links");
    nodes.innerHTML = "";
    labels.innerHTML = "";
    links.innerHTML = "";
    if (!map) return;

    const managed = new Map();
    for (const entity of map.entities || []) {
      if (entity.source === "managed") managed.set(entity.id, entity);
    }
    const crans = (map.managed_crans || []).filter((cran) => managed.has(cran.id));
    if (crans.length === 0) return;
    const box = bounds(crans);
    view.bounds = box;
    const many = crans.length > 12;
    const faulted = faultSet();
    const labGnbs = (view.show && view.show.lab && view.show.lab.gnbs) || {};

    const caption = svg("text", { x: 42, y: 46, class: "cran-label" });
    caption.textContent = many ? `${crans.length} C-RANS` : "MANAGED LAB";
    labels.appendChild(caption);

    const core = [W / 2, H - 104];
    const placements = new Map();
    crans.forEach((cran, index) => {
      let point;
      if (many) {
        point = project(cran.lon, cran.lat, box);
      } else if (crans.length === 1) {
        point = [W / 2, 250];
      } else {
        point = [180 + (index * (W - 360)) / (crans.length - 1), 220 + (index % 2) * 62];
      }
      placements.set(cran.id, point);
    });

    if (!many) {
      nodes.appendChild(svg("rect", { x: core[0] - 86, y: core[1] - 34, width: 172, height: 68,
        rx: 14, fill: "#0c1526", stroke: "#4de2ff", "stroke-width": 1.5, opacity: 0.95 }));
      const coreLabel = svg("text", { x: core[0], y: core[1] - 4, "text-anchor": "middle",
        fill: "#4de2ff", "font-size": 15, "font-weight": 700, "letter-spacing": "0.18em" });
      coreLabel.textContent = "5G CORE";
      labels.appendChild(coreLabel);
      const coreSub = svg("text", { x: core[0], y: core[1] + 18, "text-anchor": "middle",
        class: "cran-sub" });
      coreSub.textContent = "AMF · SMF · UPF · NRF";
      labels.appendChild(coreSub);
    }

    for (const cran of crans) {
      const [cx, cy] = placements.get(cran.id);
      if (!many) {
        const targetX = core[0] + (cx - core[0]) * 0.12;
        links.appendChild(svg("line", { x1: cx, y1: cy + 20, x2: targetX, y2: core[1] - 38,
          class: "link" }));
      }
    }

    const gnbs = [...managed.values()].filter((entity) => entity.kind === "gnb");
    const byParent = new Map();
    for (const gnb of gnbs) {
      if (!byParent.has(gnb.cran)) byParent.set(gnb.cran, []);
      byParent.get(gnb.cran).push(gnb);
    }

    for (const cran of crans) {
      const [cx, cy] = placements.get(cran.id);
      const children = byParent.get(cran.id) || [];
      let expected = cran.expected || 0;
      let healthy = cran.healthy || 0;
      if (children.length) {
        const live = children.map((gnb) => labGnbs[gnb.id]).filter(Boolean);
        expected = live.length === children.length
          ? live.reduce((sum, item) => sum + (item.expected || 0), 0)
          : children.reduce((sum, gnb) => sum + (gnb.expected || 0), 0);
        healthy = live.length === children.length
          ? live.reduce((sum, item) => sum + (item.healthy || 0), 0)
          : children.reduce((sum, gnb) => sum + (gnb.healthy || 0), 0);
      }
      const bad = faulted.has(cran.id) || (expected > 0 && healthy < expected);
      const color = bad ? "#ff5470" : expected > 0 ? "#3ddc97" : "#ffb454";

      if (bad) {
        nodes.appendChild(svg("circle", { cx, cy, r: 46, fill: "url(#glow-fault)" }));
        nodes.appendChild(svg("circle", { cx, cy, r: 26, class: "halo" }));
      } else {
        nodes.appendChild(svg("circle", { cx, cy, r: 40, fill: "url(#glow)", opacity: "0.5" }));
      }
      nodes.appendChild(svg("circle", { cx, cy, r: 16, fill: "#0c1526", stroke: color,
        "stroke-width": 3, class: "cran-core" }));
      nodes.appendChild(svg("text", { x: cx, y: cy + 4, "text-anchor": "middle",
        fill: color, "font-size": 11, "font-weight": 700 }))
        .textContent = `${healthy}/${expected}`;

      const label = svg("text", { x: cx, y: cy - 30, "text-anchor": "middle", class: "cran-label" });
      label.textContent = String(cran.id || "").toUpperCase();
      labels.appendChild(label);

      if (many) continue;
      children.forEach((gnb, index) => {
        const span = children.length === 1 ? 0.5 : index / (children.length - 1);
        const angle = Math.PI * (0.25 + 0.5 * span);
        const gx = cx + Math.cos(angle) * 86;
        const gy = cy + Math.sin(angle) * 62;
        const isBad = faulted.has(gnb.id) || gnb.status === "fault" ||
          (labGnbs[gnb.id] && labGnbs[gnb.id].healthy < labGnbs[gnb.id].expected);
        links.appendChild(svg("line", { x1: cx, y1: cy + 12, x2: gx, y2: gy, class: "link" }));
        nodes.appendChild(svg("circle", { cx: gx, cy: gy, r: 5,
          fill: isBad ? "#ff5470" : "#3ddc97", class: isBad ? "gnb fault" : "gnb" }));
        if (isBad) {
          nodes.appendChild(svg("circle", { cx: gx, cy: gy, r: 13, class: "halo" }));
        }
        const short = (gnb.name || gnb.id).replace(/^gNodeB\s+/i, "").replace(/\s*gNodeB$/i, "").replace(/^gnb-/, "");
        const glabel = svg("text", { x: gx, y: gy + 17, "text-anchor": "middle", class: "cran-sub" });
        glabel.textContent = short;
        labels.appendChild(glabel);
      });
    }
  }

  function faultSet() {
    const ids = new Set();
    const show = view.show;
    if (!show) return ids;
    for (const incident of show.incidents || []) {
      if (incident.status !== "open") continue;
      for (const id of incident.scope_ids || []) ids.add(id);
      if (incident.scope) ids.add(incident.scope);
    }
    return ids;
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
      title.textContent = step.title;
      const detail = document.createElement("small");
      detail.textContent = step.detail;
      body.append(title, detail);
      item.append(tick, body);
      list.appendChild(item);
    });
  }

  function renderIncidents(show) {
    const box = el("incidents");
    box.innerHTML = "";
    const incidents = show.incidents || [];
    if (incidents.length === 0) {
      box.innerHTML = '<p class="empty">No incident yet.</p>';
      return;
    }
    for (const incident of incidents) {
      const card = document.createElement("div");
      card.className = "card";
      const row = document.createElement("div");
      row.className = "row";
      const scope = document.createElement("span");
      scope.className = "scope";
      scope.textContent = incident.scope;
      const state = document.createElement("span");
      state.className = `state ${incident.status}`;
      state.textContent = incident.status;
      row.append(scope, state);
      const meta = document.createElement("div");
      meta.className = "score";
      meta.innerHTML = `<span>${incident.symptoms} symptom${incident.symptoms === 1 ? "" : "s"}</span>`;
      card.append(row, meta);
      box.appendChild(card);
    }
  }

  function renderProposals(show) {
    const box = el("proposals");
    box.innerHTML = "";
    const proposals = (show.proposals || []).filter((item) => item.state !== "proposed");
    if (proposals.length === 0) {
      box.innerHTML = '<p class="empty">No proposal yet.</p>';
      return;
    }
    for (const proposal of proposals) {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML = `<div class="row"><span class="scope">${proposal.action}</span>` +
        `<span class="state ${proposal.state}">${proposal.state.replace(/_/g, " ")}</span></div>` +
        `<div class="score"><span>${proposal.target || ""}</span>` +
        (proposal.approved_by ? `<span>by <b>${proposal.approved_by}</b></span>` : "") + `</div>`;
      box.appendChild(card);
    }
  }

  function renderComparison(show) {
    const box = el("comparison");
    box.innerHTML = "";
    const comparison = show.comparison;
    if (!comparison || !comparison.results) {
      box.innerHTML = '<p class="empty">Only in the harness race scene.</p>';
      return;
    }
    const agreement = comparison.comparison ? comparison.comparison.agreement : null;
    for (const run of comparison.results) {
      const action = (run.proposals && run.proposals[0] && run.proposals[0].action) || "no action";
      const node = document.createElement("div");
      node.className = "card";
      node.innerHTML = `<div class="row"><span class="scope">${run.harness}</span>` +
        `<span class="state ${run.status === "diagnosed" ? "closed" : "failed"}">${run.status}</span></div>` +
        `<div class="score"><span>${action}</span><span>${run.latency_ms || 0} ms</span></div>`;
      box.appendChild(node);
    }
    if (agreement !== null) {
      const node = document.createElement("div");
      node.className = "card";
      node.innerHTML = `<div class="row"><span class="scope">agreement</span>` +
        `<span class="state ${agreement ? "closed" : "failed"}">${agreement ? "yes" : "no"}</span></div>`;
      box.appendChild(node);
    }
  }

  function renderReports(show) {
    const box = el("reports");
    box.innerHTML = "";
    const reports = show.reports || [];
    if (reports.length === 0) {
      box.innerHTML = '<p class="empty">Signed at the end of a scene.</p>';
      return;
    }
    for (const report of reports) {
      const digest = String(report.digest || "").slice(0, 12);
      const node = document.createElement("div");
      node.className = "card";
      node.innerHTML = `<div class="row"><span class="scope">${report.scope}</span>` +
        `<span class="state closed">signed</span></div>` +
        `<div class="score"><span>sha256:${digest}…</span>` +
        `<span>by <b>${report.signed_by}</b></span></div>` +
        `<div class="score"><span>${report.runbook ? report.runbook : "no runbook"}</span>` +
        (report.learned ? `<span>learned <b>${report.learned}</b></span>` : "") +
        `<a href="/api/reports/${report.incident_id}.md" target="_blank" rel="noopener">Markdown</a></div>`;
      box.appendChild(node);
    }
  }

  function renderScorecards(show) {
    const box = el("scorecards");
    box.innerHTML = "";
    const cards = show.scorecards || [];
    if (cards.length === 0) {
      box.innerHTML = '<p class="empty">Scored from the answer key.</p>';
      return;
    }
    for (const card of cards) {
      const node = document.createElement("div");
      node.className = "card";
      const mttr = card.mttr_s === null || card.mttr_s === undefined ? "–" : `${card.mttr_s.toFixed(1)}s`;
      const detect = card.detect_s === null || card.detect_s === undefined ? "–" : `${card.detect_s.toFixed(1)}s`;
      node.innerHTML = `<div class="row"><span class="scope">${card.scope}</span>` +
        `<span class="state ${card.rca_correct ? "closed" : "failed"}">${card.rca_correct ? "RCA" : "miss"}</span></div>` +
        `<div class="score"><span>detect <b>${detect}</b></span><span>MTTR <b>${mttr}</b></span>` +
        `<span>action <b>${card.action_correct === null ? "–" : card.action_correct ? "yes" : "no"}</b></span></div>`;
      box.appendChild(node);
    }
  }

  function renderMessages(show) {
    const box = el("messages");
    box.innerHTML = "";
    for (const message of (show.messages || []).slice(-3)) {
      const span = document.createElement("span");
      span.textContent = message.text;
      box.appendChild(span);
    }
  }

  function renderHeader(show) {
    const storyline = show.storyline;
    el("story-title").textContent = storyline ? storyline.title : "AutoNet Arena";
    el("story-summary").textContent = storyline ? storyline.summary : "A live 5G assurance lab.";
    const lab = show.lab || {};
    const ok = lab.probes_ok ?? 0;
    const total = lab.ues ?? 0;
    el("lab-health").textContent = total ? `${ok}/${total}` : "–";
    el("incident-count").textContent = (show.incidents || []).length;
    const badge = el("mode-badge");
    const replay = String(show.mode || "").startsWith("replay");
    badge.textContent = replay
      ? (show.status === "replay-complete" ? "REPLAY END" : "REPLAY")
      : (show.status === "playing" ? "LIVE" : show.status === "complete" ? "COMPLETE" : "IDLE");
    badge.className = `mode ${replay ? "replay" : show.status === "playing" ? "live" : ""}`;
    const curtain = el("curtain");
    const idle = show.status === "idle" || !storyline;
    curtain.classList.toggle("hidden", !idle);
    if (idle) {
      el("curtain-sub").textContent = show.status === "failed"
        ? "The scene failed; check the director."
        : "Ask the director to start a scene.";
    }
  }

  function render() {
    const show = view.show;
    if (!show) return;
    renderHeader(show);
    renderSteps(show);
    renderIncidents(show);
    renderScorecards(show);
    renderReports(show);
    renderComparison(show);
    renderProposals(show);
    renderMessages(show);
    const total = (show.storyline && show.storyline.steps ? show.storyline.steps.length : 0);
    if ((show.scorecards || []).length && total && show.step >= total - 2) {
      const rail = document.querySelector(".rail");
      if (rail) rail.scrollTop = rail.scrollHeight;
    }
    drawScene();
  }

  async function fetchJson(url) {
    const response = await fetch(url, { headers: { "X-ANL4-Console": "1" } });
    if (!response.ok) throw new Error(`${url} ${response.status}`);
    return response.json();
  }

  async function pollState() {
    try {
      view.show = await fetchJson("/api/show/state");
      render();
    } catch (error) {
      /* the wall keeps the last frame */
    }
  }

  async function pollMap() {
    try {
      view.map = await fetchJson("/api/map");
      render();
    } catch (error) {
      /* ignore */
    }
  }

  function clock() {
    el("clock").textContent = new Date().toLocaleTimeString([], { hour12: false });
  }

  drawGrid();
  clock();
  setInterval(clock, 1000);
  pollState().then(pollMap);
  setInterval(pollState, 900);
  setInterval(pollMap, 6000);
})();