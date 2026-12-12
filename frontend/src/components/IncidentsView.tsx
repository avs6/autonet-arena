import { useState } from "react";

import { api } from "../api";
import type { AssuranceState } from "../types";

type Props = {
  state: AssuranceState | null;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  canWrite: boolean;
  userName?: string | null;
  names: Record<string, string>;
};

export function IncidentsView({ state, refresh, notify, canWrite, userName, names }: Props) {
  const [showClosed, setShowClosed] = useState(false);
  if (!state) return <p className="muted">Loading incidents…</p>;
  const actor = userName || "arena-operator";
  const visible = state.incidents.filter(incident => showClosed || incident.status === "open");
  const closed = state.incidents.length - state.incidents.filter(
    incident => incident.status === "open").length;

  async function act(path: string, method: string, body: unknown) {
    try {
      await api(path, { method, body, console: true });
      await refresh();
    } catch (error) {
      notify(String(error));
    }
  }

  const open = state.incidents.filter(incident => incident.status === "open").length;
  return (
    <div className="stack">
      {canWrite && (
      <section className="panel controls">
        <label>Autonomy
          <select value={state.autonomy.default_level}
            onChange={event => act("/api/assurance/autonomy", "PUT",
              { default_level: Number(event.target.value) })}>
            <option value={3}>L3 · human approves</option>
            <option value={4}>L4 · certified auto</option>
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={state.autonomy.two_person}
            onChange={event => act("/api/assurance/autonomy", "PUT",
              { two_person: event.target.checked })} />
          Two-person approval
        </label>
        <button type="button" className="button secondary"
          onClick={() => act("/api/assurance/kill-switch", "POST",
            { engage: !state.autonomy.kill_switch })}>
          {state.autonomy.kill_switch ? "Release kill switch" : "Engage kill switch"}
        </button>
        <span className="chip">
          {open} open · chaos {state.chaos.running ? "on" : "off"} · L{state.autonomy.default_level}
          {state.autonomy.kill_switch ? " · KILL" : ""}
        </span>
      </section>
      )}

      <section className="panel controls">
        <label className="check">
          <input type="checkbox" checked={showClosed}
            onChange={event => setShowClosed(event.target.checked)} />
          Show closed incidents ({closed})
        </label>
        <span className="chip">{open} open now</span>
        <span className="muted small">Use <strong>Inject fault</strong> in the header (or click a gNodeB in Topology).</span>
      </section>
      {!canWrite && <p className="chip">read-only session</p>}

      {visible.length === 0 && (
        <section className="panel"><p className="muted">
          {showClosed ? "No incidents yet." : "No open incidents."}
        </p></section>
      )}
      {visible.map(incident => {
        const proposals = state.proposals.filter(proposal => proposal.incident_id === incident.id);
        const score = incident.scorecard ?? {};
        return (
          <article className="panel incident" key={incident.id}>
            <header className="incident-head">
              <div>
                <strong>{names[incident.scope] ?? incident.scope}</strong>
                {names[incident.scope] && <span className="mono muted small"> {incident.scope}</span>}
                <span className="muted"> · {incident.status} · opened {new Date(incident.opened_at).toLocaleTimeString()}</span>
              </div>
              <span className="chip">{incident.symptoms.length} symptoms</span>
            </header>
            <div className="score-row">
              <span>Detect {score.detect_s == null ? "—" : `${Number(score.detect_s).toFixed(1)} s`}</span>
              <span>RCA {score.rca_correct ? "correct" : score.rca_correct === false ? "wrong" : "—"}</span>
              <span>Action {score.action_correct ? "correct" : score.action_correct === false ? "wrong" : "—"}</span>
              <span>MTTR {score.mttr_s == null ? "—" : `${Number(score.mttr_s).toFixed(1)} s`}</span>
            </div>
            <p className="muted">
              {incident.symptoms.map(symptom =>
                `${symptom.type}:${names[symptom.entity_id] ?? symptom.entity_id}`).join(" · ")}
            </p>
            {proposals.map(proposal => (
              <div className="proposal" key={proposal.id}>
                <span>{proposal.action} · {proposal.state}{proposal.detail ? ` · ${proposal.detail}` : ""}
                  {state.autonomy.two_person && proposal.approvals && proposal.approvals.length > 0
                    ? ` · approval ${proposal.approvals.length}/2` : ""}</span>
                {proposal.state === "awaiting_approval" && canWrite && (
                  <>
                    <button type="button" className="button primary"
                      onClick={() => act(`/api/assurance/proposals/${proposal.id}/approve`,
                        "POST", { user: actor })}>Approve</button>
                    <button type="button" className="button secondary"
                      onClick={() => act(`/api/assurance/proposals/${proposal.id}/decline`,
                        "POST", { user: actor, reason: "declined in Arena console" })}>
                      Decline
                    </button>
                  </>
                )}
              </div>
            ))}
            {canWrite && incident.status === "open" && String(incident.scope).startsWith("gnb-") && (
              <button type="button" className="button secondary"
                onClick={() => act(`/api/assurance/incidents/${incident.id}/proposals`, "POST",
                  { action: "restart_gnb", params: { target: incident.scope } })}>
                Propose restart gNodeB
              </button>
            )}
            {canWrite && incident.status === "open" && String(incident.scope).startsWith("cran-") && (
              <button type="button" className="button secondary"
                onClick={() => act(`/api/assurance/incidents/${incident.id}/proposals`, "POST",
                  { action: "restore_route", params: { target: incident.scope } })}>
                Propose restore N6 route
              </button>
            )}
          </article>
        );
      })}
    </div>
  );
}