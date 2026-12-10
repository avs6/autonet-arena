(() => {
  const root = document.getElementById("lab-profiles");
  if (!root) return;
  root.innerHTML = `
    <h2 id="lab-profile-title">Lab profiles</h2>
    <p id="profile-active" class="action-state"></p>
    <div class="profile-controls">
      <label>Saved profile <select id="profile-picker"></select></label>
      <button type="button" id="profile-preview" class="button primary">Preview deployment</button>
      <a id="profile-export" class="button secondary expo-link">Export YAML</a>
      <label>Import YAML <input id="profile-import" type="file" accept=".yaml,.yml,application/yaml"></label>
    </div>
    <form id="profile-editor">
      <div class="profile-fields">
        <label>Profile name <input id="profile-name" pattern="[a-z][a-z0-9]*(?:-[a-z0-9]+)*" maxlength="100" required></label>
        <label>Description <input id="profile-description" maxlength="2000"></label>
        <label>Deployment target <input id="profile-target" pattern="[a-z][a-z0-9]*(?:-[a-z0-9]+)*" required></label>
      </div>
      <div id="profile-crans"></div>
      <button type="button" id="profile-add-cran" class="button secondary">Add C-RAN</button>
      <p id="profile-totals" class="action-state"></p>
      <div class="profile-controls">
        <label>Version comment <input id="profile-comment" maxlength="1000"></label>
        <button type="submit" id="profile-save" class="button primary">Save version</button>
        <button type="button" id="profile-copy" class="button secondary">Save as</button>
        <button type="button" id="profile-capture" class="button secondary">Use running network</button>
        <button type="button" id="profile-discard" class="button secondary">Discard edits</button>
        <button type="button" id="profile-delete" class="button secondary">Delete profile</button>
      </div>
    </form>
    <p id="profile-message" class="action-state" role="status"></p>
    <details>
      <summary>Version history</summary>
      <ol id="profile-versions" class="profile-versions"></ol>
      <div class="profile-controls">
        <label>From version <select id="profile-from"></select></label>
        <label>To version <select id="profile-to"></select></label>
        <button type="button" id="profile-compare" class="button secondary">Compare versions</button>
      </div>
      <pre id="profile-diff" hidden></pre>
    </details>
    <dialog class="profile-dialog" aria-labelledby="profile-preview-title">
      <h2 id="profile-preview-title">Deployment preview</h2>
      <p id="profile-plan-summary"></p>
      <ul id="profile-plan-changes"></ul>
      <p id="profile-plan-error" role="status"></p>
      <div class="profile-controls">
        <button type="button" id="profile-cancel" class="button secondary">Cancel</button>
        <button type="button" id="profile-apply" class="button primary">Apply to laptop</button>
      </div>
    </dialog>`;

  const base = "/api/lab-profiles";
  const element = id => root.querySelector(`#profile-${id}`);
  const dialog = root.querySelector("dialog");
  const editor = element("editor");
  let selected, draft, preview;
  let busy = false;

  function button(label, click) {
    const item = document.createElement("button");
    item.className = "button secondary";
    item.type = "button";
    item.textContent = label;
    item.addEventListener("click", click);
    return item;
  }

  function input(label, value, save, min, max) {
    const field = document.createElement("input");
    field.setAttribute("aria-label", label);
    field.required = true;
    field.value = value;
    if (typeof value === "number") {
      field.type = "number";
      field.min = min;
      field.max = max;
    } else {
      field.pattern = "[a-z][a-z0-9]*(?:-[a-z0-9]+)*";
      field.maxLength = 100;
    }
    field.addEventListener("input", () => {
      save(field.type === "number" ? field.valueAsNumber : field.value);
      updateTotals();
    });
    return field;
  }

  function freshId(prefix, used) {
    let index = 1;
    while (used.has(`${prefix}-${index}`)) index++;
    return `${prefix}-${index}`;
  }

  function updateTotals() {
    const sites = draft.network_design;
    const gnbs = sites.flatMap(site => site.gnbs);
    const ues = gnbs.reduce((count, gnb) => count + (gnb.ues || 0), 0);
    const upfs = sites.reduce((count, site) => count + (site.upfs || 0), 0);
    const fixed = sites.flatMap(site => site.gnbs).filter(gnb => baseline.has(gnb.id));
    const managed = gnbs.filter(gnb => !baseline.has(gnb.id));
    const containers = managed.reduce((count, gnb) => count + 1 + 2 * Math.ceil((gnb.ues || 0) / 100), 0);
    const estimate = draft.deployment_target === "laptop"
      ? ` · estimated minimum ${containers} managed containers${fixed.length ? " plus Compose" : ""}` : "";
    element("totals").textContent = `${sites.length} C-RAN · ${gnbs.length} gNodeBs · ${upfs} UPFs · ${ues} UEs${estimate}`;
    const changed = dirty();
    element("save").disabled = selected.template || !changed;
    element("delete").disabled = selected.template;
    element("preview").disabled = changed;
    element("export").href = `${path()}/export`;
  }

  const baseline = new Set();
  arenaLive.subscribe((snapshot, connected, changed) => {
    if (connected && changed.has("gnbs")) {
      baseline.clear();
      for (const gnb of Object.values(snapshot.gnbs)) if (!gnb.managed) baseline.add(gnb.id);
      if (draft) updateTotals();
    }
  });

  function renderDesign() {
    const fields = draft.network_design.map((site, siteIndex) => {
      const box = document.createElement("fieldset");
      box.className = "profile-cran";
      box.innerHTML = `<legend>C-RAN ${siteIndex + 1}</legend>
        <div class="profile-fields"><label>C-RAN ID</label><label>Cell sites</label><label>UPFs</label></div>
        <table><thead><tr><th scope="col">gNodeB ID</th><th scope="col">UEs</th><th scope="col">Action</th></tr></thead><tbody></tbody></table>`;
      const labels = box.querySelectorAll("label");
      labels[0].append(input(`C-RAN ${siteIndex + 1} ID`, site.id, value => { site.id = value; }));
      labels[1].append(input(`C-RAN ${siteIndex + 1} cell sites`, site.cell_sites, value => { site.cell_sites = value; }, 0, 2000));
      labels[2].append(input(`C-RAN ${siteIndex + 1} UPFs`, site.upfs, value => { site.upfs = value; }, 0, 100));
      for (const [rowIndex, gnb] of site.gnbs.entries()) {
        const row = box.querySelector("tbody").insertRow();
        row.insertCell().append(input(`C-RAN ${siteIndex + 1} gNodeB ${rowIndex + 1} ID`, gnb.id, value => { gnb.id = value; }));
        row.insertCell().append(input(`C-RAN ${siteIndex + 1} gNodeB ${rowIndex + 1} UEs`, gnb.ues, value => { gnb.ues = value; }, 1, 2000));
        row.insertCell().append(button("Remove gNodeB", () => {
          site.gnbs.splice(rowIndex, 1);
          site.cell_sites = Math.max(0, site.cell_sites - 1);
          renderDesign();
        }));
      }
      const actions = document.createElement("div");
      actions.className = "profile-controls";
      const count = input(`C-RAN ${siteIndex + 1} gNodeBs to add`, 1, () => {}, 1, 100);
      const ues = input(`C-RAN ${siteIndex + 1} UEs per gNodeB`, 3, () => {}, 1, 2000);
      for (const [caption, field] of [["gNodeBs to add", count], ["UEs per gNodeB", ues]]) {
        const label = document.createElement("label");
        label.append(caption, field);
        actions.append(label);
      }
      actions.append(button("Add to C-RAN", () => {
        if (!count.reportValidity() || !ues.reportValidity()) return;
        const used = new Set(draft.network_design.flatMap(group => group.gnbs.map(gnb => gnb.id)));
        for (let index = 0; index < count.valueAsNumber; index++) {
          const id = freshId("gnb-profile", used);
          used.add(id);
          site.gnbs.push({id, ues: ues.valueAsNumber});
        }
        site.cell_sites += count.valueAsNumber;
        renderDesign();
      }), button("Set UEs for all gNodeBs", () => {
        if (!ues.reportValidity()) return;
        for (const gnb of site.gnbs) gnb.ues = ues.valueAsNumber;
        renderDesign();
      }), button("Remove C-RAN", () => {
        if (draft.network_design.length === 1) return;
        draft.network_design.splice(siteIndex, 1);
        renderDesign();
      }));
      box.append(actions);
      return box;
    });
    element("crans").replaceChildren(...fields);
    updateTotals();
  }

  function path(name = selected.profile.name) { return `${base}/${encodeURIComponent(name)}`; }
  function dirty() { return JSON.stringify(draft) !== JSON.stringify(selected.profile); }
  function tell(message, error = false) {
    element("message").textContent = message;
    element("message").dataset.error = String(error);
  }

  async function api(url, method = "GET", body, version, yaml = false) {
    const headers = {};
    if (method !== "GET") headers["X-ANL4-Console"] = "1";
    if (version !== undefined) headers["If-Match"] = `"${version}"`;
    if (body !== undefined) headers["Content-Type"] = yaml ? "application/yaml" : "application/json";
    const response = await fetch(url, {method, headers, cache: "no-store",
      body: yaml || body === undefined ? body : JSON.stringify(body)});
    if (response.status === 204) return;
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the profile fields.");
    return data;
  }

  function run(fn) {
    return async event => {
      event?.preventDefault();
      if (busy) return;
      busy = true;
      element("picker").disabled = true;
      try { await fn(); }
      catch (error) {
        if (dialog.open) element("plan-error").textContent = error.message;
        else tell(error.message, true);
      } finally {
        busy = false;
        element("picker").disabled = false;
      }
    };
  }

  async function open(name) {
    selected = await api(path(name));
    draft = structuredClone(selected.profile);
    element("name").value = draft.name;
    element("description").value = draft.description;
    element("target").value = draft.deployment_target;
    element("comment").value = "";
    renderDesign();
    const {versions} = await api(`${path()}/versions`);
    element("diff").hidden = true;
    element("versions").replaceChildren(...versions.map(entry => {
      const row = document.createElement("li");
      row.textContent = `v${entry.version} · ${entry.author} · ${new Date(entry.saved_at).toLocaleString()} · ${entry.comment || "Saved"}`;
      row.append(button("Restore", run(async () => {
        if (!confirm(`Restore version ${entry.version} of ${selected.profile.name} as a new version?`)) return;
        const result = await api(`${path()}/restore/${entry.version}`, "POST", undefined, selected.version);
        await reload(result.profile.name);
        tell(`Restored as version ${result.version}.`);
      })));
      return row;
    }));
    for (const select of [element("from"), element("to")]) {
      select.replaceChildren(...versions.map(entry => new Option(`v${entry.version}`, entry.version)));
    }
    element("from").selectedIndex = versions.length > 1 ? 1 : 0;
    element("compare").disabled = versions.length < 2;
  }

  async function reload(name) {
    const {profiles, active} = await api(base);
    element("active").textContent = active ? `Last applied profile · ${active}` : "";
    const picker = element("picker");
    picker.replaceChildren(...profiles.map(profile => new Option(
      profile.template ? `${profile.name} (template)` : `${profile.name} · v${profile.version}`, profile.name)));
    picker.value = name || active || profiles[0].name;
    await open(picker.value);
  }

  for (const [id, key] of [["name", "name"], ["description", "description"], ["target", "deployment_target"]]) {
    element(id).addEventListener("input", event => { draft[key] = event.target.value; updateTotals(); });
  }
  element("picker").addEventListener("change", run(async () => {
    const name = element("picker").value;
    if (dirty() && !confirm("Discard unsaved profile edits?")) {
      element("picker").value = selected.profile.name;
      return;
    }
    await open(name);
    tell("");
  }));
  async function save(copy) {
    if (!editor.reportValidity()) return;
    if (copy && draft.name === selected.profile.name) throw new Error("Enter a new profile name for the copy.");
    const payload = {profile: draft, comment: element("comment").value};
    const result = copy ? await api(base, "POST", payload)
      : await api(path(), "PUT", payload, selected.version);
    await reload(result.profile.name);
    tell(`Saved ${result.profile.name} as version ${result.version}.`);
  }
  editor.addEventListener("submit", run(() => save(false)));
  element("copy").addEventListener("click", run(() => save(true)));
  element("discard").addEventListener("click", run(() => open(selected.profile.name)));
  element("delete").addEventListener("click", run(async () => {
    const name = selected.profile.name;
    if (!confirm(`Delete lab profile ${name} and its version history?`)) return;
    await api(path(), "DELETE", undefined, selected.version);
    await reload();
    tell(`Deleted ${name}.`);
  }));
  element("add-cran").addEventListener("click", () => {
    const id = freshId("cran-profile", new Set(draft.network_design.map(site => site.id)));
    draft.network_design.push({id, upfs: 1, cell_sites: 0, gnbs: []});
    renderDesign();
  });
  element("capture").addEventListener("click", run(async () => {
    const live = await api(`${base}/capture`);
    if (!live.network_design.length) throw new Error("The running inventory has no C-RAN sites.");
    draft.network_design = live.network_design;
    renderDesign();
    tell(`Copied inventory revision ${live.inventory_revision} into the editor. Save to keep it.`);
  }));
  element("import").addEventListener("change", run(async () => {
    const file = element("import").files[0];
    if (!file) return;
    try {
      if (file.size > 1024 * 1024) throw new Error("Profile YAML must be at most 1 MiB.");
      const saved = await api(`${base}/import`, "POST", await file.text(), undefined, true);
      await reload(saved.profile.name);
      tell(`Imported ${saved.profile.name}.`);
    } finally { element("import").value = ""; }
  }));
  element("compare").addEventListener("click", run(async () => {
    const {diff} = await api(`${path()}/diff?from=${element("from").value}&to=${element("to").value}`);
    element("diff").textContent = diff || "These versions have identical content.";
    element("diff").hidden = false;
  }));
  element("preview").addEventListener("click", run(async () => {
    preview = await api(`${path()}/plan`, "POST");
    element("plan-summary").textContent = `${selected.profile.name} · ${preview.total_gnbs} gNodeBs · ${preview.total_ues} UEs · inventory revision ${preview.inventory_revision}`;
    const rows = [...preview.blockers, ...preview.changes.map(({action, gnb, from_ues, to_ues}) =>
      `${action} ${gnb} · ${from_ues ?? 0} → ${to_ues ?? 0} UEs`)];
    element("plan-changes").replaceChildren(...(rows.length ? rows : ["The saved topology matches the live inventory."]).map(text => {
      const li = document.createElement("li"); li.textContent = text; return li;
    }));
    element("plan-error").textContent = "";
    element("apply").disabled = preview.blockers.length > 0;
    dialog.showModal();
  }));
  element("cancel").addEventListener("click", () => dialog.close());
  element("apply").addEventListener("click", run(async () => {
    const result = await api(`${path()}/apply`, "POST", {token: preview.token}, preview.inventory_revision);
    dialog.close();
    tell(`Deployment queued at inventory revision ${result.revision}. Follow progress in Radio access network.`);
  }));
  arenaLive.subscribe((snapshot, connected, changed) => {
    if (connected && changed.has("job") && snapshot.job.status === "ready") {
      api(base).then(({active}) => {
        element("active").textContent = active ? `Last applied profile · ${active}` : "";
      }).catch(() => {});
    }
  });
  void run(() => reload())();
})();
