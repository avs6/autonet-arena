// Expo panels shared by the console and the show wall: incident chapters, harness activity,
// scorecard, UE fleet, live feed and the C-RAN picker. All derived from the live store plus
// the focused incident's timeline.
import { useEffect, useRef, useState } from "react";
import { ago, api, Entity, IncidentRow, LiveState, statusOf, useLive } from "../store";

export type Step = "pending" | "working" | "done" | "fault";

/** The C-RAN an entity belongs to, walking up the topology (undefined for core / region). */
export function cranOf(entities: Entity[], id?: string): string | undefined {
  let e = entities.find((x) => x.id === id);
  while (e && e.kind !== "cran") e = entities.find((x) => x.id === e!.parent);
  return e?.id;
}

/** The C-RAN an incident sits in, or undefined when it is core-wide. */
export function incidentCran(entities: Entity[], row: IncidentRow): string | undefined {
  return cranOf(entities, row.scope) ?? row.entities.map((id) => cranOf(entities, id)).find(Boolean);
}

/** The incident the views follow: the newest open one, else the newest from the last 3 minutes.
 *  With `site`, only incidents in that C-RAN or core-wide ones (which affect every site). */
export function focusIncident(data: LiveState | null, site?: string): IncidentRow | undefined {
  const entities = data?.topology?.entities ?? [];
  const rows = [...(data?.incidents ?? [])].sort((a, b) => b.opened_at.localeCompare(a.opened_at))
    .filter((row) => !site || [site, undefined].includes(incidentCran(entities, row)));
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
    { title: "Harness investigates", note: running ? "Calling tools" : finished ? `${runs.reduce((n, r) => n + (r.tool_calls ?? 0), 0)} tool calls` : incident ? "Starting" : "Awaiting incident",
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
        <div><h2>Autonomous Network Harness</h2><p>{incident ? `Harness: ${harness}` : "Watching telemetry"}</p></div>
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

const FEED_SOURCE: Record<string, string> = {
  opened: "probe", symptom: "probe", scope: "probe", harness_done: "agent", resolved: "ok", closed: "ok",
  harness_started: "agent", tool: "tool", finding: "agent", harness_failed: "fault", proposal_rejected: "fault",
  proposal: "agent", approval: "human", declined: "fault", action: "action", verify: "ok",
};

function feedText(e: any, name: (id?: string) => string): string {
  const args = (params: any) => Object.values(params ?? {}).map((v) => name(String(v))).join(", ");
  switch (e.kind) {
    case "opened": return `Telemetry opened the incident at ${name(e.scope)}`;
    case "note": return `${e.user} added a note: ${e.text}`;
    case "alarm": return `${e.user} ${e.state === "cleared_by_person" ? "cleared" : e.state} the ${String(e.type ?? "").replace(/_/g, " ")} alarm on ${name(e.entity_id)}`;
    case "symptom": return `${String(e.type ?? "").replace(/_/g, " ")} on ${name(e.entity_id ?? e.entity)} · ${e.state ?? ""}`;
    case "harness_started": return `${e.harness} harness started investigating`;
    case "tool": return `${e.harness ?? "agent"} called ${e.tool}(${args(e.params)}) → ${e.status}`;
    case "finding": return `${e.harness} diagnosed ${e.finding?.fault_class ?? ""} at ${name(e.finding?.root_entity)} (${Math.round((e.finding?.confidence ?? 0) * 100)}%)${e.summary ? ` — ${e.summary}` : ""}`;
    case "harness_done": return `${e.harness} harness finished without a diagnosis${e.summary ? ` — ${e.summary}` : ""}`;
    case "scope": return `Incident widened from ${name(e.previous)} to ${name(e.scope)}`;
    case "harness_failed": return `${e.harness} harness failed: ${e.error}`;
    case "proposal_rejected": return `Proposal from ${e.harness} rejected: ${e.error}`;
    case "proposal": return `Proposed ${e.action} on ${name(e.target)} (${e.source})`;
    case "approval": return `Approved by ${e.user} (${e.count}/${e.needed})`;
    case "declined": return `Declined by ${e.user}${e.reason ? `: ${e.reason}` : ""}`;
    case "action": return `${e.action} on ${name(e.target)} ${e.state === "executing" ? `executing (by ${e.by})` : e.state}${e.detail ? ` — ${e.detail}` : ""}`;
    case "verify": return `Verification: ${e.state}${e.detail ? ` — ${e.detail}` : ""}`;
    case "resolved": return "All symptoms cleared — incident resolved";
    case "closed": return `Incident closed${e.resolution ? `: ${e.resolution}` : ""}`;
    default: return e.kind.replace(/_/g, " ");
  }
}

export function Feed({ detail, link = true, limit = 14 }: { detail: any; link?: boolean; limit?: number }) {
  const { data } = useLive();
  const name = (id?: string) => data?.topology?.entities.find((x) => x.id === id)?.name ?? id ?? "";
  const events = (detail?.timeline ?? []).slice(-limit);
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => { list.current?.scrollTo({ top: list.current.scrollHeight, behavior: "smooth" }); }, [events.length]);
  return (
    <section className="feed-panel">
      <div className="panel-top">
        <div><h2>Live incident feed</h2><p>{detail ? `${name(detail.scope)} · oldest at the top, newest at the bottom` : "Follows the newest incident"}</p></div>
        {link && detail && <a href={`#/incidents/${detail.id}`}>Full timeline</a>}
      </div>
      {events.length ? (
        <ol className="feed" ref={list}>
          {events.map((e: any, i: number) => (
            <li key={`${e.at}-${i}`} data-source={FEED_SOURCE[e.kind] ?? "system"}>
              <time>{new Date(e.at).toLocaleTimeString()}</time>
              <span className="feed-kind">{e.kind.replace(/_/g, " ")}</span>
              <span className="feed-text">{feedText(e, name)}</span>
            </li>
          ))}
        </ol>
      ) : <p className="feed-empty">Events appear here when telemetry opens an incident.</p>}
    </section>
  );
}

/** C-RAN sites for the side nav: status dot, gNodeB/UE counts, open-incident badge. */
export function SiteList({ value, onChange, collapsed }: { value?: string; onChange: (id: string) => void; collapsed?: boolean }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const open = (data?.incidents ?? []).filter((i) => i.status === "open");
  return (
    <>
      {entities.filter((e) => e.kind === "cran").map((cran) => {
        const blocks = entities.filter((e) => e.kind === "ue_block" && cranOf(entities, e.id) === cran.id);
        const total = blocks.reduce((n, b) => n + (b.attrs.count ?? 0), 0);
        const healthy = blocks.reduce((n, b) => n + (statusOf(data?.signals[b.id]) === "stale" ? 0 : data?.signals[b.id]?.healthy ?? 0), 0);
        const incidents = open.filter((i) => incidentCran(entities, i) === cran.id).length;
        const state = incidents || healthy < total ? "fault" : "healthy";
        const gnbs = entities.filter((e) => e.kind === "gnb" && e.parent === cran.id).length;
        return (
          <button key={cran.id} className={`site ${value === cran.id ? "on" : ""}`} data-state={state} onClick={() => onChange(cran.id)}
                  title={`${cran.name} · ${gnbs} gNodeBs · ${healthy}/${total} UEs${incidents ? ` · ${incidents} open incident${incidents > 1 ? "s" : ""}` : ""}`}>
            <span className="site-dot" data-state={state}>{cran.name.split(" ").filter((w) => w !== "C-RAN").map((w) => w[0]).join("").slice(0, 2)}</span>
            {!collapsed && <span className="site-text"><b>{cran.name.replace(/ C-RAN$/, "")}</b><small>{gnbs} gNodeB{gnbs === 1 ? "" : "s"} · {healthy}/{total} UEs</small></span>}
            {incidents > 0 && <em>{incidents}</em>}
          </button>
        );
      })}
    </>
  );
}

/** The service-flow node an entity is drawn as, or null. */
export function flowNode(entities: Entity[], id?: string): any {
  const e = entities.find((x) => x.id === id);
  if (!e) return null;
  if (e.kind === "nf") return e.attrs.nf_type === "smf" ? "smf" : "amf";
  return ({ ue_block: "ue", gnb: "ran", upf: "upf", router: "router", edge: "edge" } as any)[e.kind] ?? null;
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
    const now = Date.now();
    const added = fresh.map((t: any, i: number) => ({ node: flowNode(entities, t.params?.entity_id ?? t.params?.from_id), at: now + i * 350 })).filter((p: any) => p.node);
    if (added.length) setPulses((old) => [...old.filter((p) => now - p.at < 4000), ...added]);
  }, [detail]);
  return pulses;
}
