// The show wall: the Expo story on one screen, with the storyline director and fix
// approvals built in, so the presenter never has to leave it.
import { useEffect, useState } from "react";
import ServiceFlow, { FlowLegend, useLiveFlow } from "../components/ServiceFlow";
import { AgentActivity, Chapters, chapters, Feed, focusIncident, useIncidentDetail, usePulses } from "../components/Story";
import { api, statusOf, useLive } from "../store";

function useWallCran() {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const incident = focusIncident(data);
  let e = entities.find((x) => x.id === incident?.scope) ?? entities.find((x) => incident?.entities.includes(x.id));
  while (e && e.kind !== "cran") e = entities.find((x) => x.id === e!.parent);
  return e?.id ?? entities.find((x) => x.kind === "cran")?.id;
}

/** Storyline launcher: a small menu in the wall header. */
function DirectorMenu({ running, attract }: { running: boolean; attract: boolean }) {
  const [open, setOpen] = useState(false);
  const [storylines, setStorylines] = useState<any[]>([]);
  useEffect(() => { api("/api/show/storylines").then(setStorylines).catch(() => {}); }, []);
  return (
    <div className="director-menu">
      <button className="quiet" onClick={() => setOpen(!open)} disabled={running && !attract} title={running ? "A storyline is running" : ""}>
        {attract ? "Take control" : running ? "Storyline running…" : "Run a storyline ▾"}
      </button>
      {open && !running && (
        <div className="director-pop">
          {storylines.map((story) => (
            <button key={story.id} className="story-option" onClick={() => { setOpen(false); api(`/api/show/start/${story.id}`, { method: "POST" }); }}>
              <span className="eyebrow">L{story.level} · {story.harnesses.join(" + ")}</span>
              <b>{story.title}</b>
              <small>{story.narration}</small>
            </button>
          ))}
          <p className="muted">A storyline injects one fault, then only waits. Everything after that is the real system.</p>
        </div>
      )}
    </div>
  );
}

/** Fixes waiting for a person, with the buttons right on the wall. */
function ApprovalBanner() {
  const { data, user } = useLive();
  const awaiting = (data?.proposals ?? []).filter((p) => p.state === "awaiting_approval");
  const needed = data?.policy.two_person ? 2 : 1;
  const name = (id: string) => data?.topology?.entities.find((e) => e.id === id)?.name ?? id;
  if (!awaiting.length) return null;
  return (
    <div className="approval-banner">
      {awaiting.map((p) => (
        <div key={p.id} className="approval-row">
          <span className="indicator" data-state="working">Fix waiting for approval</span>
          <span className="approval-what"><b>{p.action.replace(/_/g, " ")}</b> on <b>{name(p.target)}</b>
            <small>proposed by {p.source}{needed > 1 ? ` · ${p.approvals.length}/${needed} approvals` : ""}{p.rationale ? ` · ${p.rationale}` : ""}</small></span>
          <button className="primary big" disabled={p.approvals.includes(user?.name ?? "")}
                  onClick={() => api(`/api/proposals/${p.id}/approve`, { method: "POST" })}>Approve fix</button>
          <button className="quiet" onClick={() => api(`/api/proposals/${p.id}/decline`, { method: "POST", json: { reason: "declined on the show wall" } })}>Decline</button>
        </div>
      ))}
    </div>
  );
}

export function ShowWall() {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  // A storyline frames the wall only while it is running or just finished; old runs do not linger.
  const lastAt = data?.show?.events?.[data.show.events.length - 1]?.at;
  const show = data?.show?.storyline && (!lastAt || Date.now() / 1000 - lastAt < 300) ? data.show : null;
  const running = !!data?.show?.running;
  const attract = running && !!data?.show?.attract;
  const incident = focusIncident(data);
  const detail = useIncidentDetail(incident);
  const pulses = usePulses(detail, entities);
  const cran = useWallCran();
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id);
  const busy = runs.some((r) => r.status === "running");
  const flow = useLiveFlow(cran, busy ? "Investigating" : incident?.finding ? "Finding published" : "Watching", busy);
  const blocks = entities.filter((e) => e.kind === "ue_block");
  const total = blocks.reduce((n, b) => n + (b.attrs.count ?? 0), 0);
  const healthy = blocks.reduce((n, b) => n + (statusOf(data?.signals[b.id]) === "stale" ? 0 : data?.signals[b.id]?.healthy ?? 0), 0);
  const last = show?.events?.[show.events.length - 1];
  if (!data) {
    return <div className="splash"><div className="mark" /><h1>AUTONET ARENA</h1><p>Connecting to the live network…</p></div>;
  }
  return (
    <div className="wall">
      <header className="wall-head">
        <a className="brand" href="#/network" title="Back to the console"><span>A</span>AutoNet Arena</a>
        <div className="wall-kpis">
          <div><b className={healthy === total ? "good" : "bad"}>{healthy}/{total}</b><span>subscribers served</span></div>
          <div><b className={data.incidents.some((i) => i.status === "open") ? "bad" : "good"}>{data.incidents.filter((i) => i.status === "open").length}</b><span>open incidents</span></div>
          <div><b className="auto">L{data.policy.level}</b><span>autonomy</span></div>
          <DirectorMenu running={running} attract={attract} />
        </div>
      </header>
      <div className="opening">
        <div>
          {attract && <p className="eyebrow attract-note">Running on its own · click or press any key to take control</p>}
          <h1>{show?.title ? <>{show.title.replace(/\.$/, "")}<span>.</span></> : incident?.status === "open" ? <>Follow the <span>5G incident.</span></> : <>Self-healing <span>5G, live.</span></>}</h1>
          <p>{show?.narration ?? "A real 5G core and radio network. Telemetry opens incidents; an Autonomous Network Harness diagnoses them with read-only tools; fixes are approved and verified."}</p>
          {show?.error && <p className="bad">Storyline stopped: {show.error}</p>}
        </div>
      </div>
      <ApprovalBanner />
      <Chapters steps={chapters(incident, data)} />
      <div className="stage-layout">
        <section className="stage-panel">
          <div className="panel-top">
            <div><h2>{entities.find((e) => e.id === cran)?.name} service path</h2><p>{flow ? `${flow.healthy} of ${flow.total} subscribers reach the edge app` : ""}</p></div>
            <span className="probe-result" data-state={flow && flow.healthy === flow.total ? "healthy" : "fault"}>{flow && flow.healthy === flow.total ? "Service healthy" : "Service interrupted"}</span>
          </div>
          {flow && <ServiceFlow flow={flow} pulses={pulses} wall />}
          <FlowLegend />
        </section>
        <AgentActivity incident={incident} detail={detail} compact />
      </div>
      {last?.summary && (
        <section className="scorecard">
          <h2>Run scored against the answer key</h2>
          <div className="tiles">
            <div><span>Detect</span><b>{last.summary.mean_detect_s ?? "—"} s</b></div>
            <div><span>Diagnose</span><b>{last.summary.mean_diagnose_s ?? "—"} s</b></div>
            <div><span>Restore</span><b>{last.summary.mean_mttr_s ?? "—"} s</b></div>
            <div><span>Root cause</span><b>{last.summary.rca === 1 ? "Correct" : last.summary.rca ?? "—"}</b></div>
          </div>
        </section>
      )}
      <Feed detail={detail} link={false} />
    </div>
  );
}
