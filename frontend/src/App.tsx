import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { MapView } from "./components/MapView";
import { IncidentsView } from "./components/IncidentsView";
import { DeploymentsView } from "./components/DeploymentsView";
import { HarnessesView } from "./components/HarnessesView";
import { InventoryView } from "./components/InventoryView";
import type { AssuranceState, Harness, MapData, ManagedStatus } from "./types";

const TABS = [
  ["map", "US map"],
  ["incidents", "Incidents"],
  ["deployments", "Deployments"],
  ["harnesses", "Harnesses"],
  ["inventory", "Inventory"],
] as const;
type Tab = (typeof TABS)[number][0];

export default function App() {
  const [tab, setTab] = useState<Tab>("map");
  const [mapData, setMapData] = useState<MapData | null>(null);
  const [assurance, setAssurance] = useState<AssuranceState | null>(null);
  const [managed, setManaged] = useState<ManagedStatus | null>(null);
  const [harnesses, setHarnesses] = useState<Harness[]>([]);
  const [live, setLive] = useState<any>(null);
  const [notice, setNotice] = useState("");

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
    loadMap();
    loadAssurance();
    loadManaged();
    loadHarnesses();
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

  const openIncidents = assurance?.incidents.filter(incident => incident.status === "open").length ?? 0;
  const probes = live?.summary ?? managed?.summary;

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
          <a href="/config.html">Configuration</a>
          <a href="/partner.html">Partner portal</a>
          <a href="/">Classic console</a>
        </div>
      </header>
      <main className="content">
        {tab === "map" && <MapView data={mapData} onAdd={addGnb} />}
        {tab === "incidents" && (
          <IncidentsView state={assurance} refresh={loadAssurance} notify={setNotice} />
        )}
        {tab === "deployments" && (
          <DeploymentsView managed={managed} refresh={loadManaged} notify={setNotice} />
        )}
        {tab === "harnesses" && (
          <HarnessesView harnesses={harnesses} incidents={assurance?.incidents ?? []} notify={setNotice} />
        )}
        {tab === "inventory" && <InventoryView data={mapData} />}
        {notice && <p className="notice">{notice}</p>}
      </main>
    </div>
  );
}