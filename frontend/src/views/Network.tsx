import { lazy, Suspense, useEffect, useState } from "react";
import ServiceFlow, { FlowLegend, useLiveFlow } from "../components/ServiceFlow";
import Inspector from "../components/Inspector";
import { AgentActivity, Chapters, chapters, CranPicker, Feed, focusIncident, Scorecard, UeFleet, useIncidentDetail, usePulses } from "../components/Story";
import { useLive } from "../store";

const GeoMap = lazy(() => import("../components/GeoMap"));

export default function Network() {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const incident = focusIncident(data);
  const detail = useIncidentDetail(incident);
  const pulses = usePulses(detail, entities);
  const cranOf = (id?: string): string | undefined => {
    let e = entities.find((x) => x.id === id);
    while (e && e.kind !== "cran") e = entities.find((x) => x.id === e!.parent);
    return e?.id;
  };
  const incidentCran = incident ? cranOf(incident.scope) ?? incident.entities.map(cranOf).find(Boolean) : undefined;
  const [cran, setCran] = useState<string | undefined>();
  const [paused, setPaused] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [showMap, setShowMap] = useState(false);
  useEffect(() => { if (incidentCran) setCran(incidentCran); }, [incidentCran, incident?.id]);
  const current = cran ?? entities.find((e) => e.kind === "cran")?.id;
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id);
  const busy = runs.some((r) => r.status === "running");
  const flow = useLiveFlow(current, busy ? `${runs.find((r) => r.status === "running")?.harness} investigating` : incident?.finding ? "Finding published" : "Watching", busy);
  const cranName = entities.find((e) => e.id === current)?.name ?? "";

  if (!data?.topology) {
    return <div className="opening"><div><h1>No network <span>deployed.</span></h1><p>Open <a href="#/build">Build</a> and apply laptop-3cran to start the lab.</p></div></div>;
  }
  const open = incident?.status === "open";
  return (
    <>
      <div className="opening">
        <div>
          <h1>{open ? <>Follow the <span>5G incident.</span></> : <>Every subscriber, <span>live.</span></>}</h1>
          <p>{open ? "Telemetry opened it. Watch the agent gather evidence, propose a fix and verify recovery." : "Subscriber traffic, network functions and agent activity in one view. Telemetry every two seconds."}</p>
        </div>
        <div className="actions">
          <button className="quiet" onClick={() => setPaused(!paused)}>{paused ? "Play motion" : "Pause motion"}</button>
          <button className="quiet" onClick={() => setShowMap(!showMap)}>{showMap ? "Service flow" : "Street map"}</button>
        </div>
      </div>
      <Chapters steps={chapters(incident, data)} />
      <CranPicker value={current} onChange={setCran} />
      <div className="stage-layout">
        <section className="stage-panel">
          <div className="panel-top">
            <div><h2>{cranName} service path</h2><p>{flow ? `${flow.healthy} of ${flow.total} subscribers reach the edge app` : ""}</p></div>
            <span className="probe-result" data-state={flow && flow.total && flow.healthy === flow.total ? "healthy" : "fault"}>
              {flow && flow.total && flow.healthy === flow.total ? "All probes passing" : "Subscribers affected"}</span>
          </div>
          {showMap
            ? <Suspense fallback={<p className="feed-empty">Loading map…</p>}><GeoMap onSelect={setSelected} /></Suspense>
            : flow && <ServiceFlow flow={flow} pulses={pulses} paused={paused} />}
          <FlowLegend />
        </section>
        <AgentActivity incident={incident} detail={detail} />
      </div>
      <div className="lower-grid">
        <Scorecard incident={incident} detail={detail} />
        <UeFleet cranId={current} />
      </div>
      <Feed detail={detail} />
      {selected && <div className="drawer"><Inspector id={selected} onClose={() => setSelected(null)} /></div>}
    </>
  );
}
