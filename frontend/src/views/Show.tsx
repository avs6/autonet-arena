// Expo wall (no controls, big type) and the director. Same panels and service flow as the console.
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

export function ShowWall() {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  // A storyline frames the wall only while it is running or just finished; old runs do not linger.
  const lastAt = data?.show?.events?.[data.show.events.length - 1]?.at;
  const show = data?.show?.storyline && (!lastAt || Date.now() / 1000 - lastAt < 300) ? data.show : null;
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
        <a className="brand" href="#/network"><span>A</span>AutoNet Arena</a>
        <div className="wall-kpis">
          <div><b className={healthy === total ? "good" : "bad"}>{healthy}/{total}</b><span>subscribers served</span></div>
          <div><b className={data.incidents.some((i) => i.status === "open") ? "bad" : "good"}>{data.incidents.filter((i) => i.status === "open").length}</b><span>open incidents</span></div>
          <div><b className="auto">L{data.policy.level}</b><span>autonomy</span></div>
        </div>
      </header>
      <div className="opening">
        <div>
          <h1>{show?.title ? <>{show.title.replace(/\.$/, "")}<span>.</span></> : incident?.status === "open" ? <>Follow the <span>5G incident.</span></> : <>Self-healing <span>5G, live.</span></>}</h1>
          <p>{show?.narration ?? "A real 5G core and radio network. Telemetry opens incidents; an agent diagnoses them with read-only tools; fixes are approved and verified."}</p>
        </div>
      </div>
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

export function Director() {
  const { data } = useLive();
  const [storylines, setStorylines] = useState<any[]>([]);
  useEffect(() => { api("/api/show/storylines").then(setStorylines).catch(() => {}); }, []);
  const show = data?.show;
  const awaiting = (data?.proposals ?? []).filter((p) => p.state === "awaiting_approval");
  return (
    <>
      <div className="opening">
        <div><h1>Run the <span>show.</span></h1>
          <p>Open the <a href="#/show" target="_blank">show wall</a> on the big screen. A storyline injects one fault, then only waits: everything after that is the real system.</p></div>
      </div>
      <div className="story-grid">
        {storylines.map((story) => (
          <section key={story.id} className="panel">
            <p className="eyebrow">L{story.level} · {story.harnesses.join(" + ")}</p>
            <h2>{story.title}</h2><p className="muted">{story.narration}</p>
            <button className="primary" onClick={() => api(`/api/show/start/${story.id}`, { method: "POST" })}>Run storyline</button>
          </section>
        ))}
      </div>
      {show && (
        <section className="panel">
          <h2>{show.title}</h2>
          <ol className="joblog">{(show.events ?? []).map((e: any, i: number) => <li key={i}><b>{e.stage}</b> {e.text}</li>)}</ol>
          {show.error && <p className="bad">{show.error}</p>}
        </section>
      )}
      {awaiting.map((p) => (
        <section key={p.id} className="panel row">
          <span><b>{p.action}</b> on {data?.topology?.entities.find((e) => e.id === p.target)?.name ?? p.target} is awaiting approval</span>
          <span className="spacer" />
          <button className="primary" onClick={() => api(`/api/proposals/${p.id}/approve`, { method: "POST" })}>Approve</button>
        </section>
      ))}
    </>
  );
}
