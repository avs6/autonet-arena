import { useEffect, useState } from "react";
import { api, useLive, useToasts } from "./store";
import Network from "./views/Network";
import Incidents from "./views/Incidents";
import Agents from "./views/Agents";
import Settings from "./views/Settings";
import { NoLiveData } from "./components/SignIn";
import { ShowWall } from "./views/Show";

const ROUTES = [
  { path: "network", label: "Network" },
  { path: "incidents", label: "Incidents" },
  { path: "harnesses", label: "Harnesses" },
  { path: "settings", label: "Settings" },
];

function useRoute(): [string, string | undefined] {
  const read = () => location.hash.replace(/^#\/?/, "").split("/");
  const [parts, setParts] = useState(read());
  useEffect(() => {
    const update = () => setParts(read());
    addEventListener("hashchange", update);
    return () => removeEventListener("hashchange", update);
  }, []);
  const legacy: Record<string, [string, string | undefined]> = { lab: ["network", undefined], agents: ["harnesses", undefined], director: ["show", undefined], docs: ["settings", "harness-registration"], api: ["settings", "apis"], build: ["settings", "network"] };
  return legacy[parts[0]] ?? [parts[0] || "network", parts[1]];
}

function useTick(ms = 1000) {
  const [, setTick] = useState(0);
  useEffect(() => { const id = setInterval(() => setTick((n) => n + 1), ms); return () => clearInterval(id); }, [ms]);
}

/** Tells the Director a wall is open, and when somebody touches the console: that stops attract mode. */
function usePresence(wall: boolean) {
  const { user, data } = useLive();
  const allowed = user?.role === "operator" || user?.role === "admin";
  const attracting = !!(data?.show?.running && data.show.attract);
  useEffect(() => {
    if (!allowed) return;
    let sent = 0;
    const send = (input: boolean) => { api("/api/show/presence", { method: "POST", json: { wall, input } }).catch(() => {}); };
    const touched = () => {
      if (Date.now() - sent < (attracting ? 1_000 : 15_000)) return;
      sent = Date.now();
      send(true);
    };
    if (wall) send(false);
    const beat = wall ? setInterval(() => send(false), 30_000) : undefined;
    addEventListener("pointerdown", touched, true);
    addEventListener("keydown", touched, true);
    return () => { clearInterval(beat); removeEventListener("pointerdown", touched, true); removeEventListener("keydown", touched, true); };
  }, [allowed, wall, attracting]);
}

function Masthead({ route }: { route: string }) {
  const { connected, signedOut, user, data } = useLive();
  const open = data?.incidents.filter((incident) => incident.status === "open").length ?? 0;
  const policy = data?.policy;
  const live = connected && !data?.collector_error;
  return (
    <header className="masthead">
      <a className="brand" href="#/network"><span>A</span>AutoNet Arena</a>
      <a className="tmf-badge" href="#/settings/tmf" title="TMF639 · TMF642 · TMF621 · TMF652 v4 Open APIs">TM Forum Open APIs</a>
      <nav className="tabs">
        {ROUTES.map((item) => (
          <a key={item.path} href={`#/${item.path}`} className={route === item.path ? "on" : ""}>
            {item.label}{item.path === "incidents" && open ? <em>{open}</em> : null}
          </a>
        ))}
      </nav>
      <div className="mast-actions">
        <span className="indicator" data-state={live ? "healthy" : "fault"} title={data?.collector_error ?? ""}>
          {connected ? (live ? "Telemetry live" : "Telemetry error") : signedOut ? "Not signed in" : "Reconnecting"}</span>
        {data?.lab.active_faults ? <span className="indicator" data-state="working">Lab faults active</span> : null}
        {data && <><span className={`level-badge l${policy?.level}`}>L{policy?.level}{policy?.two_person ? " · 2-person" : ""}</span>
        <button className={`quiet kill ${policy?.kill_switch ? "on" : ""}`}
                onClick={() => api("/api/policy", { method: "POST", json: { kill_switch: !policy?.kill_switch } })}
                title="Stops every automatic action; proposals then wait for a person.">
          {policy?.kill_switch ? "Automation stopped" : "Kill switch"}
        </button></>}
        <a className="quiet" href="#/show" target="_blank" rel="noreferrer">Show wall</a>
        <span className="who">{user ? user.name : "signed out"}</span>
      </div>
    </header>
  );
}

function Toasts() {
  const toasts = useToasts();
  return <div className="toasts">{toasts.map((t) => <div key={t.id} className={`toast ${t.error ? "error" : ""}`}>{t.text}</div>)}</div>;
}

export default function App() {
  const [route, param] = useRoute();
  const { data } = useLive();
  useTick();
  usePresence(route === "show");
  if (route === "show") return data ? <ShowWall /> : <main className="page"><NoLiveData /></main>;
  const View = { network: Network, incidents: Incidents, harnesses: Agents, settings: Settings }[route] ?? Network;
  return (
    <>
      <Masthead route={route} />
      <main className={`page page-${route}`}>{data ? <View param={param} /> : <NoLiveData />}</main>
      <Toasts />
    </>
  );
}
