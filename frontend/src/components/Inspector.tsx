import { Fragment } from "react";
import { ago, historyOf, MARK, statusOf, useEntity, useLive } from "../store";

function Sparkline({ values, max }: { values: (number | null)[]; max?: number }) {
  const points = values.map((v, i) => [i, v] as const).filter(([, v]) => v != null) as [number, number][];
  if (points.length < 2) return <span className="muted">collecting…</span>;
  const top = max ?? Math.max(...points.map(([, v]) => v), 1);
  const path = points.map(([i, v], n) => `${n ? "L" : "M"}${(i / (values.length - 1)) * 160},${30 - (v / top) * 28}`).join(" ");
  return <svg className="spark" viewBox="0 0 160 32"><path d={path} /></svg>;
}

const SHOWN = ["running", "ng_up", "healthy", "expected", "tunnels", "latency_ms", "pfcp_peers", "sessions", "route_ok", "reject"];

export default function Inspector({ id, onClose }: { id: string; onClose: () => void }) {
  const { data } = useLive();
  const entity = useEntity(id);
  if (!entity) return null;
  const signal = data?.signals[id];
  const state = statusOf(signal);
  const incidents = (data?.incidents ?? []).filter((incident) => incident.entities.includes(id) || incident.scope === id);
  const series = historyOf(id);
  return (
    <aside className="inspector">
      <header>
        <div><h3>{entity.name}</h3><code>{entity.id}</code> <span className="muted">{entity.kind}</span></div>
        <button className="ghost" onClick={onClose}>×</button>
      </header>
      <section>
        <h4>Live signal <span className="muted">{signal?.as_of ? ago(signal.as_of) : "no data"}</span></h4>
        <div className={`state ${state}`}>{MARK[state]} {state}</div>
        <dl>
          {SHOWN.filter((key) => (signal as any)?.[key] !== undefined && (signal as any)?.[key] !== null).map((key) => (
            <Fragment key={key}><dt>{key}</dt><dd>{String((signal as any)[key])}</dd></Fragment>
          ))}
        </dl>
        {signal?.symptoms?.length ? <p className="symptoms">Symptoms: {signal.symptoms.join(", ")}</p> : null}
        {entity.kind === "ue_block" && (
          <>
            <h4>Healthy fraction</h4><Sparkline values={series.map((s) => s.healthy)} max={1} />
            <h4>Median latency (ms)</h4><Sparkline values={series.map((s) => s.latency)} />
            <table className="ues">
              <thead><tr><th>IMSI</th><th>IP</th><th>Probe</th><th>ms</th></tr></thead>
              <tbody>{(signal?.ues ?? []).map((ue) => (
                <tr key={ue.imsi} className={ue.status === "healthy" ? "" : "bad"}>
                  <td><code>…{ue.imsi.slice(-5)}</code></td><td>{ue.ip ?? "—"}</td><td>{ue.status}</td><td>{ue.latency_ms ?? "—"}</td>
                </tr>))}</tbody>
            </table>
          </>
        )}
      </section>
      <section>
        <h4>Attributes</h4>
        <dl>{Object.entries(entity.attrs).filter(([k]) => !["imsis", "cidrs"].includes(k)).map(([k, v]) => (
          <Fragment key={k}><dt>{k}</dt><dd><code>{String(v)}</code></dd></Fragment>
        ))}</dl>
      </section>
      <section>
        <h4>Incidents touching this</h4>
        {incidents.length ? incidents.slice(-5).reverse().map((incident) => (
          <a key={incident.id} className={`incident-link ${incident.status}`} href={`#/incidents/${incident.id}`}>
            {incident.status === "open" ? "● " : ""}{incident.id} · {ago(incident.opened_at)}
          </a>
        )) : <p className="muted">None.</p>}
      </section>
    </aside>
  );
}
