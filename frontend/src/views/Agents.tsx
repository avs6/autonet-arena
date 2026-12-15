import { useEffect, useState } from "react";
import { ago, api, useLive } from "../store";

export default function Agents() {
  const { data } = useLive();
  const [harnesses, setHarnesses] = useState<any[]>([]);
  const [conformance, setConformance] = useState<Record<string, any>>({});
  const [form, setForm] = useState({ name: "", endpoint: "", description: "", api_key: "" });
  const load = () => api("/api/harnesses").then(setHarnesses).catch(() => {});
  useEffect(() => { load(); }, []);
  const runs = data?.harness_runs ?? [];
  const byIncident = new Map<string, typeof runs>();
  for (const run of runs) byIncident.set(run.incident_id, [...(byIncident.get(run.incident_id) ?? []), run]);
  const compared = [...byIncident.entries()].filter(([, list]) => new Set(list.map((r) => r.harness)).size > 1).reverse();
  return (
    <div className="agents">
      <h2>Agents</h2>
      <p className="muted">Every harness gets the same incident envelope and the same read-only tools. None sees the fault catalog's answer.</p>
      <section className="card">
        <h3>Harnesses</h3>
        <table>
          <thead><tr><th>Name</th><th>Kind</th><th>Description</th><th>Runs</th><th /></tr></thead>
          <tbody>{harnesses.map((h) => (
            <tr key={h.name}>
              <td><b>{h.name}</b></td><td>{h.kind}</td><td>{h.description}{h.endpoint ? <div><code>{h.endpoint}</code></div> : null}</td>
              <td>{runs.filter((r) => r.harness === h.name).length}</td>
              <td>
                {h.name !== "llm" && <button onClick={() => api(`/api/harnesses/${h.name}/conformance`, { method: "POST" })
                  .then((r) => setConformance({ ...conformance, [h.name]: r }))}>Conformance</button>}
                {h.kind === "remote" && <button onClick={() => api(`/api/harnesses/${h.name}`, { method: "DELETE" }).then(load)}>Remove</button>}
                {conformance[h.name] && <div className={conformance[h.name].passed ? "ok" : "bad"}>
                  {conformance[h.name].passed ? "✓ passed" : conformance[h.name].cases.flatMap((c: any) => c.problems).join("; ")}</div>}
              </td>
            </tr>))}</tbody>
        </table>
        <details>
          <summary>Register a remote harness</summary>
          <p className="muted">It receives the incident envelope as JSON (with a per-incident tool token for <code>/mcp</code> or <code>/api/tools</code>) and returns a HarnessResult. Schemas: <a href="/api/contract" target="_blank">/api/contract</a>.</p>
          <div className="row">
            {(["name", "endpoint", "description", "api_key"] as const).map((key) => (
              <input key={key} placeholder={key} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
            ))}
            <button onClick={() => api("/api/harnesses", { method: "POST", json: { ...form, api_key: form.api_key || null } }).then(load)}>Register</button>
          </div>
        </details>
      </section>
      <section className="card">
        <h3>Side by side</h3>
        <p className="muted">Incidents investigated by more than one harness. Start one from an incident's “Ask another harness”.</p>
        {compared.length === 0 && <p className="muted">None yet.</p>}
        {compared.map(([incident, list]) => (
          <div key={incident} className="compare">
            <a href={`#/incidents/${incident}`}><code>{incident}</code></a>
            <div className="columns">{list.map((run) => (
              <div key={run.id} className="column">
                <b>{run.harness}</b> · {run.status} · {run.tool_calls} tool calls · {run.latency_s ?? "…"} s
                <p>{run.summary}</p>
              </div>))}</div>
          </div>
        ))}
      </section>
      <section className="card">
        <h3>Recent runs</h3>
        <table>
          <thead><tr><th>Harness</th><th>Incident</th><th>Status</th><th>Tools</th><th>Latency</th><th>Started</th><th>Summary</th></tr></thead>
          <tbody>{[...runs].reverse().slice(0, 30).map((run) => (
            <tr key={run.id}><td>{run.harness}</td><td><a href={`#/incidents/${run.incident_id}`}>{run.incident_id}</a></td>
              <td>{run.status}</td><td>{run.tool_calls}</td><td>{run.latency_s ?? "…"} s</td><td>{ago(run.started_at)}</td><td>{run.summary}</td></tr>
          ))}</tbody>
        </table>
      </section>
    </div>
  );
}
