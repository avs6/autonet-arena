import { useEffect, useState } from "react";
import { ago, api, useLive } from "../store";

type Fault = { id: string; name: string; layer: string; target_kind: string; description: string; targets: string[] };

function Report({ runId }: { runId: string }) {
  const [report, setReport] = useState<any>(null);
  useEffect(() => { api(`/api/lab/runs/${runId}/report`).then(setReport).catch(() => setReport(null)); }, [runId]);
  if (!report) return null;
  const s = report.summary;
  return (
    <div className="report">
      <div className="kpis">
        <div><b>{s.detected}/{s.injected}</b><span>detected</span></div>
        <div><b>{s.false_positives}</b><span>false positives</span></div>
        <div><b>{s.mean_detect_s ?? "—"} s</b><span>mean detect</span></div>
        <div><b>{s.mean_diagnose_s ?? "—"} s</b><span>mean diagnose</span></div>
        <div><b>{s.rca ?? "—"}</b><span>RCA score</span></div>
        <div><b>{s.action_correct ?? "—"}</b><span>action correct</span></div>
        <div><b>{s.mean_mttr_s ?? "—"} s</b><span>mean MTTR</span></div>
      </div>
      <table>
        <thead><tr><th>Fault</th><th>Target</th><th>Detected</th><th>Detect s</th><th>Finding</th><th>RCA</th><th>Action</th><th>MTTR s</th></tr></thead>
        <tbody>{report.injections.map((row: any) => (
          <tr key={row.injection} className={row.detected ? "" : "bad"}>
            <td>{row.fault}</td><td><code>{row.target}</code></td><td>{row.detected ? "yes" : "no"}</td><td>{row.detect_s ?? ""}</td>
            <td>{row.finding ? `${row.finding.fault_class} @ ${row.finding.root_entity}` : ""}</td><td>{row.rca ?? ""}</td>
            <td>{row.action ?? ""} {row.action_correct ? "✓" : ""}</td><td>{row.mttr_s ?? ""}</td>
          </tr>))}</tbody>
      </table>
      {Object.entries(s.per_harness).map(([name, v]: any) => <p key={name}>Harness <b>{name}</b>: RCA {v.rca} over {v.runs} incidents</p>)}
      {report.false_positives.length > 0 && <p className="bad">False positives: {report.false_positives.map((f: any) => f.incident).join(", ")}</p>}
    </div>
  );
}

export default function Lab() {
  const { data } = useLive();
  const [catalog, setCatalog] = useState<{ layers: string[]; faults: Fault[] } | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [targets, setTargets] = useState<Record<string, string>>({});
  const [ttl, setTtl] = useState(300);
  const [chaos, setChaos] = useState({ seed: 42, duration_s: 600, mean_interval_s: 90, ttl_s: 120 });
  const [report, setReport] = useState<string | null>(null);
  const refresh = () => { api("/api/lab/runs").then(setRuns).catch(() => {}); };
  useEffect(() => {
    api("/api/lab/catalog").then(setCatalog).catch(() => {});
    api("/api/lab/scenarios").then(setScenarios).catch(() => {});
  }, [data?.topology?.rev]);
  useEffect(refresh, [data?.lab.active_faults, data?.lab.program_running]);
  if (data && !data.lab.lab_mode) return <div className="empty">Lab mode is off. An admin can turn it on in <a href="#/settings">Settings</a>.</div>;
  const active = runs.flatMap((run) => run.injections.filter((i: any) => !i.cleared_at && !i.error));
  const inject = (fault: Fault) => api("/api/lab/inject", { method: "POST", json: { fault: fault.id, target: targets[fault.id] ?? fault.targets[0], ttl_s: ttl } }).then(refresh);
  return (
    <div className="lab">
      <h2>Lab: faults, chaos and scoring</h2>
      <p className="muted">Faults change the lab only. Incidents open from telemetry, and the answer key is shown here after a run ends.</p>
      <section className="card">
        <h3>Active faults</h3>
        {active.length ? (
          <table><tbody>{active.map((i: any) => (
            <tr key={i.id}><td>{i.fault}</td><td><code>{i.target}</code></td><td>{ago(i.injected_at)}</td>
              <td>clears in {Math.max(0, Math.round(i.expires - Date.now() / 1000))} s</td>
              <td><button onClick={() => api(`/api/lab/clear/${i.id}`, { method: "POST" }).then(refresh)}>Clear</button></td></tr>
          ))}</tbody></table>
        ) : <p className="muted">None.</p>}
        {active.length > 1 && <button onClick={() => api("/api/lab/clear-all", { method: "POST" }).then(refresh)}>Clear all</button>}
      </section>
      <section className="card">
        <h3>Fault catalog <label className="muted"> TTL <input type="number" value={ttl} onChange={(e) => setTtl(+e.target.value)} /> s</label></h3>
        {catalog?.layers.map((layer) => (
          <div key={layer} className="layer">
            <h4>{layer}</h4>
            {catalog.faults.filter((f) => f.layer === layer).map((fault) => (
              <div key={fault.id} className="fault">
                <div><b>{fault.name}</b> <code>{fault.id}</code><div className="muted">{fault.description}</div></div>
                <select value={targets[fault.id] ?? fault.targets[0]} onChange={(e) => setTargets({ ...targets, [fault.id]: e.target.value })}>
                  {fault.targets.map((t) => <option key={t} value={t}>{data?.topology?.entities.find((e) => e.id === t)?.name ?? t}</option>)}
                </select>
                <button className="fault-btn" disabled={!fault.targets.length} onClick={() => inject(fault)}>Inject</button>
              </div>
            ))}
          </div>
        ))}
      </section>
      <section className="card">
        <h3>Programs</h3>
        <div className="row">
          {(["seed", "duration_s", "mean_interval_s", "ttl_s"] as const).map((key) => (
            <label key={key}>{key} <input type="number" value={chaos[key]} onChange={(e) => setChaos({ ...chaos, [key]: +e.target.value })} /></label>
          ))}
          <button disabled={data?.lab.program_running} onClick={() => api("/api/lab/chaos", { method: "POST", json: chaos }).then(refresh)}>Start chaos</button>
        </div>
        <div className="row">
          {scenarios.map((name) => (
            <button key={name} disabled={data?.lab.program_running}
                    onClick={() => api(`/api/lab/scenario/${name}`, { method: "POST" }).then(refresh)}>{name}</button>
          ))}
        </div>
      </section>
      <section className="card">
        <h3>Runs</h3>
        <table>
          <thead><tr><th>Run</th><th>Kind</th><th>Started</th><th>Faults</th><th /></tr></thead>
          <tbody>{runs.map((run) => (
            <tr key={run.id}>
              <td><code>{run.id}</code></td><td>{run.kind}{run.params?.scenario ? ` · ${run.params.scenario}` : ""}</td><td>{ago(run.started_at)}</td>
              <td>{run.injections.length}</td>
              <td>{run.ended_at
                ? <button onClick={() => setReport(report === run.id ? null : run.id)}>{report === run.id ? "Hide report" : "Report"}</button>
                : <button onClick={() => api(`/api/lab/runs/${run.id}/end`, { method: "POST" }).then(refresh)}>End run</button>}</td>
            </tr>))}</tbody>
        </table>
        {report && <Report runId={report} />}
      </section>
    </div>
  );
}
