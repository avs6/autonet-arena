import { useEffect, useRef, useState, type FormEvent } from "react";
import maplibregl, { Map as MLMap, Marker } from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { ArcLayer, ScatterplotLayer } from "@deck.gl/layers";
import { Protocol } from "pmtiles";
import statesTopo from "us-atlas/states-10m.json";
import { feature } from "topojson-client";
import type { MapData, MapEntity } from "../types";

const STATES = feature(statesTopo as any, (statesTopo as any).objects.states) as any;
const EMPTY = { type: "FeatureCollection", features: [] } as any;
const ENV = (import.meta as any).env ?? {};
const BASEMAP_TILES = ENV.VITE_BASEMAP_TILES as string | undefined;
const BASEMAP_STYLE = ENV.VITE_BASEMAP_STYLE_URL as string | undefined;
const PMTILES_URL = ENV.VITE_PMTILES_URL as string | undefined;
const HAS_BASEMAP = Boolean(BASEMAP_STYLE || BASEMAP_TILES || PMTILES_URL);
if (PMTILES_URL) {
  try {
    maplibregl.addProtocol("pmtiles", new Protocol().tile as any);
  } catch {
    /* another bundle already registered the protocol */
  }
}
const COLOR = [
  "match", ["get", "status"],
  "healthy", "#76B900", "fault", "#ff5c5c", "pending", "#f5b942", "#7f8c86",
] as any;

const GRID = { type: "FeatureCollection", features: [] as any[] };
const line = (a: number[], b: number[]) => ({
  type: "Feature", geometry: { type: "LineString", coordinates: [a, b] }, properties: {},
});
for (let lon = -125; lon <= -65; lon += 5) GRID.features.push(line([lon, 24], [lon, 50]));
for (let lat = 25; lat <= 50; lat += 5) GRID.features.push(line([-125, lat], [-66, lat]));

function centroid(geometry: any): [number, number] {
  const points: number[][] = [];
  const walk = (value: any) => {
    if (Array.isArray(value) && typeof value[0] === "number") points.push(value as number[]);
    else if (Array.isArray(value)) value.forEach(walk);
  };
  walk(geometry?.coordinates);
  if (!points.length) return [-96, 38];
  const sum = points.reduce((acc, point) => [acc[0] + point[0], acc[1] + point[1]], [0, 0]);
  return [sum[0] / points.length, sum[1] / points.length];
}

function deckLayers(data: MapData | null, pulse: number, selectedId: string | null) {
  const faults = data?.entities.filter(entity => entity.kind === "gnb" && entity.status === "fault") ?? [];
  const children = selectedId && data
    ? data.entities.filter(entity => entity.kind === "gnb" && entity.cran === selectedId)
      .map(entity => entity.id)
    : [];
  const allowed = new Set(selectedId ? [selectedId, ...children] : []);
  const arcs = selectedId && data
    ? data.links.filter(link => allowed.has(link.a) || allowed.has(link.b))
    : [];
  const radius = 32000 + 22000 * (0.5 + 0.5 * Math.sin(pulse / 3));
  return [
    new ArcLayer({
      id: "selected-arcs", data: arcs as any, pickable: false,
      getSourcePosition: (item: any) => item.from,
      getTargetPosition: (item: any) => item.to,
      getSourceColor: [74, 163, 255, 170], getTargetColor: [118, 185, 0, 160],
      getWidth: 1.4, greatCircle: true,
    }),
    new ScatterplotLayer({
      id: "fault-pulse", data: faults as any, pickable: false,
      getPosition: (item: any) => [item.lon, item.lat], getRadius: radius,
      radiusUnits: "meters", getFillColor: [255, 92, 92, 70], stroked: false,
    }),
  ];
}

type Props = {
  data: MapData | null;
  onAdd: (body: { action: string; gnb: string; cran: string; ues: number }) => Promise<string>;
  canWrite: boolean;
};

type LayerKey = "crans" | "gnbs" | "nfs" | "links";

function nearestCran(data: MapData, lat: number, lng: number) {
  return data.managed_crans.reduce((best, cran) => {
    const distance = (cran.lat - lat) ** 2 + (cran.lon - lng) ** 2;
    const current = (best.lat - lat) ** 2 + (best.lon - lng) ** 2;
    return distance < current ? cran : best;
  }, data.managed_crans[0]);
}

export function MapView({ data, onAdd, canWrite }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const dataRef = useRef<MapData | null>(null);
  const [selected, setSelected] = useState<MapEntity | null>(null);
  const [clicked, setClicked] = useState<{ lat: number; lng: number } | null>(null);
  const [form, setForm] = useState<{ name: string; cran: string; ues: number } | null>(null);
  const [order, setOrder] = useState("");
  const [busy, setBusy] = useState(false);
  const [pulse, setPulse] = useState(0);
  const [query, setQuery] = useState("");
  const [show, setShow] = useState<Record<LayerKey, boolean>>({
    crans: true, gnbs: true, nfs: true, links: true,
  });
  dataRef.current = data;

  useEffect(() => {
    const timer = setInterval(() => setPulse(value => (value + 1) % 20), 250);
    return () => clearInterval(timer);
  }, []);

  function pushSources(map: MLMap, next: MapData | null) {
    if (!next || !map.isStyleLoaded()) return;
    const points = (kind: string) => ({
      type: "FeatureCollection",
      features: next.entities.filter(entity => entity.kind === kind).map(entity => ({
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
    const links = {
      type: "FeatureCollection",
      features: (next.links ?? []).map(link => ({
        type: "Feature",
        geometry: { type: "LineString", coordinates: [link.from, link.to] },
        properties: { id: link.id, type: link.type },
      })),
    };
    (map.getSource("links") as any)?.setData(links);
  }

  function applyVisibility(next: Record<LayerKey, boolean>) {
    const map = mapRef.current;
    if (!map) return;
    const groups: Record<LayerKey, string[]> = {
      crans: ["crans"], gnbs: ["gnb-clusters", "gnb-points"],
      nfs: ["nfs"], links: ["links"],
    };
    for (const key of Object.keys(groups) as LayerKey[]) {
      for (const id of groups[key]) {
        if (map.getLayer(id)) {
          map.setLayoutProperty(id, "visibility", next[key] ? "visible" : "none");
        }
      }
    }
  }

  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      style: BASEMAP_STYLE ? BASEMAP_STYLE : {
        version: 8,
        sources: {},
        layers: [{ id: "bg", type: "background", paint: { "background-color": "#071019" } }],
      },
      center: [-98, 39],
      zoom: 3.2,
      attributionControl: false,
    } as any);
    mapRef.current = map;
    map.on("load", () => {
      const tiles = PMTILES_URL
        ? `pmtiles://${PMTILES_URL}/{z}/{x}/{y}`
        : BASEMAP_TILES;
      if (tiles) {
        map.addSource("basemap", {
          type: "raster", tiles: [tiles], tileSize: 256, attribution: "Basemap",
        } as any);
        map.addLayer({
          id: "basemap", type: "raster", source: "basemap",
          paint: { "raster-opacity": 0.72 },
        } as any);
      }
      map.addSource("grid", { type: "geojson", data: GRID } as any);
      map.addLayer({
        id: "grid", type: "line", source: "grid",
        paint: { "line-color": "#1d3229", "line-width": 0.6, "line-opacity": 0.6 },
      } as any);
      map.addSource("states", { type: "geojson", data: STATES } as any);
      map.addLayer({
        id: "states", type: "fill", source: "states",
        paint: { "fill-color": "#132019", "fill-opacity": HAS_BASEMAP ? 0.25 : 0.9 },
      } as any);
      map.addLayer({
        id: "state-borders", type: "line", source: "states",
        paint: { "line-color": "#2f4034", "line-width": 0.8 },
      } as any);

      map.addSource("links", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "links", type: "line", source: "links",
        paint: {
          "line-color": "#4aa3ff",
          "line-width": 0.7,
          "line-opacity": ["interpolate", ["linear"], ["zoom"], 3, 0.12, 6, 0.45],
        },
      } as any);
      map.addSource("crans", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "crans", type: "circle", source: "crans",
        paint: {
          "circle-radius": ["case", ["==", ["get", "source"], "managed"], 11, 7],
          "circle-color": COLOR,
          "circle-stroke-width": 2, "circle-stroke-color": "#071019",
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
        id: "gnb-points", type: "circle", source: "gnbs",
        filter: ["!", ["has", "point_count"]],
        paint: {
          "circle-radius": 4, "circle-color": COLOR,
          "circle-stroke-width": 1, "circle-stroke-color": "#071019",
        },
      } as any);
      map.addSource("nfs", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "nfs", type: "circle", source: "nfs",
        paint: {
          "circle-radius": 5, "circle-color": "#4aa3ff",
          "circle-stroke-width": 1, "circle-stroke-color": "#071019",
        },
      } as any);
      map.addSource("selected", { type: "geojson", data: EMPTY } as any);
      map.addLayer({
        id: "selected", type: "circle", source: "selected",
        paint: {
          "circle-radius": 18, "circle-color": "#00000000",
          "circle-stroke-width": 2, "circle-stroke-color": "#a6e22e",
        },
      } as any);

      overlayRef.current = new MapboxOverlay({ interleaved: false, layers: [] });
      map.addControl(overlayRef.current as any);

      map.on("click", "crans", (event: any) => {
        const item = event.features?.[0];
        if (item) selectCran(item.properties as MapEntity);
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
        if (item) map.easeTo({ center: (item.geometry as any).coordinates, zoom: Math.min(map.getZoom() + 2, 10) });
      });
      map.on("click", (event: any) => setClicked({ lat: event.lngLat.lat, lng: event.lngLat.lng }));
      for (const layer of ["crans", "gnb-points"]) {
        map.on("mouseenter", layer, () => { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; });
      }

      const stateMarkers: Marker[] = STATES.features.map((item: any) => {
        const [lon, lat] = centroid(item.geometry);
        const element = document.createElement("div");
        element.className = "state-label";
        element.textContent = item.properties?.name ?? "";
        return new Marker({ element, anchor: "center" }).setLngLat([lon, lat]).addTo(map);
      });
      const updateLabels = () => {
        const visible = map.getZoom() < 5;
        stateMarkers.forEach(marker => {
          marker.getElement().style.display = visible ? "" : "none";
        });
      };
      map.on("zoom", updateLabels);
      updateLabels();
      pushSources(map, dataRef.current);
      applyVisibility(show);
    });
    return () => {
      map.remove();
      mapRef.current = null;
      overlayRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (mapRef.current) pushSources(mapRef.current, data);
  }, [data]);

  useEffect(() => {
    overlayRef.current?.setProps({ layers: deckLayers(data, pulse, selected?.id ?? null) as any });
  }, [data, pulse, selected]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    const source = map.getSource("selected") as any;
    if (!source) return;
    source.setData(selected ? {
      type: "FeatureCollection",
      features: [{
        type: "Feature",
        geometry: { type: "Point", coordinates: [selected.lon, selected.lat] },
        properties: selected,
      }],
    } : EMPTY);
  }, [selected]);

  function selectCran(entity: MapEntity) {
    setSelected(entity);
    const current = dataRef.current;
    const children = (current?.entities ?? []).filter(item => item.kind === "gnb" && item.cran === entity.id);
    if (children.length && mapRef.current) {
      const lons = children.map(item => item.lon);
      const lats = children.map(item => item.lat);
      mapRef.current.fitBounds(
        [[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
        { padding: 90, maxZoom: 9, duration: 700 },
      );
    } else {
      mapRef.current?.flyTo({ center: [entity.lon, entity.lat], zoom: 8 });
    }
  }

  function locate() {
    const needle = query.trim().toLowerCase();
    if (!needle || !data) return;
    const hit = data.entities.find(entity =>
      entity.id.toLowerCase().includes(needle) || entity.name.toLowerCase().includes(needle));
    if (!hit) return;
    if (hit.kind === "cran_site") selectCran(hit);
    else mapRef.current?.flyTo({ center: [hit.lon, hit.lat], zoom: 8 });
  }

  function toggle(key: LayerKey) {
    const next = { ...show, [key]: !show[key] };
    setShow(next);
    applyVisibility(next);
  }

  function openForm() {
    if (!canWrite || !data || !data.managed_crans.length) return;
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
      setOrder("Submitting TMF652 order…");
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
  const crans = (data?.entities ?? [])
    .filter(entity => entity.kind === "cran_site")
    .sort((left, right) => (left.source === right.source
      ? left.name.localeCompare(right.name)
      : left.source === "managed" ? -1 : 1));

  return (
    <div className="map-layout">
      <div className="map-wrap">
        <div ref={container} className="map-canvas" />
        <div className="map-toolbar">
          <input className="map-search" value={query} onChange={event => setQuery(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter") locate(); }}
            placeholder="Find gNodeB, C-RAN, NF" />
          <button type="button" className="button secondary" onClick={locate}>Locate</button>
          <button type="button" className="button primary" onClick={openForm}
            disabled={!canWrite || !data?.managed_crans.length}>Add gNodeB here</button>
          {!canWrite && <span className="chip">read-only</span>}
          <button type="button" className="button secondary"
            onClick={() => mapRef.current?.flyTo({ center: [-98, 39], zoom: 3.2 })}>Reset view</button>
          <span className="chip">
            {clicked ? `${clicked.lat.toFixed(2)}, ${clicked.lng.toFixed(2)}` : "Click the map"}
          </span>
        </div>
        <div className="map-toggles">
          {(["crans", "gnbs", "nfs", "links"] as LayerKey[]).map(key => (
            <label key={key} className="toggle">
              <input type="checkbox" checked={show[key]} onChange={() => toggle(key)} />
              {key === "crans" ? "C-RANs" : key === "gnbs" ? "gNodeBs" : key === "nfs" ? "NFs" : "Links"}
            </label>
          ))}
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
            <span>{selected.healthy ?? 0}/{selected.expected ?? 0} probes · {selected.children ?? 0} gNodeBs</span>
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
          <div><strong>{counts.link ?? 0}</strong><span>links</span></div>
        </div>
        <input className="search" value={query} onChange={event => setQuery(event.target.value)}
          onKeyDown={event => { if (event.key === "Enter") locate(); }} placeholder="Find on map" />
        <div className="cran-list">
          {crans.slice(0, 120).map(cran => (
            <button type="button" key={cran.id}
              className={selected?.id === cran.id ? "cran-item active" : "cran-item"}
              onClick={() => selectCran(cran)}>
              <strong>{cran.name}</strong>
              <span>{cran.status} · {cran.healthy ?? 0}/{cran.expected ?? 0}</span>
            </button>
          ))}
        </div>
        {order && <p className="order-state">{order}</p>}
        <p className="muted">Arcs show inventory links; faulted gNodeBs pulse. Click a C-RAN for its cells,
          or the map and then <strong>Add gNodeB here</strong>.</p>
      </aside>
    </div>
  );
}