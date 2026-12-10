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
  const rowHeight = 56;
  let total = 0;
  let sequence = 0;
  let timer;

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
    item.setAttribute("role", "listitem");
    item.append(button);
    return item;
  }

  async function refresh() {
    const current = ++sequence;
    const offset = Math.max(0, Math.floor(list.scrollTop / rowHeight) - 2);
    const params = new URLSearchParams({offset: String(offset), limit: "30"});
    if (search.value.trim()) params.set("q", search.value.trim());
    if (state.value) params.set("state", state.value);
    if (gnb.value.trim()) params.set("gnb", gnb.value.trim());
    try {
      const response = await fetch(`/api/ues?${params}`, {cache: "no-store"});
      if (!response.ok) throw new Error(`UE feed returned ${response.status}`);
      const data = await response.json();
      if (current !== sequence) return;
      total = data.total;
      const top = document.createElement("div");
      top.style.height = `${offset * rowHeight}px`;
      const bottom = document.createElement("div");
      bottom.style.height = `${Math.max(0, total - offset - data.ues.length) * rowHeight}px`;
      const focusedId = document.activeElement?.dataset.ueId;
      rows.replaceChildren(top, ...data.ues.map(tile), bottom);
      if (focusedId) {
        rows.querySelector(`[data-ue-id="${CSS.escape(focusedId)}"]`)?.focus({preventScroll: true});
      }
      const counts = data.summary;
      summary.textContent = `${counts.ues} UEs · ${counts.registered} registered · ${counts.probes_ok} probes OK`;
      const headline = document.getElementById("network-summary");
      if (headline) headline.textContent = summary.textContent;
      status.textContent = total ? `${total} matching UEs · select a tile for live details` : "No UEs match this filter";
    } catch (error) {
      if (current === sequence) status.textContent = `UE feed unavailable: ${error.message}`;
    }
  }

  list.addEventListener("scroll", () => { clearTimeout(timer); timer = setTimeout(refresh, 75); });
  for (const field of [search, state, gnb]) field.addEventListener(field === state ? "change" : "input", () => {
    list.scrollTop = 0;
    clearTimeout(timer);
    timer = setTimeout(refresh, 200);
  });
  refresh();
  setInterval(refresh, 5000);
})();
