import { useEffect, useRef, useState, type FormEvent } from "react";
import maplibregl, { Map as MLMap } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import statesTopo from "us-atlas/states-10m.json";
import { feature } from "topojson-client";
import type { MapData, MapEntity } from "../types";

const STATES = feature(statesTopo as any, (statesTopo as any).objects.states) as any;
const EMPTY = { type: "FeatureCollection", features: [] } as any;
const COLOR = [
  "match", ["get", "status"],
  "healthy", "#76B900", "fault", "#ff5c5c", "pending", "#f5b942", "#7f8c86",
] as any;

type Props = {
  data: MapData | null;
  onAdd: (body: { action: string; gnb: string; cran: string; ues: number }) => Promise<string>;
};

function nearestCran(data: MapData, lat: number, lng: number) {
  return data.managed_crans.reduce((best, cran) => {
    const distance = (cran.lat - lat) ** 2 + (cran.lon - lng) ** 2;
    const current = (best.lat - lat) ** 2 + (best.lon - lng) ** 2;
    return distance < current ? cran : best;
  }, data.managed_crans[0]);
}

export function MapView({ data, onAdd }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const dataRef = useRef<MapData | null>(null);
  const [selected, setSelected] = useState<MapEntity | null>(null);
  const [clicked, setClicked] = useState<{ lat: number; lng: number } | null>(null);
  const [form, setForm] = useState<{ name: string; cran: string; ues: number } | null>(null);
  const [order, setOrder] = useState("");
  const [busy, setBusy] = useState(false);
  dataRef.current = data;

  function pushSources(map: MLMap, next: MapData | null) {
    if (!next || !map.isStyleLoaded()) return;
    const points = (kind: string) => ({
      type: "FeatureCollection",
      features: next.entities
        .filter(entity => entity.kind === kind)
        .map(entity => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: [entity.lon, entity.lat] },
          properties: entity,
        })),
    });
    (map.getSource("crans") as any)?.setData(points("cran_site"));
    (map.getSource("gnbs") as any)?.setData(points("gnb"));
    const nfs = {
      type: "FeatureCollection",
      features: next.entities
        .filter(entity => ["network_function", "edge_app"].includes(entity.kind))
        .map(entity => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: [entity.lon, entity.lat] },
          properties: entity,
        })),
    };
    (map.getSource("nfs") as any)?.setData(nfs);
  }

  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: {
        version: 8,
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#0b0f0c" } }],
      },
      center: [-98, 39],
      zoom: 3.2,
      attributionControl: false,
    } as any);
    mapRef.current = map;
    map.on("load", () => {
      map.addSource("states", { type: "geojson", data: STATES } as any);
      map.addLayer({
        id: "states", type: "fill", source: "states",
        paint: { "fill-color": "#152019", "fill-outline-color": "#2f4034" },
      } as any);
      map.addSource("crans", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "crans", type: "circle", source: "crans",
        paint: {
          "circle-radius": ["case", ["==", ["get", "source"], "managed"], 11, 7],
          "circle-color": COLOR,
          "circle-stroke-width": 2, "circle-stroke-color": "#0b0f0c",
        },
      } as any);
      map.addSource("gnbs", {
        type: "geojson", data: EMPTY, cluster: true, clusterRadius: 38, clusterMaxZoom: 6,
      } as any);
      map.addLayer({
        id: "gnb-clusters", type: "circle", source: "gnbs",
        filter: ["has", "point_count"],
        paint: {
          "circle-color": "#76B900",
          "circle-radius": ["step", ["get", "point_count"], 10, 20, 15, 100, 20, 500, 24],
          "circle-opacity": 0.85,
        },
      } as any);
      map.addLayer({
        id: "gnb-cluster-count", type: "symbol", source: "gnbs",
        filter: ["has", "point_count"],
        layout: { "text-field": "{point_count_abbreviated}", "text-size": 11 },
        paint: { "text-color": "#0b0f0c" },
      } as any);
      map.addLayer({
        id: "gnb-points", type: "circle", source: "gnbs",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": 4, "circle-color": COLOR,
          "circle-stroke-width": 1, "circle-stroke-color": "#0b0f0c",
        },
      } as any);
      map.addSource("nfs", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "nfs", type: "circle", source: "nfs",
        paint: {
          "circle-radius": 5, "circle-color": "#4aa3ff",
          "circle-stroke-width": 1, "circle-stroke-color": "#0b0f0c",
        },
      } as any);
      map.on("click", "crans", (event: any) => {
        const item = event.features?.[0];
        if (item) setSelected(item.properties as MapEntity);
      });
      map.on("click", "gnb-points", (event: any) => {
        const item = event.features?.[0];
        if (!item) return;
        const properties = item.properties as MapEntity;
        new maplibregl.Popup()
          .setLngLat(event.lngLat)
          .setHTML(`<strong>${properties.name}</strong><br/>${properties.status} · ${properties.healthy}/${properties.expected} probes`)
          .addTo(map);
      });
      map.on("click", "gnb-clusters", (event: any) => {
        const item = event.features?.[0];
        if (item) {
          map.easeTo({ center: (item.geometry as any).coordinates, zoom: Math.min(map.getZoom() + 2, 10) });
        }
      });
      map.on("click", (event: any) => setClicked({ lat: event.lngLat.lat, lng: event.lngLat.lng }));
      pushSources(map, dataRef.current);
    });
    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (mapRef.current) pushSources(mapRef.current, data);
  }, [data]);

  function openForm() {
    if (!data || !data.managed_crans.length) return;
    const point = clicked ?? {
      lat: mapRef.current?.getCenter().lat ?? 32.78,
      lng: mapRef.current?.getCenter().lng ?? -96.8,
    };
    const cran = nearestCran(data, point.lat, point.lng);
    setForm({ name: `gnb-arena-${Math.floor(Date.now() / 1000) % 10000}`, cran: cran.id, ues: 2 });
    setOrder("");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form || busy) return;
    setBusy(true);
    try {
      setOrder(`Submitting TMF652 order…`);
      const state = await onAdd({ action: "add", gnb: form.name, cran: form.cran, ues: form.ues });
      setOrder(`Order ${state}`);
      setForm(null);
    } catch (error) {
      setOrder(String(error));
    } finally {
      setBusy(false);
    }
  }

  const counts = data?.counts ?? {};
  return (
    <div className="map-layout">
      <div className="map-wrap">
        <div ref={container} className="map-canvas" />
        <div className="map-toolbar">
          <button type="button" className="button primary" onClick={openForm}
            disabled={!data?.managed_crans.length}>
            Add gNodeB here
          </button>
          <span className="chip">
            {clicked ? `${clicked.lat.toFixed(2)}, ${clicked.lng.toFixed(2)}` : "Click the map to choose a location"}
          </span>
          {!data?.managed_crans.length && <span className="chip">No managed C-RAN yet</span>}
        </div>
        <div className="map-legend">
          <span><i className="dot healthy" /> healthy</span>
          <span><i className="dot fault" /> fault</span>
          <span><i className="dot pending" /> pending</span>
          <span><i className="dot managed" /> managed C-RAN</span>
        </div>
        {selected && (
          <div className="map-selected">
            <button type="button" className="close" onClick={() => setSelected(null)}>×</button>
            <strong>{selected.name}</strong>
            <span className="muted">{selected.id} · {selected.source}</span>
            <span>{selected.healthy ?? 0}/{selected.expected ?? 0} probes · {selected.cells ?? 0} gNodeBs</span>
          </div>
        )}
        {form && (
          <form className="map-form" onSubmit={submit}>
            <h3>Add gNodeB via TMF652</h3>
            <label>Name
              <input value={form.name} onChange={event => setForm({ ...form, name: event.target.value })} required />
            </label>
            <label>C-RAN
              <select value={form.cran} onChange={event => setForm({ ...form, cran: event.target.value })}>
                {data?.managed_crans.map(cran => <option key={cran.id} value={cran.id}>{cran.id}</option>)}
              </select>
            </label>
            <label>UEs
              <input type="number" min={1} max={100} value={form.ues}
                onChange={event => setForm({ ...form, ues: Number(event.target.value) })} />
            </label>
            <div className="form-actions">
              <button type="submit" className="button primary" disabled={busy}>Submit order</button>
              <button type="button" className="button secondary" onClick={() => setForm(null)}>Cancel</button>
            </div>
          </form>
        )}
      </div>
      <aside className="map-aside">
        <h2>Network</h2>
        <div className="stat-grid">
          <div><strong>{counts.cran_site ?? 0}</strong><span>C-RANs</span></div>
          <div><strong>{counts.gnb ?? 0}</strong><span>gNodeBs</span></div>
          <div><strong>{counts.network_function ?? 0}</strong><span>NFs</span></div>
          <div><strong>{counts.cell_site ?? 0}</strong><span>cell sites</span></div>
        </div>
        <p className="muted">Click a C-RAN for its cells, or the map and then <strong>Add gNodeB here</strong>.
          The order runs through TMF652 and the map refreshes when it completes.</p>
        {order && <p className="order-state">{order}</p>}
        <div className="source-list">
          {Object.entries(counts).sort().map(([kind, value]) => (
            <span key={kind} className="chip">{kind}: {value}</span>
          ))}
        </div>
      </aside>
    </div>
  );
}