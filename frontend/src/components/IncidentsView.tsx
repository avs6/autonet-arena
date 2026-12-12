import { useState } from "react";

import { api } from "../api";
import type { AssuranceState, Fault, FaultTarget } from "../types";

type Props = {
  state: AssuranceState | null;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  canWrite: boolean;
  userName?: string | null;
  faults: Fault[];
  targets: FaultTarget[];
  names: Record<string, string>;
};

export function IncidentsView({ state, refresh, notify, canWrite, userName,
                               faults, targets, names }: Props) {
  const [faultId, setFaultId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [ttl, setTtl] = useState(60);
  const [showClosed, setShowClosed] = useState(false);
  if (!state) return <p className="muted">Loading incidents…</p>;
  const actor = userName || "arena-operator";
  const defaultFaultId = faults.find(item => item.id === "gnb-down")?.id ?? faults[0]?.id ?? "";
  const fault = faults.find(item => item.id === (faultId || defaultFaultId)) ?? faults[0];
  const compatible = targets.filter(item => item.kind === fault?.target_kind);
  const target = compatible.find(item => item.id === targetId) ?? compatible[0];
  const active = (state.chaos.injections ?? []).filter(item => !item.cleared_at);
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

  async function inject() {
    if (!fault || !target) return;
    await act("/api/assurance/chaos/start", "POST", {
      seed: Math.floor(Math.random() * 100000),
      mean_interval_s: 3600,
      ttl_s: ttl,
      max_concurrent: 1,
      faults: [fault.id],
      targets: [target.id],
      once: true,
    });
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

      <section className="panel fault-panel">
        <div className="fault-head">
          <h2>Inject a fault</h2>
          <span className={`chip ${state.chaos.running ? "live" : ""}`}>
            {state.chaos.running ? `active · ${state.chaos.active} injection(s)` : "idle"}
          </span>
        </div>
        <div className="fault-row">
          <label>Fault
            <select value={fault?.id ?? ""} disabled={!canWrite || faults.length === 0}
              onChange={event => setFaultId(event.target.value)}>
              {["cell", "site", "region"].map(kind => (
                <optgroup key={kind}
                  label={kind === "cell" ? "Cell and core" : kind === "site" ? "Site" : "Region"}>
                  {faults.filter(item => item.target_kind === kind).map(item => (
                    <option value={item.id} key={item.id}>{item.name}</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </label>
          <label>Target
            <select value={target?.id ?? ""} disabled={!canWrite || compatible.length === 0}
              onChange={event => setTargetId(event.target.value)}>
              {compatible.map(item => (
                <option value={item.id} key={item.id}>
                  {item.name}{item.kind === "region" ? "" : ` (${item.id})`}
                </option>
              ))}
            </select>
          </label>
          <label>Clear after (s)
            <input type="number" min={5} max={900} value={ttl}
              disabled={!canWrite}
              onChange={event => setTtl(Number(event.target.value))} />
          </label>
          <button type="button" className="button primary" disabled={!canWrite || !fault || !target}
            onClick={inject}>Inject fault</button>
          <button type="button" className="button secondary" disabled={!canWrite}
            onClick={() => act("/api/assurance/chaos/stop", "POST", {})}>Clear faults</button>
        </div>
        <p className="muted small">
          Injects one fault on the chosen target and clears it after the TTL. The lane turns red in
          Topology and Services, and the incident appears below with its scorecard.
        </p>
        {active.length > 0 && (
          <p className="fault-active">
            {active.map(item => {
              const label = faults.find(entry => entry.id === item.fault)?.name ?? item.fault;
              return `${label} on ${names[item.target] ?? item.target}`;
            }).join(" · ")}
          </p>
        )}
      </section>

      <section className="panel controls">
        <label className="check">
          <input type="checkbox" checked={showClosed}
            onChange={event => setShowClosed(event.target.checked)} />
          Show closed incidents ({closed})
        </label>
        <span className="chip">{open} open now</span>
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