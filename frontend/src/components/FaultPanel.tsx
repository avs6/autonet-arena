// The lab tools behind the Network page's side nav: fault injection (pick a fault for the
// C-RAN in view, inject it, see what is active and when it reverts) and chaos programs with
// scored runs. Faults change the lab only; incidents still open from telemetry.
import { useEffect, useState } from "react";
import { ago, api, Entity, useLive } from "../store";
import { cranOf } from "./Story";

type Fault = { id: string; name: string; layer: string; target_kind: string; description: string; targets: string[] };
type Injection = { id: string; run_id: string; fault: string; target: string; injected_at: string; expires: number; cleared_at: string | null; error: string | null };

const REVERT = [
  { s: 120, label: "after 2 min" }, { s: 300, label: "after 5 min" }, { s: 600, label: "after 10 min" }, { s: 1800, label: "after 30 min" },
];

export function useLabRuns() {
  const { data } = useLive();
  const [runs, setRuns] = useState<any[]>([]);
  const refresh = () => { api("/api/lab/runs").then(setRuns).catch(() => {}); };
  useEffect(refresh, [data?.lab.active_faults, data?.lab.program_running, data?.topology?.rev]);
  return { runs, refresh };
}

export function FaultBar({ cranId, cranOf, onDone }: { cranId?: string; cranOf: (id?: string) => string | undefined; onDone?: () => void }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const name = (id: string) => entities.find((e: Entity) => e.id === id)?.name ?? id;
  const [catalog, setCatalog] = useState<{ layers: string[]; faults: Fault[] } | null>(null);
  const [faultId, setFaultId] = useState("");
  const [target, setTarget] = useState("");
  const [ttl, setTtl] = useState(300);
  const [busy, setBusy] = useState(false);
  const { runs, refresh } = useLabRuns();
  useEffect(() => { api("/api/lab/catalog").then(setCatalog).catch(() => {}); }, [data?.topology?.rev]);

  if (data && !data.lab.lab_mode) {
    return <section className="fault-bar"><p className="muted">Fault injection is off. An admin can turn on lab mode in <a href="#/settings/system">Settings</a>.</p></section>;
  }
  // Targets in the C-RAN in view first; shared core targets (no C-RAN) are always offered.
  const inView = (t: string) => !cranOf(t) || cranOf(t) === cranId;
  const faults = (catalog?.faults ?? []).filter((f) => f.targets.some(inView));
  const fault = faults.find((f) => f.id === faultId) ?? faults[0];
  const targets = fault ? fault.targets.filter(inView) : [];
  const chosen = targets.includes(target) ? target : targets[0];
  const active: Injection[] = runs.flatMap((run) => run.injections.filter((i: Injection) => !i.cleared_at && !i.error));
  const inject = () => {
    if (!fault || !chosen) return;
    setBusy(true);
    api("/api/lab/inject", { method: "POST", json: { fault: fault.id, target: chosen, ttl_s: ttl } }).then(() => { refresh(); onDone?.(); }).catch(() => {}).finally(() => setBusy(false));
  };
  return (
    <section className="fault-bar">
      <div className="fault-head">
        <div>
          <p className="eyebrow fault-eyebrow">Lab · fault injection</p>
          <h2>Break something in {name(cranId ?? "") || "the network"}</h2>
          <p className="muted">The fault changes the real containers or links. Nothing tells the Autonomous Network Harness: telemetry has to notice it, open an incident, and the harness has to find it.</p>
        </div>
      </div>
      <div className="fault-form">
        <label>Fault
          <select value={fault?.id ?? ""} onChange={(e) => { setFaultId(e.target.value); setTarget(""); }}>
            {catalog?.layers.map((layer) => (
              <optgroup key={layer} label={layer}>
                {faults.filter((f) => f.layer === layer).map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </optgroup>
            ))}
          </select>
        </label>
        <label>Target
          <select value={chosen ?? ""} onChange={(e) => setTarget(e.target.value)}>
            {targets.map((t) => <option key={t} value={t}>{name(t)}</option>)}
          </select>
        </label>
        <label>Lab reverts it
          <select value={ttl} onChange={(e) => setTtl(+e.target.value)}>
            {REVERT.map((r) => <option key={r.s} value={r.s}>{r.label}</option>)}
          </select>
        </label>
        <button className="inject-btn" disabled={busy || !chosen || active.some((i) => i.target === chosen)} onClick={inject}>
          {busy ? "Injecting…" : "Inject fault"}
        </button>
      </div>
      {fault && <p className="fault-desc"><code>{fault.id}</code> {fault.description}</p>}
      <ActiveFaults />
    </section>
  );
}

export function useActiveFaults() {
  const { runs, refresh } = useLabRuns();
  const active: Injection[] = runs.flatMap((run) => run.injections.filter((i: Injection) => !i.cleared_at && !i.error));
  return { active, refresh };
}

/** What is broken right now, since when, and when the lab undoes it. */
export function ActiveFaults({ compact, site }: { compact?: boolean; site?: string }) {
  const { data } = useLive();
  const { active: all, refresh } = useActiveFaults();
  const entities = data?.topology?.entities ?? [];
  // With a site: only faults in that C-RAN, plus core-wide ones that affect every site.
  const active = site ? all.filter((i) => !cranOf(entities, i.target) || cranOf(entities, i.target) === site) : all;
  const name = (id: string) => data?.topology?.entities.find((e: Entity) => e.id === id)?.name ?? id;
  if (!active.length) return null;
  return (
    <ul className={`active-faults ${compact ? "compact" : ""}`}>
      {active.map((i) => {
        const left = Math.max(0, Math.round(i.expires - Date.now() / 1000));
        return (
          <li key={i.id}>
            <span className="indicator" data-state="fault">{compact ? "Injected fault" : i.fault}</span>
            <span>{compact ? <><code>{i.fault}</code> on </> : "on "}<b>{name(i.target)}</b></span>
            <span className="muted">injected {ago(i.injected_at)} · lab reverts it in {left >= 60 ? `${Math.floor(left / 60)} min ${left % 60} s` : `${left} s`} unless fixed first</span>
            <button className="quiet" onClick={() => api(`/api/lab/clear/${i.id}`, { method: "POST" }).then(refresh)}>Revert now</button>
          </li>
        );
      })}
    </ul>
  );
}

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

/** Chaos programs, scripted scenarios and the scored runs (answer key revealed once a run ends). */
export function LabPrograms({ onDone }: { onDone?: () => void }) {
  const started = () => { refresh(); onDone?.(); };
  const { data } = useLive();
  const { runs, refresh } = useLabRuns();
  const [scenarios, setScenarios] = useState<string[]>([]);
  const [chaos, setChaos] = useState({ seed: 42, duration_s: 600, mean_interval_s: 90, ttl_s: 120 });
  const [report, setReport] = useState<string | null>(null);
  useEffect(() => { api("/api/lab/scenarios").then(setScenarios).catch(() => {}); }, []);
  if (data && !data.lab.lab_mode) return null;
  return (
    <section className="programs">
      <p className="muted">Inject many faults on a schedule, then end the run to score the harness against the answer key.</p>
      <h4>Chaos</h4>
      <div className="row">
        {(["seed", "duration_s", "mean_interval_s", "ttl_s"] as const).map((key) => (
          <label key={key} className="muted">{key} <input type="number" value={chaos[key]} onChange={(e) => setChaos({ ...chaos, [key]: +e.target.value })} /></label>
        ))}
        <button disabled={data?.lab.program_running} onClick={() => api("/api/lab/chaos", { method: "POST", json: chaos }).then(started).catch(() => {})}>Start chaos</button>
      </div>
      <h4>Scenarios</h4>
      <div className="row">
        {scenarios.map((name) => (
          <button key={name} disabled={data?.lab.program_running} onClick={() => api(`/api/lab/scenario/${name}`, { method: "POST" }).then(started).catch(() => {})}>{name}</button>
        ))}
      </div>
      <h4>Runs</h4>
      <table>
        <thead><tr><th>Run</th><th>Kind</th><th>Started</th><th>Faults</th><th /></tr></thead>
        <tbody>{runs.map((run) => (
          <tr key={run.id}>
            <td><code title={run.id}>…{run.id.slice(-9)}</code></td><td>{run.kind}{run.params?.scenario ? ` · ${run.params.scenario}` : ""}</td><td>{ago(run.started_at)}</td>
            <td>{run.injections.length}</td>
            <td>{run.ended_at
              ? <button onClick={() => setReport(report === run.id ? null : run.id)}>{report === run.id ? "Hide report" : "Report"}</button>
              : <button onClick={() => api(`/api/lab/runs/${run.id}/end`, { method: "POST" }).then(refresh)}>End run and score</button>}</td>
          </tr>))}</tbody>
      </table>
      {report && <Report runId={report} />}
    </section>
  );
}
