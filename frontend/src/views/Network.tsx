import { lazy, Suspense, useEffect, useState } from "react";
import ServiceFlow, { FlowLegend, useLiveFlow } from "../components/ServiceFlow";
import Inspector from "../components/Inspector";
import { ActiveFaults, FaultBar, LabPrograms, useActiveFaults } from "../components/FaultPanel";
import { AgentActivity, Chapters, chapters, cranOf as cranOfIn, Feed, focusIncident, incidentCran, Scorecard, SiteList, UeFleet, useIncidentDetail, usePulses } from "../components/Story";
import { TrendPanel } from "../components/Trends";
import { mapStatus, useLive } from "../store";

const GeoMap = lazy(() => import("../components/GeoMap"));

export default function Network({ param }: { param?: string }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const crans = entities.filter((e) => e.kind === "cran");
  const cranOf = (id?: string) => cranOfIn(entities, id);
  // The site in view comes from the URL (#/network/<cran>); by default the first site with an open incident.
  const firstHit = (data?.incidents ?? []).filter((i) => i.status === "open").map((i) => incidentCran(entities, i)).find(Boolean);
  const current = crans.some((c) => c.id === param) ? param : firstHit ?? crans[0]?.id;
  const setCran = (id: string) => { location.hash = `#/network/${id}`; };
  // Service flow is one site at a time; Map view is the whole network, so it follows every incident.
  const [view, setView] = useState<"flow" | "map">(localStorage.getItem("anl4-view") === "map" ? "map" : "flow");
  useEffect(() => { localStorage.setItem("anl4-view", view); }, [view]);
  const mapView = view === "map";
  const incident = mapView ? focusIncident(data) : focusIncident(data, current);
  const detail = useIncidentDetail(incident);
  const pulses = usePulses(detail, entities);
  const [paused, setPaused] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [tool, setTool] = useState<"inject" | "chaos" | null>(null);
  // The lab panel closes on Escape, on a click outside it, and once a fault or program has started.
  useEffect(() => {
    if (!tool) return;
    const outside = (e: PointerEvent) => { if (!(e.target as Element).closest(".side-panel, .side-nav button.tool")) setTool(null); };
    const escape = (e: KeyboardEvent) => { if (e.key === "Escape") setTool(null); };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("pointerdown", outside); document.removeEventListener("keydown", escape); };
  }, [tool]);
  const [collapsed, setCollapsed] = useState(localStorage.getItem("anl4-sidenav") === "collapsed");
  useEffect(() => { localStorage.setItem("anl4-sidenav", collapsed ? "collapsed" : "open"); }, [collapsed]);
  const { active } = useActiveFaults();
  const runs = (data?.harness_runs ?? []).filter((r) => r.incident_id === incident?.id);
  const busy = runs.some((r) => r.status === "running");
  const flow = useLiveFlow(current, busy ? `${runs.find((r) => r.status === "running")?.harness} investigating` : incident?.finding ? "Finding published" : "Watching", busy);
  const cranName = entities.find((e) => e.id === current)?.name ?? "";
  const affected = crans.filter((c) => ["down", "degraded"].includes(mapStatus(data, entities, c.id)));

  if (!data?.topology) {
    return <div className="opening"><div><h1>No network <span>deployed.</span></h1><p>Open <a href="#/settings/network">Settings → Network build</a> and apply laptop-3cran to start the lab.</p></div></div>;
  }
  const open = incident?.status === "open";
  const labOn = data.lab.lab_mode;
  return (
    <div className={`network-layout ${collapsed ? "collapsed" : ""}`}>
      <nav className="side-nav" aria-label="Sites and lab tools">
        <button className="collapse-btn" onClick={() => setCollapsed(!collapsed)} title={collapsed ? "Expand the side panel" : "Collapse the side panel"}>
          {collapsed ? "»" : "« Collapse"}
        </button>
        <p className="side-nav-title">{collapsed ? "Sites" : "C-RAN sites"}</p>
        <SiteList value={current} onChange={setCran} collapsed={collapsed} />
        <p className="side-nav-title">Lab</p>
        <button className={`tool ${tool === "inject" ? "on" : ""}`} onClick={() => setTool(tool === "inject" ? null : "inject")} title="Fault injection">
          <span className="side-icon fault-icon">⚡</span>{!collapsed && <span>Fault injection</span>}
          {active.length > 0 && <em>{active.length}</em>}
        </button>
        <button className={`tool ${tool === "chaos" ? "on" : ""}`} onClick={() => setTool(tool === "chaos" ? null : "chaos")} title="Chaos and scored runs">
          <span className="side-icon">◎</span>{!collapsed && <span>Chaos and scored runs</span>}
          {data.lab.program_running && <em className="running">live</em>}
        </button>
        <a className="tool" href="#/settings/lab" title="Lab diagram">
          <span className="side-icon">▦</span>{!collapsed && <span>Lab diagram</span>}
        </a>
      </nav>
      {tool && (
        <aside className="side-panel">
          <header>
            <h2>{tool === "inject" ? "Fault injection" : "Chaos programs and scored runs"}</h2>
            <button className="ghost" onClick={() => setTool(null)} aria-label="Close">✕</button>
          </header>
          {!labOn ? <p className="muted">Lab mode is off. An admin can turn it on in <a href="#/settings/system">Settings → Model and autonomy</a>.</p>
            : tool === "inject" ? <FaultBar cranId={current} cranOf={cranOf} onDone={() => setTool(null)} /> : <LabPrograms onDone={() => setTool(null)} />}
        </aside>
      )}
      <div className="network-main">
      <div className="opening">
        <div>
          <h1>{open ? <>Follow the <span>5G incident.</span></> : <>Every subscriber, <span>live.</span></>}</h1>
          <p>{open ? "Telemetry opened it. Watch the Autonomous Network Harness gather evidence, propose a fix and verify recovery." : "Subscriber traffic, network functions and the Autonomous Network Harness in one view. Telemetry every two seconds."}</p>
        </div>
        <div className="actions">
          {!mapView && <button className="quiet" onClick={() => setPaused(!paused)}>{paused ? "Play motion" : "Pause motion"}</button>}
          <div className="view-switch" role="tablist" aria-label="View">
            <button role="tab" aria-selected={!mapView} className={!mapView ? "on" : ""} onClick={() => setView("flow")}>Service flow</button>
            <button role="tab" aria-selected={mapView} className={mapView ? "on" : ""} onClick={() => setView("map")}>Map view</button>
          </div>
        </div>
      </div>
      <Chapters steps={chapters(incident, data)} />
      <ActiveFaults compact site={mapView ? undefined : current} />
      <div className="stage-layout">
        {mapView ? (
          <section className="stage-panel map-panel">
            <div className="panel-top">
              <div><h2>Network map</h2><p>{crans.length} C-RAN sites · {affected.length ? `${affected.map((c) => c.name.replace(/ C-RAN$/, "")).join(", ")} affected` : "all in service"}</p></div>
              <span className="probe-result" data-state={affected.length ? "fault" : "healthy"}>{affected.length ? `${affected.length} site${affected.length > 1 ? "s" : ""} affected` : "All sites in service"}</span>
            </div>
            <Suspense fallback={<p className="feed-empty">Loading map…</p>}>
              <GeoMap onSelect={setSelected} focus={current} onOpenSite={(id) => { setCran(id); setView("flow"); }} />
            </Suspense>
          </section>
        ) : (
          <section className="stage-panel">
            <div className="panel-top">
              <div><h2>{cranName} service path</h2><p>{flow ? `${flow.healthy} of ${flow.total} subscribers reach the edge app` : ""}</p></div>
              <span className="probe-result" data-state={flow && flow.total && flow.healthy === flow.total ? "healthy" : "fault"}>
                {flow && flow.total && flow.healthy === flow.total ? "All probes passing" : "Subscribers affected"}</span>
            </div>
            {flow && <ServiceFlow flow={flow} pulses={pulses} paused={paused} />}
            <FlowLegend />
          </section>
        )}
        <AgentActivity incident={incident} detail={detail} />
      </div>
      <div className="lower-grid">
        <Scorecard incident={incident} detail={detail} />
        <TrendPanel />
        <UeFleet cranId={current} />
      </div>
      <Feed detail={detail} />
      {selected && <div className="drawer"><Inspector id={selected} onClose={() => setSelected(null)} /></div>}
      </div>
    </div>
  );
}
