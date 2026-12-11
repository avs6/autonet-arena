(() => {
  const root = document.getElementById("fleet-view");
  if (!root) return;
  root.innerHTML = `<section class="ue-panel" aria-labelledby="ue-panel-title">
    <div class="ue-heading"><div><small>LIVE SUBSCRIBERS</small><h2 id="ue-panel-title">UE fleet</h2></div>
      <strong id="ue-summary" role="status">Loading UEs…</strong></div>
    <div class="ue-tools"><label>Search <input id="ue-search" type="search" placeholder="UE, IMSI, gNodeB, C-RAN" autocomplete="off"></label>
      <label>State <select id="ue-state"><option value="">All states</option><option value="healthy">Probe OK</option>
      <option value="fault">Fault</option><option value="pending">Pending</option></select></label>
      <label>gNodeB <input id="ue-gnb" type="search" placeholder="All gNodeBs" autocomplete="off"></label></div>
    <div id="ue-list" class="ue-list" role="list" aria-label="UEs grouped by serving gNodeB"><div id="ue-rows"></div></div>
    <p id="ue-list-status" class="ue-list-status" role="status"></p>
  </section>`;
  const list = root.querySelector("#ue-list");
  const rows = root.querySelector("#ue-rows");
  const status = root.querySelector("#ue-list-status");
  const summary = root.querySelector("#ue-summary");
  const search = root.querySelector("#ue-search");
  const state = root.querySelector("#ue-state");
  const gnb = root.querySelector("#ue-gnb");
  const MIN_TILE = 210;
  const TILE_ROW = 66;
  const GROUP_ROW = 34;
  let columns = 1;
  let layout = [];
  let fleet;
  let filtered = [];

  const dialog = document.createElement("dialog");
  dialog.className = "ue-detail";
  dialog.setAttribute("aria-label", "Subscriber details");
  document.body.append(dialog);

  function detail(ue) {
    const heading = document.createElement("h2");
    heading.textContent = ue.name;
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "Close";
    close.addEventListener("click", () => dialog.close());
    const values = document.createElement("dl");
    for (const [label, value] of [
      ["IMSI", ue.imsi], ["gNodeB", ue.gnb], ["C-RAN", ue.cran], ["UPF", ue.upf],
      ["Host", ue.host], ["Registration", ue.registered === null ? "Unknown" : ue.registered ? "Registered" : "Not registered"],
      ["PDU session", ue.pdu_session === null ? "Unknown" : ue.pdu_session ? "Active" : "Inactive"],
      ["UE IP", ue.ue_ip], ["Probe", ue.probe.status], ["Last probe", ue.probe_at],
    ]) {
      const term = document.createElement("dt");
      const data = document.createElement("dd");
      term.textContent = label;
      data.textContent = value ?? "Unknown";
      values.append(term, data);
    }
    dialog.replaceChildren(heading, close, values);
    dialog.showModal();
  }

  function tile(ue) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ue-tile";
    button.dataset.state = ue.state;
    button.dataset.ueId = ue.id;
    const title = document.createElement("strong");
    title.textContent = ue.name;
    const scope = document.createElement("span");
    scope.textContent = `${ue.gnb} · ${ue.cran || "C-RAN unknown"}`;
    const outcome = document.createElement("small");
    outcome.textContent = ue.state === "healthy" ? `Probe OK · ${ue.ue_ip || "IP unknown"}`
      : ue.state === "fault" ? `Probe failed · ${ue.probe.status}` : "Pending probe evidence";
    button.append(title, scope, outcome);
    button.addEventListener("click", () => detail(ue));
    const item = document.createElement("div");
    item.className = "ue-tile-wrap";
    item.setAttribute("role", "listitem");
    item.append(button);
    return item;
  }

  function measure() {
    columns = Math.max(1, Math.floor((list.clientWidth - 12) / MIN_TILE));
  }

  function buildLayout() {
    measure();
    const groups = new Map();
    for (const ue of filtered) {
      if (!groups.has(ue.gnb)) groups.set(ue.gnb, []);
      groups.get(ue.gnb).push(ue);
    }
    layout = [];
    let top = 0;
    for (const [gnb, ues] of [...groups.entries()].sort(([a], [b]) => a.localeCompare(b))) {
      const healthy = ues.filter(ue => ue.state === "healthy").length;
      const fault = ues.filter(ue => ue.state === "fault").length;
      layout.push({ kind: "group", gnb, count: ues.length, healthy, fault, top, height: GROUP_ROW });
      top += GROUP_ROW;
      for (let index = 0; index < ues.length; index += columns) {
        layout.push({ kind: "tiles", ues: ues.slice(index, index + columns), top, height: TILE_ROW });
        top += TILE_ROW;
      }
    }
    rows.style.height = `${top}px`;
  }

  function groupRow(row) {
    const element = document.createElement("div");
    element.className = "ue-group";
    element.style.top = `${row.top}px`;
    element.style.height = `${row.height}px`;
    const name = document.createElement("strong");
    name.textContent = row.gnb;
    const meta = document.createElement("span");
    meta.textContent = `${row.count} UE${row.count === 1 ? "" : "s"} · ${row.healthy} probe OK · ${row.fault} fault`;
    element.append(name, meta);
    return element;
  }

  function tileRow(row) {
    const element = document.createElement("div");
    element.className = "ue-grid-row";
    element.style.top = `${row.top}px`;
    element.style.height = `${row.height}px`;
    element.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
    element.append(...row.ues.map(tile));
    return element;
  }

  function renderWindow() {
    if (!layout.length) {
      rows.replaceChildren();
      return;
    }
    const scroll = list.scrollTop;
    const viewport = list.clientHeight;
    let low = 0;
    let high = layout.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (layout[mid].top + layout[mid].height < scroll - TILE_ROW) low = mid + 1;
      else high = mid;
    }
    const nodes = [];
    for (let index = low; index < layout.length && layout[index].top < scroll + viewport + TILE_ROW; index += 1) {
      nodes.push(layout[index].kind === "group" ? groupRow(layout[index]) : tileRow(layout[index]));
    }
    const focused = document.activeElement?.dataset.ueId;
    rows.replaceChildren(...nodes);
    if (focused) {
      rows.querySelector(`[data-ue-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
    }
  }

  function refresh() {
    if (!fleet) return;
    const query = search.value.trim().toLowerCase();
    const site = gnb.value.trim().toLowerCase();
    filtered = Object.values(fleet.ues).filter(ue =>
      (!site || ue.gnb.toLowerCase().includes(site)) && (!state.value || ue.state === state.value) &&
      (!query || [ue.id, ue.name, ue.imsi, ue.gnb, ue.cran, ue.upf]
        .some(value => value?.toLowerCase().includes(query))));
    filtered.sort((a, b) => a.gnb.localeCompare(b.gnb) || a.id.localeCompare(b.id));
    buildLayout();
    const last = layout[layout.length - 1];
    list.scrollTop = Math.min(list.scrollTop, Math.max(0, (last ? last.top + last.height : 0) - list.clientHeight));
    renderWindow();
    const counts = fleet.summary;
    summary.textContent = `${counts.ues} UEs · ${counts.registered} registered · ${counts.probes_ok} probes OK`;
    const headline = document.getElementById("network-summary");
    if (headline) headline.textContent = summary.textContent;
    const grouped = new Set(filtered.map(ue => ue.gnb)).size;
    status.textContent = filtered.length
      ? `${filtered.length} matching UEs across ${grouped} gNodeB${grouped === 1 ? "" : "s"} · select a tile for details`
      : "No UEs match this filter";
  }

  list.addEventListener("scroll", renderWindow);
  for (const field of [search, state, gnb]) field.addEventListener(field === state ? "change" : "input", () => {
    list.scrollTop = 0;
    refresh();
  });
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (!fleet) return;
      buildLayout();
      renderWindow();
    }).observe(list);
  }
  arenaLive.subscribe((snapshot, connected, changed) => {
    if (!connected) {
      status.textContent = "Live connection interrupted";
      return;
    }
    fleet = snapshot;
    if (changed.has("ues") || changed.has("summary")) refresh();
  });
})();