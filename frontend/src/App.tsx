import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { api } from "./api";
import { getToken, setToken } from "./auth";
import { MapView } from "./components/MapView";
import { TopologyView } from "./components/TopologyView";
import { ServicesView } from "./components/ServicesView";
import { IncidentsView } from "./components/IncidentsView";
import { DeploymentsView } from "./components/DeploymentsView";
import { HarnessesView } from "./components/HarnessesView";
import { InventoryView } from "./components/InventoryView";
import { FaultDrawer } from "./components/FaultDrawer";
import type {
  AssuranceState, Fault, FaultTarget, Harness, MapData, ManagedStatus,
} from "./types";

const TABS = [
  ["topology", "Topology"],
  ["services", "Services"],
  ["map", "US map"],
  ["incidents", "Incidents"],
  ["deployments", "Deployments"],
  ["harnesses", "Harnesses"],
  ["inventory", "Inventory"],
  ["configuration", "Configuration"],
] as const;
type Tab = (typeof TABS)[number][0];
type User = { name: string; role: string; partner_id?: string | null };

export default function App() {
  const [tab, setTab] = useState<Tab>("topology");
  const [mapData, setMapData] = useState<MapData | null>(null);
  const [assurance, setAssurance] = useState<AssuranceState | null>(null);
  const [managed, setManaged] = useState<ManagedStatus | null>(null);
  const [harnesses, setHarnesses] = useState<Harness[]>([]);
  const [faults, setFaults] = useState<Fault[]>([]);
  const [live, setLive] = useState<any>(null);
  const [notice, setNotice] = useState("");
  const [user, setUser] = useState<User | null>(null);
  const [signIn, setSignIn] = useState(false);
  const [draft, setDraft] = useState("");
  const [drawer, setDrawer] = useState(false);
  const [drawerTarget, setDrawerTarget] = useState<string | null>(null);

  function openFaultDrawer(target?: string) {
    setDrawerTarget(target ?? null);
    setDrawer(true);
  }

  const loadMap = useCallback(async () => {
    try {
      setMapData(await api<MapData>("/api/map"));
    } catch (error) {
      setNotice(String(error));
    }
  }, []);
  const loadAssurance = useCallback(async () => {
    try {
      setAssurance(await api<AssuranceState>("/api/assurance/state"));
    } catch (error) {
      setNotice(String(error));
    }
  }, []);
  const loadManaged = useCallback(async () => {
    try {
      setManaged(await api<ManagedStatus>("/api/managed/status"));
    } catch {
      setManaged({ available: false });
    }
  }, []);
  const loadHarnesses = useCallback(async () => {
    try {
      setHarnesses(await api<Harness[]>("/api/harnesses"));
    } catch (error) {
      setNotice(String(error));
    }
  }, []);

  useEffect(() => {
    api<Fault[]>("/api/assurance/faults").then(setFaults).catch(() => setFaults([]));
  }, []);

  const names = useMemo(() => Object.fromEntries(
    (mapData?.entities ?? []).map(entity => [entity.id, entity.name]),
  ), [mapData]);

  const refreshAll = useCallback(async () => {
    await Promise.all([loadAssurance(), loadMap(), loadManaged()]);
  }, [loadAssurance, loadMap, loadManaged]);

  const faultTargets = useMemo<FaultTarget[]>(() => {
    const entities = (mapData?.entities ?? [])
      .filter(entity => entity.kind === "gnb" || entity.kind === "cran_site")
      .map(entity => ({
        id: entity.id,
        name: entity.name,
        kind: entity.kind === "gnb" ? "cell" : "site",
      }));
    return [...entities, { id: "managed-region", name: "Whole managed region", kind: "region" }];
  }, [mapData]);

  useEffect(() => {
    loadMap();
    loadAssurance();
    loadManaged();
    loadHarnesses();
    if (getToken()) {
      api<User>("/api/auth/whoami").then(setUser).catch(() => {
        setToken("");
        setUser(null);
      });
    }
    const mapTimer = setInterval(() => {
      loadMap();
      loadManaged();
    }, 4000);
    const assuranceTimer = setInterval(loadAssurance, 5000);
    return () => {
      clearInterval(mapTimer);
      clearInterval(assuranceTimer);
    };
  }, [loadMap, loadAssurance, loadManaged, loadHarnesses]);

  useEffect(() => {
    const protocol = location.protocol === "https:" ? "wss" : "ws";
    const socket = new WebSocket(`${protocol}://${location.host}/ws/live`);
    socket.onmessage = event => {
      try {
        const message = JSON.parse(event.data);
        setLive((previous: any) => message.summary
          ? message
          : previous ? { ...previous, ...message, summary: previous.summary } : message);
      } catch {
        /* ignore malformed frames */
      }
    };
    socket.onerror = () => setLive(null);
    return () => socket.close();
  }, []);

  const addGnb = useCallback(async (body: { action: string; gnb: string; cran: string; ues: number }) => {
    const order = await api<{ id: string; state: string }>("/api/managed/orders", {
      method: "POST", body, console: true,
    });
    setNotice(`TMF652 order ${order.id}: ${order.state}`);
    for (const delay of [3000, 10000, 20000]) {
      setTimeout(() => {
        loadMap();
        loadManaged();
      }, delay);
    }
    return `${order.id} · ${order.state}`;
  }, [loadMap, loadManaged]);

  async function submitSignIn(event: FormEvent) {
    event.preventDefault();
    const token = draft.trim();
    if (!token) return;
    setToken(token);
    try {
      const me = await api<User>("/api/auth/whoami");
      setUser(me);
      setSignIn(false);
      setDraft("");
      setNotice(`Signed in as ${me.name} (${me.role})`);
    } catch (error) {
      setToken("");
      setUser(null);
      setNotice(String(error));
    }
  }

  function signOut() {
    setToken("");
    setUser(null);
    setNotice("Signed out; using the local console operator.");
  }

  const canWrite = !user || user.role === "operator" || user.role === "admin";
  const openIncidents = assurance?.incidents.filter(incident => incident.status === "open").length ?? 0;
  const probes = managed?.summary?.ues ? managed.summary : live?.summary;

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">A</span> AutoNet Arena</div>
        <nav className="tabs" aria-label="Console areas">
          {TABS.map(([key, label]) => (
            <button key={key} type="button"
              className={tab === key ? "tab active" : "tab"}
              onClick={() => setTab(key)}>
              {label}{key === "incidents" && openIncidents ? ` (${openIncidents})` : ""}
            </button>
          ))}
        </nav>
        <div className="top-actions">
          <span className="chip">
            {probes ? `${probes.probes_ok}/${probes.ues} probes` : "connecting"}
          </span>
          <span className="chip">{user ? `${user.name} · ${user.role}` : "local operator"}</span>
          {canWrite && (
            <button type="button" className="button primary" onClick={() => openFaultDrawer()}>
              Inject fault{assurance?.injections?.length ? ` (${assurance.injections.length})` : ""}
            </button>
          )}
          {user ? (
            <button type="button" className="button secondary" onClick={signOut}>Sign out</button>
          ) : (
            <button type="button" className="button secondary" onClick={() => setSignIn(value => !value)}>
              Sign in
            </button>
          )}
          <a href="/partner.html">Partner portal</a>
        </div>
        {signIn && !user && (
          <form className="signin" onSubmit={submitSignIn}>
            <input type="password" value={draft} onChange={event => setDraft(event.target.value)}
              placeholder="Bearer token" autoComplete="off" />
            <button type="submit" className="button primary">Use token</button>
          </form>
        )}
      </header>
      <main className="content">
        {tab === "topology" && <TopologyView data={mapData} assurance={assurance} onFault={openFaultDrawer} />}
        {tab === "services" && <ServicesView data={mapData} onFault={openFaultDrawer} />}
        {tab === "map" && <MapView data={mapData} onAdd={addGnb} canWrite={canWrite} onFault={openFaultDrawer} />}
        {tab === "incidents" && (
          <IncidentsView state={assurance} refresh={loadAssurance} notify={setNotice} canWrite={canWrite}
            userName={user?.name ?? null} names={names} />
        )}
        {tab === "deployments" && (
          <DeploymentsView managed={managed} refresh={loadManaged} notify={setNotice} canWrite={canWrite} />
        )}
        {tab === "harnesses" && (
          <HarnessesView harnesses={harnesses} incidents={assurance?.incidents ?? []}
            notify={setNotice} canWrite={canWrite} names={names} />
        )}
        {tab === "inventory" && <InventoryView data={mapData} />}
        {tab === "configuration" && (
          <iframe className="config-frame" src="/config.html?embed=1" title="Configuration" />
        )}
        {notice && <p className="notice">{notice}</p>}
      </main>
      <FaultDrawer open={drawer} onClose={() => setDrawer(false)} state={assurance}
        faults={faults} targets={faultTargets} names={names} canWrite={canWrite}
        notify={setNotice} refresh={refreshAll} presetTarget={drawerTarget} />
    </div>
  );
}