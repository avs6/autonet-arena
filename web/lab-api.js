const faults = {};
const providerLabels = { ollama: "Ollama", openrouter: "OpenRouter", openai: "OpenAI-compatible" };
const flowLabels = { operator: "Operator", lab: "Lab", probe: "Subscriber probe", agent: "Deep Agents", tool: "Diagnostic" };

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

async function loadFaults(select) {
  const catalog = await request("/api/faults");
  Object.assign(faults, catalog);
  select.replaceChildren(...Object.entries(catalog).map(([id, item]) => new Option(item.name, id)));
}
