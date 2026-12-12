import { useEffect, useState } from "react";
import { api } from "../api";
import type { Harness, Incident, ReplayResult } from "../types";

type Props = {
  harnesses: Harness[];
  incidents: Incident[];
  names?: Record<string, string>;
  notify: (message: string) => void;
  canWrite: boolean;
};

export function HarnessesView({ harnesses, incidents, notify, canWrite, names = {} }: Props) {
  const [selected, setSelected] = useState<string[]>([]);
  const [incident, setIncident] = useState("");
  const [reports, setReports] = useState<any[]>([]);
  const [replay, setReplay] = useState<{ results: ReplayResult[]; comparison: any } | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSelected(harnesses.filter(harness => harness.enabled !== false).map(harness => harness.name));
  }, [harnesses]);

  useEffect(() => {
    if (!incident && incidents.length) setIncident(incidents[0].id);
  }, [incidents, incident]);

  function toggle(name: string) {
    setSelected(current => current.includes(name)
      ? current.filter(item => item !== name)
      : [...current, name]);
  }

  async function conformance() {
    if (busy) return;
    setBusy(true);
    try {
      const next: any[] = [];
      for (const name of selected) {
        try {
          next.push(await api(`/api/harnesses/${encodeURIComponent(name)}/conformance`,
            { method: "POST", body: {} }));
        } catch (error) {
          next.push({ adapter: name, passed: false, cases: [{ name: "request", errors: [String(error)] }] });
        }
      }
      setReports(next);
    } finally {
      setBusy(false);
    }
  }

  async function runReplay() {
    if (busy || !incident) return;
    setBusy(true);
    try {
      setReplay(await api("/api/harness/replay", {
        method: "POST", console: true,
        body: { incident_id: incident, harnesses: selected },
      }));
    } catch (error) {
      notify(String(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <section className="panel">
        <h2>Harness registry</h2>
        <div className="harness-grid">
          {harnesses.map(harness => (
            <label className="harness-option" key={harness.name}>
              <input type="checkbox" checked={selected.includes(harness.name)}
                onChange={() => toggle(harness.name)} />
              <strong>{harness.name}</strong>
              <small>{harness.kind}{harness.owner ? ` · ${harness.owner}` : ""} · {harness.description}</small>
            </label>
          ))}
        </div>
        <div className="controls">
          <button type="button" className="button secondary" onClick={conformance}
            disabled={!canWrite || busy}>
            Run conformance
          </button>
          <span className="chip">{selected.length} selected</span>
        </div>
        {reports.map(report => (
          <div className="report" key={report.adapter}>
            <strong className={report.passed ? "ok" : "bad"}>
              {report.adapter}: {report.passed ? "PASS" : "FAIL"}
            </strong>
            {(report.cases ?? []).map((item: any) => (
              <small key={item.name} className={item.passed ? "ok" : "bad"}>
                {item.name}: {item.passed ? "pass" : (item.errors ?? []).join("; ")}
              </small>
            ))}
          </div>
        ))}
      </section>

      <section className="panel">
        <h2>A/B replay</h2>
        <div className="controls">
          <label>Incident
            <select value={incident} onChange={event => setIncident(event.target.value)}>
              {incidents.map(item => (
                <option key={item.id} value={item.id}>
                  {names[item.scope] ?? item.scope} · {item.status}
                </option>
              ))}
            </select>
          </label>
          <button type="button" className="button primary" onClick={runReplay}
            disabled={!canWrite || busy || !incident}>
            Replay with selected
          </button>
        </div>
        {replay && (
          <>
            <p className="muted">Agreement: {replay.comparison.agreement ? "yes" : "no"} · statuses: {replay.comparison.statuses.join(", ")}</p>
            <table className="table">
              <thead><tr><th>Harness</th><th>Status</th><th>Findings</th><th>Proposals</th><th>Latency</th></tr></thead>
              <tbody>
                {replay.results.map(result => (
                  <tr key={result.harness}>
                    <td>{result.harness}</td>
                    <td>{result.status}</td>
                    <td>{result.findings.length}</td>
                    <td>{result.proposals.map(proposal => proposal.action).join(", ") || "—"}</td>
                    <td>{result.latency_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </div>
  );
}