(() => {
  const byId = (id) => document.getElementById(id);
  const form = byId("settings-form");
  if (!form) return;
  let settingsInfo;

  async function request(path, method = "GET", payload) {
    const options = { method, cache: "no-store" };
    if (method !== "GET") {
      options.headers = { "Content-Type": "application/json", "X-ANL4-Console": "1" };
      if (payload !== undefined) options.body = JSON.stringify(payload);
    }
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the entered values.");
    return data;
  }

  function credentialFields() {
    const provider = byId("provider").value;
    byId("credential-fields").hidden = provider === "ollama";
    const sameEndpoint = provider === settingsInfo?.settings.provider
      && byId("endpoint").value.trim().replace(/\/+$/, "") === settingsInfo?.endpoint;
    const hasKey = sameEndpoint && settingsInfo?.has_key;
    byId("api-key").placeholder = hasKey ? "Configured · leave blank to keep" : "Paste a key or use a server environment variable";
    byId("clear-key-label").hidden = !hasKey;
    if (!hasKey) byId("clear-key").checked = false;
  }

  function setProviderFields() {
    const provider = byId("provider").value;
    const current = provider === settingsInfo?.settings.provider;
    byId("endpoint").value = current ? settingsInfo.endpoint : settingsInfo?.defaults[provider] || "";
    byId("endpoint").readOnly = provider === "openrouter";
    byId("endpoint-hint").textContent = {
      ollama: "Ollama server URL. Leave off /v1.",
      openrouter: "OpenRouter’s hosted API. A key is required for model requests.",
      openai: "Enter the complete API base, for example https://api.openai.com/v1.",
    }[provider];
    byId("model").value = current ? settingsInfo.settings.model : "";
    byId("model-options").replaceChildren(...(current ? settingsInfo.models : []).map((name) => new Option(name, name)));
    byId("api-key").value = "";
    byId("clear-key").checked = false;
    credentialFields();
  }

  function settingsPayload() {
    const provider = byId("provider").value;
    return {
      provider,
      endpoint: byId("endpoint").value.trim(),
      model: byId("model").value.trim(),
      api_key: provider === "ollama" ? null : byId("api-key").value || null,
      clear_key: provider !== "ollama" && byId("clear-key").checked,
      temperature: Number(byId("temperature").value),
      failure_threshold: Number(byId("threshold").value),
    };
  }

  async function submitSettings(testing) {
    if (!form.reportValidity()) return;
    byId("save-settings").disabled = true;
    byId("test-settings").disabled = true;
    byId("settings-state").textContent = testing ? "Sending a synthetic connection check…" : "Saving…";
    const payload = settingsPayload();
    try {
      if (testing) {
        const result = await request("/api/settings/test", "POST", payload);
        byId("settings-state").textContent = result.tool_call
          ? "Model responded with a tool call · " + (result.elapsed_ms / 1000).toFixed(1) + " s"
          : "Endpoint responded, but the model did not return the test tool call.";
      } else {
        const settings = await request("/api/settings", "PUT", payload);
        const sameEndpoint = settings.provider === settingsInfo.settings.provider && settings.endpoint === settingsInfo.endpoint;
        settingsInfo = { ...settingsInfo, settings, endpoint: settings.endpoint || settingsInfo.defaults[settings.provider],
          has_key: Boolean(payload.api_key || (!payload.clear_key && sameEndpoint && settingsInfo.has_key)) };
        byId("api-key").value = "";
        byId("clear-key").checked = false;
        credentialFields();
        byId("settings-state").textContent = "Saved for the next investigation.";
      }
    } catch (error) {
      byId("settings-state").textContent = error.message;
    } finally {
      byId("save-settings").disabled = false;
      byId("test-settings").disabled = false;
    }
  }

  async function loadSettings() {
    const fields = form.querySelectorAll("input, select, button");
    for (const field of fields) field.disabled = true;
    byId("settings-state").textContent = "Loading model settings…";
    try {
      settingsInfo = await request("/api/settings");
      const { settings, error } = settingsInfo;
      byId("provider").value = settings.provider;
      setProviderFields();
      byId("temperature").value = settings.temperature;
      byId("threshold").value = settings.failure_threshold;
      byId("settings-state").textContent = error || "";
    } catch (error) {
      byId("settings-state").textContent = error.message;
    } finally {
      for (const field of fields) field.disabled = false;
    }
  }

  byId("provider").addEventListener("change", setProviderFields);
  byId("endpoint").addEventListener("input", () => { byId("api-key").value = ""; credentialFields(); });
  byId("test-settings").addEventListener("click", () => submitSettings(true));
  form.addEventListener("submit", (event) => { event.preventDefault(); submitSettings(false); });
  loadSettings();
})();