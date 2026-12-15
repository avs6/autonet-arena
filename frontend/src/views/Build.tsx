import { useEffect, useState } from "react";
import { ago, api, useLive } from "../store";

type Cran = { id: string; gnbs: number; ues_per_gnb: number };
type Spec = { name: string; city: string; crans: Cran[]; [key: string]: any };

export default function Build() {
  const { data } = useLive();
  const [specs, setSpecs] = useState<string[]>([]);
  const [spec, setSpec] = useState<Spec | null>(null);
  const [plan, setPlan] = useState<any>(null);
  const [revisions, setRevisions] = useState<any[]>([]);
  useEffect(() => {
    api("/api/topology/specs").then(setSpecs).catch(() => {});
    api("/api/topology/revisions").then(setRevisions).catch(() => {});
  }, [data?.topology?.rev]);
  useEffect(() => { if (!spec) setSpec(data?.topology?.spec ?? null); }, [data?.topology?.rev]);
  const load = (name: string) => api(`/api/topology/specs/${name}`).then((r) => { setSpec(r.spec); setPlan(null); });
  const update = (index: number, key: keyof Cran, value: any) => {
    if (!spec) return;
    setSpec({ ...spec, crans: spec.crans.map((c, i) => (i === index ? { ...c, [key]: value } : c)) });
    setPlan(null);
  };
  const job = data?.job;
  const running = job?.state === "running";
  return (
    <div className="build">
      <h2>Build the network</h2>
      <section className="card">
        <div className="row">
          <span>Start from</span>
          {specs.map((name) => <button key={name} onClick={() => load(name)}>{name}</button>)}
        </div>
        {spec ? (
          <>
            <div className="row">
              <label>Name <input value={spec.name} onChange={(e) => setSpec({ ...spec, name: e.target.value })} /></label>
              <label>City <input value={spec.city} disabled /></label>
            </div>
            <table>
              <thead><tr><th>C-RAN</th><th>gNodeBs</th><th>UEs per gNodeB</th><th>UEs</th><th /></tr></thead>
              <tbody>{spec.crans.map((cran, index) => (
                <tr key={index}>
                  <td><input value={cran.id} onChange={(e) => update(index, "id", e.target.value)} /></td>
                  <td><input type="number" min={1} max={6} value={cran.gnbs} onChange={(e) => update(index, "gnbs", +e.target.value)} /></td>
                  <td><input type="number" min={1} max={60} value={cran.ues_per_gnb} onChange={(e) => update(index, "ues_per_gnb", +e.target.value)} /></td>
                  <td>{cran.gnbs * cran.ues_per_gnb}</td>
                  <td><button className="ghost" onClick={() => { setSpec({ ...spec, crans: spec.crans.filter((_, i) => i !== index) }); setPlan(null); }}>Remove</button></td>
                </tr>))}</tbody>
            </table>
            <div className="row">
              <button onClick={() => { setSpec({ ...spec, crans: [...spec.crans, { id: `cran-${spec.crans.length + 1}`, gnbs: 1, ues_per_gnb: 4 }] }); setPlan(null); }}>Add C-RAN</button>
              <span className="spacer" />
              <button onClick={() => api("/api/topology/plan", { method: "POST", json: spec }).then(setPlan)}>Plan</button>
              <button className="primary" disabled={!plan || running}
                      onClick={() => api("/api/topology/apply", { method: "POST", json: spec })}>Apply</button>
            </div>
          </>
        ) : <p className="muted">Pick a starting spec.</p>}
      </section>
      {plan && (
        <section className="card">
          <h3>Plan</h3>
          <p>{plan.counts.cran} C-RANs · {plan.counts.gnb} gNodeBs · {plan.ues} UEs</p>
          <div className="columns">
            {(["create", "recreate", "remove"] as const).map((key) => (
              <div key={key} className="column"><b>{key} ({plan.containers[key].length})</b>
                <ul>{plan.containers[key].map((c: string) => <li key={c}><code>{c}</code></li>)}</ul></div>
            ))}
            <div className="column"><b>Entities</b><p>+{plan.entities.added?.length ?? 0} / −{plan.entities.removed?.length ?? 0} / ~{plan.entities.changed?.length ?? 0}</p></div>
          </div>
        </section>
      )}
      {job && (
        <section className="card">
          <h3>Job {job.id} · {job.kind} · {job.state}</h3>
          {job.error && <p className="bad">{job.error}</p>}
          <ol className="joblog">{job.events.map((e: any, i: number) => <li key={i}><time>{new Date(e.at).toLocaleTimeString()}</time> {e.message}</li>)}</ol>
        </section>
      )}
      <section className="card">
        <h3>Revisions</h3>
        <table><tbody>{[...revisions].reverse().map((r) => (
          <tr key={r.rev} className={r.rev === data?.topology?.rev ? "current" : ""}><td>rev {r.rev}</td><td>{r.name}</td><td>{r.crans} C-RANs</td><td>{ago(r.saved_at)}</td></tr>
        ))}</tbody></table>
        <button className="danger" disabled={running} onClick={() => confirm("Remove every lab container and network?") && api("/api/lab/down", { method: "POST" })}>Tear down the lab</button>
      </section>
    </div>
  );
}
