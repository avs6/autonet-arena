// Autonomous Network Harnesses: one card per harness, and recent investigations with every harness's verdict side by side.
import { useEffect, useState } from "react";
import { Leaderboard } from "../components/Leaderboard";
import { AccuracySpark, useTrends } from "../components/Trends";
import { ago, api, HarnessRun, useLive } from "../store";

const median = (values: number[]) => {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted.length ? sorted[Math.floor(sorted.length / 2)] : null;
};

function Register({ onDone }: { onDone: () => void }) {
  const [form, setForm] = useState({ name: "", endpoint: "", description: "", api_key: "" });
  const [error, setError] = useState("");
  const labels = { name: "Name", endpoint: "Endpoint URL", description: "What it does", api_key: "API key (optional)" };
  return (
    <section className="register">
      <div className="register-head">
        <h3>Register a remote harness</h3>
        <a href="#/settings/harness-registration">How to build one →</a>
      </div>
      <div className="register-form">
        {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => (
          <label key={key}>{labels[key]}
            <input type={key === "api_key" ? "password" : "text"} value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                   placeholder={key === "endpoint" ? "https://…/investigate" : ""} />
          </label>
        ))}
      </div>
      {error && <p className="bad">{error}</p>}
      <button className="primary" disabled={!form.name || !form.endpoint}
              onClick={() => api("/api/harnesses", { method: "POST", json: { ...form, api_key: form.api_key || null } })
                .then(onDone).catch((e) => setError(String(e.message ?? e)))}>Register harness</button>
    </section>
  );
}

export default function Agents() {
  const { data } = useLive();
  const [harnesses, setHarnesses] = useState<any[]>([]);
  const [first, setFirst] = useState<string[]>([]);
  const [checks, setChecks] = useState<Record<string, any>>({});
  const [adding, setAdding] = useState(false);
  const [all, setAll] = useState(false);
  const load = () => api("/api/harnesses").then(setHarnesses).catch(() => {});
  useEffect(() => { load(); api("/api/settings").then((s) => setFirst(s.harnesses_on_open ?? [])).catch(() => {}); }, []);
  const trends = useTrends();
  const runs = data?.harness_runs ?? [];
  const incidents = data?.incidents ?? [];
  const name = (entity?: string) => entity ? data?.topology?.entities.find((e) => e.id === entity)?.name ?? entity : undefined;

  // Recent investigations: one row per incident, newest first, each harness's verdict side by side.
  const byIncident = new Map<string, HarnessRun[]>();
  for (const run of runs) byIncident.set(run.incident_id, [...(byIncident.get(run.incident_id) ?? []), run]);
  const recent = [...byIncident.entries()].reverse().slice(0, all ? 40 : 6);

  return (
    <div className="harness-page">
      <header className="harness-top">
        <div>
          <h2>Autonomous Network Harnesses</h2>
          <p className="muted">Each harness gets the same incident and the same read-only tools, then proposes a diagnosis and a fix.</p>
        </div>
        <button className={adding ? "quiet" : "primary"} onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "+ Register harness"}</button>
      </header>
      {adding && <Register onDone={() => { setAdding(false); load(); }} />}

      <div className="harness-cards">
        {harnesses.map((h) => {
          const mine = runs.filter((r) => r.harness === h.name);
          const done = mine.filter((r) => r.status !== "running");
          const diagnosed = done.filter((r) => r.finding);
          const busy = mine.some((r) => r.status === "running");
          const last = [...mine].reverse().find((r) => r.finding);
          const time = median(diagnosed.map((r) => r.latency_s ?? 0));
          const tools = median(done.map((r) => r.tool_calls));
          const order = first.indexOf(h.name);
          const check = checks[h.name];
          return (
            <section key={h.name} className="harness-card" data-busy={busy}>
              <header>
                <span className="harness-dot" data-state={busy ? "busy" : "idle"} />
                <h3>{h.name}</h3>
                <span className="chip">{h.kind}</span>
                {order === 0 && <span className="chip lead" title="Investigates every new incident first and proposes the fix">Leads</span>}
                {order > 0 && <span className="chip" title="Also investigates every new incident, for comparison">On every incident</span>}
              </header>
              <p className="harness-desc">{h.description}</p>
              <dl className="harness-stats">
                <div><dt>Investigations</dt><dd>{mine.length}</dd></div>
                <div><dt>Diagnosed</dt><dd>{done.length ? `${Math.round((diagnosed.length / done.length) * 100)}%` : "—"}</dd></div>
                <div><dt>Median time</dt><dd>{time != null ? `${time} s` : "—"}</dd></div>
                <div><dt>Tool calls</dt><dd>{tools ?? "—"}</dd></div>
              </dl>
              <AccuracySpark points={trends} harness={h.name} />
              <p className="harness-last">{busy ? "Investigating now…" : last ? <>Last: <b>{last.finding!.fault_class}</b> · {ago(last.started_at)}</> : "No diagnosis yet"}</p>
              <footer>
                {h.name !== "llm" && <button className="ghost" onClick={() => {
                  setChecks({ ...checks, [h.name]: "running" });
                  api(`/api/harnesses/${h.name}/conformance`, { method: "POST" }).then((r) => setChecks((c) => ({ ...c, [h.name]: r })))
                    .catch((e) => setChecks((c) => ({ ...c, [h.name]: { passed: false, cases: [{ problems: [String(e.message ?? e)] }] } })));
                }}>Check conformance</button>}
                {h.kind === "remote" && <button className="ghost danger" onClick={() => api(`/api/harnesses/${h.name}`, { method: "DELETE" }).then(load)}>Remove</button>}
                {check === "running" && <span className="muted">checking…</span>}
                {check && check !== "running" && <span className={check.passed ? "ok" : "bad"} title={check.passed ? "" : check.cases.flatMap((c: any) => c.problems).join("; ")}>
                  {check.passed ? "✓ contract conformant" : "✕ not conformant"}</span>}
              </footer>
            </section>
          );
        })}
      </div>

      {data?.lab.lab_mode && <Leaderboard harnesses={harnesses.map((h) => h.name)} />}

      <section className="investigations">
        <header><h3>Recent investigations</h3><p className="muted">Every harness's verdict on the same incident.</p></header>
        {recent.length === 0 && <p className="muted">None yet. Inject a fault from the Network page to start one.</p>}
        {recent.map(([id, list]) => {
          const incident = incidents.find((i) => i.id === id);
          return (
            <a key={id} href={`#/incidents/${id}`} className="investigation">
              <span className="inv-when">{ago(list[0].started_at)}</span>
              <span className="inv-what"><b>{name(incident?.scope) ?? id}</b><small>{incident ? `${incident.status} · ${id}` : id}</small></span>
              <span className="inv-verdicts">
                {list.map((run) => (
                  <span key={run.id} className="verdict" data-state={run.status === "running" ? "busy" : run.finding ? "found" : "none"}>
                    <em>{run.harness}</em>
                    {run.status === "running" ? "investigating…" : run.finding
                      ? <>{run.finding.fault_class}{run.finding.confidence != null && ` · ${Math.round(run.finding.confidence * 100)}%`}</>
                      : run.status}
                    <small>{run.latency_s != null ? `${run.latency_s} s · ${run.tool_calls} tools` : ""}</small>
                  </span>
                ))}
              </span>
            </a>
          );
        })}
        {byIncident.size > 6 && <button className="ghost" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${byIncident.size}`}</button>}
      </section>
    </div>
  );
}
