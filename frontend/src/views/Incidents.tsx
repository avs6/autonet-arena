import { useEffect, useState } from "react";
import IncidentReport from "../components/IncidentReport";
import Ladder from "../components/Ladder";
import Replay, { useReplay } from "../components/Replay";
import { ago, api, useEntity, useLive } from "../store";

function Name({ id }: { id: string }) {
  const entity = useEntity(id);
  return <span title={id}>{entity?.name ?? id}</span>;
}

const KIND_CLASS: Record<string, string> = {
  opened: "fault", symptom: "fault", scope: "fault", harness_started: "agent", tool: "agent", finding: "agent",
  harness_done: "agent", harness_failed: "agent", proposal: "agent", proposal_rejected: "agent",
  approval: "human", declined: "human", alarm: "human", note: "human", action: "action", verify: "action", resolved: "ok", closed: "ok",
};

function describe(event: any): string {
  switch (event.kind) {
    case "opened": return "Incident opened from telemetry";
    case "alert": return event.state === "sent" ? "Approval alert sent" : `Approval alert failed — ${event.detail}`;
    case "note": return `${event.user}${event.by ? ` (signed in as ${event.by})` : ""}: ${event.text}`;
    case "alarm": return `${event.user}${event.by ? ` (signed in as ${event.by})` : ""} ${event.state === "cleared_by_person" ? "cleared" : event.state} the ${event.type} alarm on ${event.entity_id}, through ${event.system}`;
    case "symptom": return `${event.type} on ${event.entity_id} — ${event.state}${event.detail ? `: ${event.detail}` : ""}`;
    case "scope": return `Scope widened to ${event.scope}`;
    case "harness_started": return `Harness ${event.harness} started`;
    case "tool": return `${event.harness} → ${event.tool}(${Object.values(event.params ?? {}).join(", ")}) · ${event.status}`;
    case "finding": return `${event.harness}: ${event.finding?.fault_class} at ${event.finding?.root_entity} (${Math.round((event.finding?.confidence ?? 0) * 100)}%) — ${event.summary}`;
    case "harness_done": return `${event.harness} finished: ${event.status} — ${event.summary}`;
    case "harness_failed": return `${event.harness} failed: ${event.error}`;
    case "proposal": return `Proposed ${event.action}(${event.target}) by ${event.source}`;
    case "proposal_rejected": return `Proposal refused: ${event.error}`;
    case "approval": return `Approved by ${event.user} (${event.count} of ${event.needed})`;
    case "declined": return `Declined by ${event.user}${event.reason ? `: ${event.reason}` : ""}`;
    case "action": return `Action ${event.action}(${event.target}) ${event.state}${event.by ? ` by ${event.by}` : ""}${event.detail ? ` — ${event.detail}` : ""}`;
    case "verify": return `Verification: ${event.state}${event.detail ? ` — ${event.detail}` : ""}`;
    case "resolved": return "All symptoms cleared — resolved";
    case "closed": return `Closed${event.resolution ? `: ${event.resolution}` : ""}`;
    default: return event.kind;
  }
}

function Decision({ incidentId }: { incidentId: string }) {
  const { data, user } = useLive();
  const incident = data?.incidents.find((i) => i.id === incidentId);
  const proposals = (data?.proposals ?? []).filter((p) => p.incident_id === incidentId);
  const needed = data?.policy.two_person ? 2 : 1;
  const [reason, setReason] = useState("");
  const [harness, setHarness] = useState("llm");
  if (!incident) return null;
  const finding = incident.finding;
  return (
    <aside className="decision">
      <h3>Decision</h3>
      <section>
        <h4>Finding</h4>
        {finding ? (
          <div className="finding">
            <div className="fault-class">{finding.fault_class}</div>
            <div>at <b><Name id={finding.root_entity} /></b> · {Math.round(finding.confidence * 100)}% · by {finding.harness}</div>
            <p>{finding.summary}</p>
            <div className="muted">evidence: {(finding.evidence_refs ?? []).map((ref: string) => <code key={ref}>{ref} </code>)}</div>
          </div>
        ) : <p className="muted">No diagnosis yet.</p>}
      </section>
      <section>
        <h4>Proposals</h4>
        {proposals.length ? proposals.map((p) => (
          <div key={p.id} className={`proposal ${p.state}`}>
            <div><b>{p.action}</b> on <Name id={p.target} /></div>
            <div className="muted">from {p.source} · {p.state}{p.state === "awaiting_approval" ? ` · ${p.approvals.length} of ${needed} approvals` : ""}</div>
            {p.detail && <div className="muted">{p.detail}</div>}
            {p.state === "awaiting_approval" && (
              <div className="row">
                <button className="primary" disabled={p.approvals.includes(user?.name ?? "")}
                        onClick={() => api(`/api/proposals/${p.id}/approve`, { method: "POST" })}>
                  Approve as {user?.name}
                </button>
                <input placeholder="reason" value={reason} onChange={(e) => setReason(e.target.value)} />
                <button onClick={() => api(`/api/proposals/${p.id}/decline`, { method: "POST", json: { reason } })}>Decline</button>
              </div>
            )}
          </div>
        )) : <p className="muted">None. The harness proposes; the UI never picks a fix.</p>}
      </section>
      <section>
        <h4>Policy</h4>
        <p>Autonomy L{data?.policy.level}{data?.policy.kill_switch ? " · kill switch ON" : ""}{data?.policy.two_person ? " · two-person approval" : ""}</p>
      </section>
      <section>
        <h4>Ask another harness</h4>
        <div className="row">
          <select value={harness} onChange={(e) => setHarness(e.target.value)}>
            <option value="rules">rules</option><option value="llm">llm</option>
          </select>
          <button onClick={() => api(`/api/incidents/${incidentId}/investigate`, { method: "POST", json: { harness, propose: false } })}>
            Investigate
          </button>
        </div>
      </section>
      {incident.status !== "closed" && (
        <button className="ghost wide" onClick={() => api(`/api/incidents/${incidentId}/close`, { method: "POST" })}>Close incident</button>
      )}
    </aside>
  );
}

export default function Incidents({ param }: { param?: string }) {
  const { data } = useLive();
  const incidents = [...(data?.incidents ?? [])].sort((a, b) =>
    (a.status === "open" ? 0 : 1) - (b.status === "open" ? 0 : 1) || b.opened_at.localeCompare(a.opened_at));
  const current = param ?? incidents[0]?.id;
  const row = incidents.find((i) => i.id === current);
  const [detail, setDetail] = useState<any>(null);
  useEffect(() => {
    if (current) api(`/api/incidents/${current}`).then(setDetail).catch(() => setDetail(null));
  }, [current, row?.updated_at, row?.status, data?.proposals.filter((p) => p.incident_id === current).map((p) => p.state).join()]);
  const replay = useReplay(detail);
  const [tab, setTab] = useState<"timeline" | "signalling" | "report">("timeline");
  const finished = detail && detail.status !== "open";
  const view = tab === "report" && !finished ? "timeline" : tab;
  return (
    <div className="incidents">
      <aside className="incident-list">
        <h3>Incidents</h3>
        {incidents.length === 0 && <p className="muted">No incidents. Telemetry opens them; nothing else can.</p>}
        {incidents.map((incident) => (
          <a key={incident.id} href={`#/incidents/${incident.id}`} className={`incident-row ${incident.status} ${incident.id === current ? "active" : ""}`}>
            <div className="title">{incident.status === "open" ? "● " : incident.status === "resolved" ? "✓ " : "○ "}<Name id={incident.scope} /></div>
            <div className="muted">{incident.id} · {ago(incident.opened_at)} · {incident.active_symptoms}/{incident.symptoms} symptoms active</div>
          </a>
        ))}
      </aside>
      <section className="timeline">
        {detail ? (
          <>
            <h2><Name id={detail.scope} /> <span className={`pill ${detail.status === "open" ? "bad" : "ok"}`}>{detail.status}</span></h2>
            <p className="muted">{detail.id} · opened {ago(detail.opened_at)} · topology rev {detail.topology_rev}</p>
            {finished ? <Replay detail={detail} replay={replay} describe={describe} />
              : <p className="muted">Replay is available when the incident is resolved.</p>}
            <div className="view-switch" role="tablist" aria-label="Incident view">
              {(["timeline", "signalling", "report"] as const).map((key) => (
                <button key={key} role="tab" aria-selected={view === key} className={view === key ? "on" : ""} disabled={key === "report" && !finished}
                        title={key === "report" && !finished ? "The report is available when the incident is resolved" : undefined}
                        onClick={() => setTab(key)}>{{ timeline: "Timeline", signalling: "Signalling", report: "Report" }[key]}</button>
              ))}
            </div>
            {view === "report" ? <IncidentReport incidentId={detail.id} version={detail.updated_at} />
              : view === "signalling" ? <Ladder incidentId={detail.id} open={detail.status === "open"} /> : <ol>
              {detail.timeline.map((event: any, index: number) => (
                <li key={index} className={`${KIND_CLASS[event.kind] ?? ""} ${finished ? "seekable" : ""}`}
                    data-replay={!finished || !replay.started ? undefined : index === replay.count - 1 ? "now" : index >= replay.count ? "ahead" : undefined}
                    title={finished ? "Replay from here" : undefined} onClick={finished ? () => replay.seek(replay.at[index]) : undefined}>
                  <time>{new Date(event.at).toLocaleTimeString()}</time>
                  <span>{describe(event)}</span>
                </li>
              ))}
            </ol>}
          </>
        ) : <p className="muted">Select an incident.</p>}
      </section>
      {current && <Decision incidentId={current} />}
    </div>
  );
}
