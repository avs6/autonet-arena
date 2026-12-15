// Expo panels shared by the console and the show wall: incident chapters, agent activity,
// scorecard, UE fleet, live feed and the C-RAN picker. All derived from the live store plus
// the focused incident's timeline.
import { useEffect, useRef, useState } from "react";
import { ago, api, Entity, IncidentRow, LiveState, statusOf, useLive } from "../store";

export type Step = "pending" | "working" | "done" | "fault";

/** The incident the views follow: the newest open one, else the newest from the last 3 minutes. */
export function focusIncident(data: LiveState | null): IncidentRow | undefined {
  const rows = [...(data?.incidents ?? [])].sort((a, b) => b.opened_at.localeCompare(a.opened_at));
  return rows.find((row) => row.status === "open") ?? rows.find((row) => Date.now() - new Date(row.updated_at).getTime() < 180_000);
}

export function useIncidentDetail(incident?: IncidentRow) {
  const [detail, setDetail] = useState<any>(null);
  const { data } = useLive();
  const proposalStates = (data?.proposals ?? []).filter((p) => p.incident_id === incident?.id).map((p) => p.state).join();
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id).map((r) => r.status).join();
  useEffect(() => {
    if (!incident) { setDetail(null); return; }
    api(`/api/incidents/${incident.id}`).then(setDetail).catch(() => setDetail(null));
  }, [incident?.id, incident?.updated_at, proposalStates, runs]);
  return detail;
}

export function chapters(incident: IncidentRow | undefined, data: LiveState | null) {
  const proposals = (data?.proposals ?? []).filter((p) => p.incident_id === incident?.id);
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id);
  const running = runs.some((r) => r.status === "running");
  const finished = runs.some((r) => r.status !== "running");
  const awaiting = proposals.find((p) => p.state === "awaiting_approval");
  const executing = proposals.find((p) => p.state === "executing");
  const verified = proposals.find((p) => p.state === "verified");
  const failed = proposals.find((p) => ["unverified", "failed", "rejected", "declined"].includes(p.state));
  const resolved = incident?.status !== "open";
  const level = data?.policy.level ?? 3;
  const steps: { title: string; note: string; state: Step }[] = [
    { title: "Symptom detected", note: incident ? `${incident.symptoms} symptom${incident.symptoms === 1 ? "" : "s"} · ${ago(incident.opened_at)}` : "Telemetry every 2 s",
      state: !incident ? "pending" : resolved ? "done" : "fault" },
    { title: "Agent investigates", note: running ? "Calling tools" : finished ? `${runs.reduce((n, r) => n + (r.tool_calls ?? 0), 0)} tool calls` : incident ? "Starting" : "Awaiting incident",
      state: running ? "working" : finished ? "done" : incident ? "working" : "pending" },
    { title: "Diagnosis", note: incident?.finding ? incident.finding.fault_class : finished ? "Undetermined" : "Awaiting evidence",
      state: incident?.finding ? "done" : finished ? "fault" : "pending" },
    { title: level >= 4 ? "Fix authorised" : "Fix approved", note: awaiting ? "Awaiting operator" : executing ? "Executing" : verified || failed ? `${(verified ?? failed)!.action}` : level >= 4 ? "Policy L4" : "Policy L3",
      state: awaiting ? "working" : executing || verified ? "done" : failed && ["declined", "rejected"].includes(failed.state) ? "fault" : failed ? "done" : "pending" },
    { title: "Recovery verified", note: verified ? "Symptoms cleared" : failed ? failed.state : resolved && incident ? "Resolved" : executing ? "Verifying" : "Awaiting fix",
      state: verified || (resolved && incident) ? "done" : failed ? "fault" : executing ? "working" : "pending" },
  ];
  return steps;
}

export function Chapters({ steps }: { steps: { title: string; note: string; state: Step }[] }) {
  return (
    <section className="expo-story">
      <ol className="chapters">
        {steps.map((s) => <li key={s.title} data-state={s.state}><i /><div><strong>{s.title}</strong><small>{s.note}</small></div></li>)}
      </ol>
    </section>
  );
}

const CHECKS = [
  { name: "Subscribers and sessions", tools: ["probe_status", "ue_state"] },
  { name: "gNodeB and N2", tools: ["gnb_state"] },
  { name: "UPF, N4 and N6", tools: ["routes", "pfcp_sessions"], nf: "upf" },
  { name: "Path reachability", tools: ["ping"] },
  { name: "Core and edge functions", tools: ["nf_status", "nf_logs", "recent_changes"] },
];

export function AgentActivity({ incident, detail, compact }: { incident?: IncidentRow; detail: any; compact?: boolean }) {
  const { data, user } = useLive();
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id);
  const running = runs.find((r) => r.status === "running");
  const tools = (detail?.timeline ?? []).filter((e: any) => e.kind === "tool");
  const proposals = (data?.proposals ?? []).filter((p) => p.incident_id === incident?.id);
  const needed = data?.policy.two_person ? 2 : 1;
  const harness = running?.harness ?? runs[runs.length - 1]?.harness ?? "starting";
  return (
    <section className="activity-panel">
      <div className="panel-top">
        <div><h2>Agent activity</h2><p>{incident ? `Harness: ${harness}` : "Watching telemetry"}</p></div>
        <span className="indicator" data-state={running ? "working" : incident?.finding ? "healthy" : incident ? "working" : "pending"}>
          {running ? "Investigating" : incident?.finding ? "Diagnosed" : incident ? "Queued" : "Standby"}</span>
      </div>
      <div className="activity-body">
        <ol className="checks">
          {CHECKS.map((check) => {
            const calls = tools.filter((t: any) => check.tools.includes(t.tool) && (!check.nf || String(Object.values(t.params ?? {})[0]).includes(check.nf))
              || (check.tools.includes("nf_status") && t.tool === "nf_status" && !String(t.params?.entity_id ?? "").includes("upf") && check.name.startsWith("Core")));
            const last = calls[calls.length - 1];
            const state: Step = last ? (last.status === "ok" ? "done" : "fault") : running ? "working" : "pending";
            return (
              <li key={check.name} data-state={state}><span className="check-icon" /><div><strong>{check.name}</strong>
                <small>{last ? `${last.tool}(${Object.values(last.params ?? {}).join(", ")}) · ${last.status}` : incident ? (running ? "Pending" : "Not needed") : "Awaiting incident"}</small></div></li>
            );
          })}
        </ol>
        {incident?.finding && (
          <div className="finding">
            <h3>{incident.finding.fault_class} · {Math.round(incident.finding.confidence * 100)}%</h3>
            <p>{incident.finding.summary}</p>
          </div>
        )}
        {!compact && proposals.map((p) => (
          <div key={p.id} className={`proposal-card ${p.state}`}>
            <div><b>{p.action}</b> → {data?.topology?.entities.find((e) => e.id === p.target)?.name ?? p.target}</div>
            <small>{p.state.replace("_", " ")}{p.state === "awaiting_approval" ? ` · ${p.approvals.length}/${needed}` : ""}{p.detail ? ` · ${p.detail}` : ""}</small>
            {p.state === "awaiting_approval" && (
              <div className="actions">
                <button className="primary" disabled={p.approvals.includes(user?.name ?? "")}
                        onClick={() => api(`/api/proposals/${p.id}/approve`, { method: "POST" })}>Approve</button>
                <button className="quiet" onClick={() => api(`/api/proposals/${p.id}/decline`, { method: "POST", json: { reason: "" } })}>Decline</button>
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}

const secs = (a?: string | null, b?: string | null) => (a && b ? Math.max(0, (new Date(b).getTime() - new Date(a).getTime()) / 1000) : null);
const fmt = (s: number | null) => (s == null ? "—" : s < 100 ? `${s.toFixed(1)} s` : `${Math.round(s / 60)} min`);

export function Scorecard({ incident, detail }: { incident?: IncidentRow; detail: any }) {
  const { data } = useLive();
  const proposals = (data?.proposals ?? []).filter((p) => p.incident_id === incident?.id);
  const first = proposals[0];
  const approval = detail?.timeline?.find((e: any) => e.kind === "approval" || (e.kind === "action" && e.state === "executing"));
  const verify = detail?.timeline?.find((e: any) => e.kind === "verify");
  return (
    <section className="scorecard">
      <h2>Incident scorecard</h2>
      <div className="tiles">
        <div><span>Diagnose</span><b>{fmt(secs(incident?.opened_at, detail?.diagnosed_at))}</b></div>
        <div><span>Approval wait</span><b>{fmt(secs(first?.created_at, approval?.at))}</b></div>
        <div><span>Verified recovery</span><b>{fmt(secs(incident?.opened_at, verify?.state === "verified" ? verify.at : incident?.resolved_at))}</b></div>
        <div><span>Tool calls</span><b>{incident ? (data?.harness_runs ?? []).filter((r) => r.incident_id === incident.id).reduce((n, r) => n + (r.tool_calls ?? 0), 0) : "—"}</b></div>
      </div>
    </section>
  );
}

export function UeFleet({ cranId }: { cranId?: string }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const gnbs = entities.filter((e) => e.kind === "gnb" && e.parent === cranId);
  return (
    <section className="ue-panel">
      <p className="eyebrow">Live subscribers</p>
      <h2>UE fleet</h2>
      <div className="fleet">
        {gnbs.map((gnb) => {
          const block = entities.find((e) => e.kind === "ue_block" && e.parent === gnb.id);
          const signal = block ? data?.signals[block.id] : undefined;
          const stale = statusOf(signal) === "stale";
          return (
            <div key={gnb.id} className="fleet-group">
              <div className="fleet-head"><strong>{gnb.name}</strong><small>{stale ? "no fresh data" : `${signal?.healthy ?? 0}/${block?.attrs.count ?? 0} healthy · ${signal?.latency_ms ?? "—"} ms`}</small></div>
              <div className="ue-grid">
                {Array.from({ length: block?.attrs.count ?? 0 }, (_, i) => {
                  const ue = signal?.ues?.[i];
                  const s = stale ? "stale" : !ue ? "down" : ue.status === "healthy" ? "healthy" : "down";
                  return (
                    <div key={i} className="ue-chip" data-state={s} title={ue ? `${ue.imsi} · ${ue.ip ?? "no IP"} · ${ue.status}` : "no session"}>
                      <b>…{(ue?.imsi ?? block?.attrs.imsis?.[i] ?? "").slice(-4)}</b><small>{ue?.latency_ms != null ? `${ue.latency_ms} ms` : s === "down" ? "down" : "—"}</small>
                    </div>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

const FEED_SOURCE: Record<string, string> = { tool: "tool", finding: "agent", proposal: "agent", harness_started: "agent", symptom: "probe", opened: "probe" };

export function Feed({ detail, link = true }: { detail: any; link?: boolean }) {
  const events = (detail?.timeline ?? []).slice(-8).reverse();
  return (
    <section className="feed-panel">
      <div className="panel-top"><h2>Live incident feed</h2>{link && detail && <a href={`#/incidents/${detail.id}`}>Full timeline</a>}</div>
      {events.length ? (
        <ol className="feed">
          {events.map((e: any, i: number) => (
            <li key={i} data-source={FEED_SOURCE[e.kind] ?? "system"}>
              <div className="feed-meta"><span>{e.kind.replace("_", " ")}</span><time>{new Date(e.at).toLocaleTimeString()}</time></div>
              <strong>{e.kind === "tool" ? `${e.tool}(${Object.values(e.params ?? {}).join(", ")})` : e.kind === "symptom" ? `${e.type} · ${e.state}`
                : e.kind === "finding" ? e.finding?.fault_class ?? e.summary : e.kind === "proposal" ? `${e.action} → ${e.target}`
                : e.kind === "verify" || e.kind === "action" ? `${e.action} · ${e.state}` : e.kind === "approval" ? `by ${e.user}` : e.scope ?? e.harness ?? ""}</strong>
            </li>
          ))}
        </ol>
      ) : <p className="feed-empty">Events appear here when telemetry opens an incident.</p>}
    </section>
  );
}

export function CranPicker({ value, onChange }: { value?: string; onChange: (id: string) => void }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const open = (data?.incidents ?? []).filter((i) => i.status === "open");
  return (
    <div className="cran-picker">
      {entities.filter((e) => e.kind === "cran").map((cran) => {
        const blocks = entities.filter((e) => e.kind === "ue_block" && entities.find((g) => g.id === e.parent)?.parent === cran.id);
        const total = blocks.reduce((n, b) => n + (b.attrs.count ?? 0), 0);
        const healthy = blocks.reduce((n, b) => n + (statusOf(data?.signals[b.id]) === "stale" ? 0 : data?.signals[b.id]?.healthy ?? 0), 0);
        const hit = open.some((i) => i.scope === cran.id || i.entities.some((id) => id.startsWith(`${cran.id}-`)));
        return (
          <button key={cran.id} className={`cran-chip ${value === cran.id ? "on" : ""}`} data-state={hit || healthy < total ? "fault" : "healthy"} onClick={() => onChange(cran.id)}>
            <span className="indicator" data-state={hit || healthy < total ? "fault" : "healthy"}>{cran.name}</span>
            <small>{entities.filter((e) => e.kind === "gnb" && e.parent === cran.id).length} gNodeBs · {healthy}/{total} UEs</small>
          </button>
        );
      })}
    </div>
  );
}

/** Evidence pulses: one per tool call the focused incident's harness makes, mapped to a flow node. */
export function usePulses(detail: any, entities: Entity[]) {
  const seen = useRef<string>("");
  const [pulses, setPulses] = useState<{ node: any; at: number }[]>([]);
  useEffect(() => {
    const tools = (detail?.timeline ?? []).filter((e: any) => e.kind === "tool");
    const key = `${detail?.id}:${tools.length}`;
    if (!detail || key === seen.current) return;
    const fresh = seen.current.startsWith(`${detail.id}:`) ? tools.slice(Number(seen.current.split(":")[1])) : tools.slice(-3);
    seen.current = key;
    const nodeOf = (id?: string) => {
      const e = entities.find((x) => x.id === id);
      if (!e) return null;
      if (e.kind === "nf") return e.attrs.nf_type === "smf" ? "smf" : "amf";
      return ({ ue_block: "ue", gnb: "ran", upf: "upf", router: "router", edge: "edge" } as any)[e.kind] ?? null;
    };
    const now = Date.now();
    const added = fresh.map((t: any, i: number) => ({ node: nodeOf(t.params?.entity_id ?? t.params?.from_id), at: now + i * 350 })).filter((p: any) => p.node);
    if (added.length) setPulses((old) => [...old.filter((p) => now - p.at < 4000), ...added]);
  }, [detail]);
  return pulses;
}
