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

const BASEMAPS = {
  streets: {
    tiles: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
    attribution: "Esri, HERE, Garmin, © OpenStreetMap contributors",
  },
  dark: {
    tiles: "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
    attribution: "Esri, HERE, Garmin, © OpenStreetMap contributors",
  },
  satellite: {
    tiles: "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    attribution: "Esri, Maxar, Earthstar Geographics",
  },
} as const;
type BasemapKey = keyof typeof BASEMAPS;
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

/** Each entity is drawn at its inventory coordinate. */
function displayPositions(data: MapData | null): Map<string, [number, number]> {
  const positions = new Map<string, [number, number]>();
  for (const entity of data?.entities ?? []) {
    positions.set(entity.id, [entity.lon, entity.lat]);
  }
  return positions;
}

function deckLayers(data: MapData | null, positions: Map<string, [number, number]>,
                    pulse: number, selectedId: string | null) {
  const gnbs = (data?.entities ?? []).filter(entity => entity.kind === "gnb");
  const faults = gnbs.filter(entity => entity.status === "fault");
  const children = selectedId && data
    ? data.entities.filter(entity => entity.kind === "gnb" && entity.cran === selectedId).map(item => item.id)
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
      getPosition: (item: any) => positions.get(item.id) ?? [item.lon, item.lat],
      getRadius: radius, radiusUnits: "meters", getFillColor: [255, 92, 92, 70], stroked: false,
    }),
  ];
}

type Props = {
  data: MapData | null;
  onAdd: (body: { action: string; gnb: string; cran: string; ues: number }) => Promise<string>;
  canWrite: boolean;
  onFault?: (targetId: string) => void;
};

type LayerKey = "crans" | "gnbs" | "ues" | "nfs" | "links";

function nearestCran(data: MapData, lat: number, lng: number) {
  return data.managed_crans.reduce((best, cran) => {
    const distance = (cran.lat - lat) ** 2 + (cran.lon - lng) ** 2;
    const current = (best.lat - lat) ** 2 + (best.lon - lng) ** 2;
    return distance < current ? cran : best;
  }, data.managed_crans[0]);
}

export function MapView({ data, onAdd, canWrite, onFault }: Props) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const overlayRef = useRef<MapboxOverlay | null>(null);
  const dataRef = useRef<MapData | null>(null);
  const labelMarkers = useRef<Marker[]>([]);
  const fitted = useRef(false);
  const [selected, setSelected] = useState<MapEntity | null>(null);
  const [clicked, setClicked] = useState<{ lat: number; lng: number } | null>(null);
  const [form, setForm] = useState<{ name: string; cran: string; ues: number } | null>(null);
  const [order, setOrder] = useState("");
  const [busy, setBusy] = useState(false);
  const [pulse, setPulse] = useState(0);
  const [query, setQuery] = useState("");
  const [basemap, setBasemap] = useState<BasemapKey>(() => {
    const saved = localStorage.getItem("arenaBasemap") as BasemapKey | null;
    return saved && saved in BASEMAPS ? saved : "streets";
  });
  const [show, setShow] = useState<Record<LayerKey, boolean>>({
    crans: true, gnbs: true, ues: true, nfs: true, links: true,
  });
  dataRef.current = data;

  useEffect(() => {
    const timer = setInterval(() => setPulse(value => (value + 1) % 20), 250);
    return () => clearInterval(timer);
  }, []);

  function pushSources(map: MLMap, next: MapData | null) {
    if (!next) return;
    const positions = displayPositions(next);
    const gnbs = next.entities.filter(entity => entity.kind === "gnb");
    const collection = (kind: string) => ({
      type: "FeatureCollection",
      features: next.entities.filter(entity => entity.kind === kind).map(entity => ({
        type: "Feature",
        geometry: { type: "Point", coordinates: positions.get(entity.id) ?? [entity.lon, entity.lat] },
        properties: entity,
      })),
    });
    (map.getSource("crans") as any)?.setData(collection("cran_site"));
    (map.getSource("gnbs") as any)?.setData(collection("gnb"));
    (map.getSource("ues") as any)?.setData(collection("ue"));
    (map.getSource("nfs") as any)?.setData({
      type: "FeatureCollection",
      features: next.entities
        .filter(entity => ["network_function", "edge_app"].includes(entity.kind))
        .map(entity => ({
          type: "Feature",
          geometry: { type: "Point", coordinates: positions.get(entity.id) ?? [entity.lon, entity.lat] },
          properties: entity,
        })),
    });
    (map.getSource("links") as any)?.setData({
      type: "FeatureCollection",
      features: (next.links ?? []).map(link => ({
        type: "Feature",
        geometry: { type: "LineString", coordinates: [link.from, link.to] },
        properties: { id: link.id, type: link.type },
      })),
    });
    if (selected) {
      (map.getSource("selected") as any)?.setData({
        type: "FeatureCollection",
        features: [{
          type: "Feature",
          geometry: { type: "Point", coordinates: positions.get(selected.id) ?? [selected.lon, selected.lat] },
          properties: selected,
        }],
      });
    }
    if (!fitted.current && next.managed_crans.length) {
      fitted.current = true;
      const points = next.entities.filter(entity =>
        entity.source === "managed" && ["gnb", "ue"].includes(entity.kind));
      if (points.length) {
        const lons = points.map(entity => entity.lon);
        const lats = points.map(entity => entity.lat);
        map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
          { padding: 80, maxZoom: 13.5, duration: 700 });
      }
    }
  }

  function syncLabels(map: MLMap, next: MapData | null) {
    for (const marker of labelMarkers.current) marker.remove();
    labelMarkers.current = [];
    if (!next) return;
    const zoom = map.getZoom();
    const positions = displayPositions(next);
    const gnbs = next.entities.filter(entity => entity.kind === "gnb");
    const crans = next.entities.filter(entity => entity.kind === "cran_site");
    if (zoom >= 11 && gnbs.length <= 60) {
      for (const gnb of gnbs) {
        const element = document.createElement("div");
        element.className = `map-node-label gnb ${gnb.status ?? ""}`;
        element.textContent = `${gnb.name.replace(" gNodeB", "")} · ${gnb.ues ?? 0} UEs`;
        labelMarkers.current.push(new Marker({ element, anchor: "bottom", offset: [0, -10] })
          .setLngLat(positions.get(gnb.id) ?? [gnb.lon, gnb.lat]).addTo(map));
      }
    } else if (zoom >= 4.5 && zoom < 11 && crans.length <= 30) {
      for (const cran of crans) {
        const element = document.createElement("div");
        element.className = "map-node-label cran";
        element.textContent = `${cran.name} · ${cran.healthy ?? 0}/${cran.expected ?? 0}`;
        labelMarkers.current.push(new Marker({ element, anchor: "bottom", offset: [0, -12] })
          .setLngLat(positions.get(cran.id) ?? [cran.lon, cran.lat]).addTo(map));
      }
    }
  }

  function applyBasemap(map: MLMap, name: BasemapKey) {
    for (const key of Object.keys(BASEMAPS)) {
      if (map.getLayer(`basemap-${key}`)) {
        map.setLayoutProperty(`basemap-${key}`, "visibility", key === name ? "visible" : "none");
      }
    }
  }

  function applyVisibility(next: Record<LayerKey, boolean>) {
    const map = mapRef.current;
    if (!map) return;
    const groups: Record<LayerKey, string[]> = {
      crans: ["crans"], gnbs: ["gnbs"], ues: ["ues"], nfs: ["nfs"], links: ["links"],
    };
    for (const key of Object.keys(groups) as LayerKey[]) {
      for (const id of groups[key]) {
        if (map.getLayer(id)) map.setLayoutProperty(id, "visibility", next[key] ? "visible" : "none");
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
      zoom: 3.6,
      maxZoom: 19,
      attributionControl: { compact: true },
    } as any);
    mapRef.current = map;
    map.on("load", () => {
      const tiles = PMTILES_URL ? `pmtiles://${PMTILES_URL}/{z}/{x}/{y}` : BASEMAP_TILES;
      if (tiles) {
        map.addSource("basemap", { type: "raster", tiles: [tiles], tileSize: 256 } as any);
        map.addLayer({ id: "basemap", type: "raster", source: "basemap",
          paint: { "raster-opacity": 0.72 } } as any);
      }
      map.addSource("grid", { type: "geojson", data: GRID } as any);
      map.addLayer({ id: "grid", type: "line", source: "grid",
        paint: { "line-color": "#1d3229", "line-width": 0.6, "line-opacity": 0.6 } } as any);
      map.addSource("states", { type: "geojson", data: STATES } as any);
      map.addLayer({ id: "states", type: "fill", source: "states",
        paint: { "fill-color": "#132019", "fill-opacity": HAS_BASEMAP ? 0.25 : 0.9 } } as any);
      map.addLayer({ id: "state-borders", type: "line", source: "states",
        paint: { "line-color": "#2f4034", "line-width": 0.8 } } as any);

      for (const [key, spec] of Object.entries(BASEMAPS)) {
        map.addSource(`basemap-${key}`, {
          type: "raster", tiles: [spec.tiles], tileSize: 256,
          attribution: spec.attribution, maxzoom: 19,
        } as any);
        map.addLayer({
          id: `basemap-${key}`, type: "raster", source: `basemap-${key}`,
          layout: { visibility: key === basemap ? "visible" : "none" },
        } as any);
      }

      map.addSource("links", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "links", type: "line", source: "links",
        paint: { "line-color": "#4aa3ff", "line-width": 0.8,
          "line-opacity": ["interpolate", ["linear"], ["zoom"], 3, 0.12, 6, 0.5] } } as any);
      map.addSource("crans", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "crans", type: "circle", source: "crans", maxzoom: 12,
        paint: { "circle-radius": 9,
          "circle-color": COLOR, "circle-stroke-width": 2, "circle-stroke-color": "#071019" } } as any);
      map.addSource("gnbs", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "gnbs", type: "circle", source: "gnbs", minzoom: 7,
        paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, 4, 13, 8],
          "circle-color": COLOR, "circle-stroke-width": 1.5, "circle-stroke-color": "#071019" } } as any);
      map.addSource("ues", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "ues", type: "circle", source: "ues", minzoom: 10.5,
        paint: {
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 10.5, 2.5, 16, 6],
          "circle-color": ["match", ["get", "status"],
            "healthy", "#5bb8ff", "fault", "#ff5c5c", "pending", "#f5b942", "#8a9bb0"],
          "circle-stroke-width": 1, "circle-stroke-color": "#071019",
        } } as any);
      map.addSource("nfs", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "nfs", type: "circle", source: "nfs",
        paint: { "circle-radius": 4, "circle-color": "#4aa3ff",
          "circle-stroke-width": 1, "circle-stroke-color": "#071019" } } as any);
      map.addSource("selected", { type: "geojson", data: EMPTY } as any);
      map.addLayer({ id: "selected", type: "circle", source: "selected",
        paint: { "circle-radius": 20, "circle-color": "#00000000",
          "circle-stroke-width": 2, "circle-stroke-color": "#a6e22e" } } as any);

      overlayRef.current = new MapboxOverlay({ interleaved: false, layers: [] });
      map.addControl(overlayRef.current as any);

      map.on("click", "crans", (event: any) => {
        const item = event.features?.[0];
        if (item) selectCran(item.properties as MapEntity);
      });
      map.on("click", "gnbs", (event: any) => {
        const item = event.features?.[0];
        if (!item) return;
        const properties = item.properties as MapEntity;
        new maplibregl.Popup().setLngLat(event.lngLat)
          .setHTML(`<strong>${properties.name}</strong><br/>${properties.status} · ` +
            `${properties.ues ?? 0} UEs · ${properties.healthy}/${properties.expected} probes`)
          .addTo(map);
      });
      map.on("click", "ues", (event: any) => {
        const item = event.features?.[0];
        if (!item) return;
        const properties = item.properties as MapEntity;
        new maplibregl.Popup().setLngLat(event.lngLat)
          .setHTML(`<strong>${properties.imsi ?? properties.id}</strong><br/>` +
            `${properties.status ?? "pending"} · ${properties.ue_ip ?? "no tunnel"}<br/>` +
            `on ${properties.gnb ?? ""}`)
          .addTo(map);
      });
      map.on("click", (event: any) => setClicked({ lat: event.lngLat.lat, lng: event.lngLat.lng }));
      for (const layer of ["crans", "gnbs", "ues"]) {
        map.on("mouseenter", layer, () => { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", layer, () => { map.getCanvas().style.cursor = ""; });
      }
      map.on("zoom", () => syncLabels(map, dataRef.current));
      pushSources(map, dataRef.current);
      syncLabels(map, dataRef.current);
      applyVisibility(show);
    });
    return () => {
      map.remove();
      mapRef.current = null;
      overlayRef.current = null;
      labelMarkers.current = [];
    };
  }, []);

  useEffect(() => {
    localStorage.setItem("arenaBasemap", basemap);
    if (mapRef.current) applyBasemap(mapRef.current, basemap);
  }, [basemap]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    pushSources(map, data);
    syncLabels(map, data);
  }, [data]);

  useEffect(() => {
    overlayRef.current?.setProps({
      layers: deckLayers(data, displayPositions(data), pulse, selected?.id ?? null) as any,
    });
  }, [data, pulse, selected]);

  useEffect(() => {
    const map = mapRef.current;
    const source = map?.getSource("selected") as any;
    if (!map || !source) return;
    const positions = displayPositions(data);
    const point = selected
      ? positions.get(selected.id) ?? [selected.lon, selected.lat]
      : null;
    source.setData(point && selected ? {
      type: "FeatureCollection",
      features: [{ type: "Feature", geometry: { type: "Point", coordinates: point },
        properties: selected }],
    } : EMPTY);
  }, [selected, data]);

  function selectCran(entity: MapEntity) {
    setSelected(entity);
    mapRef.current?.flyTo({ center: [entity.lon, entity.lat], zoom: 12.5 });
  }

  function locate() {
    const needle = query.trim().toLowerCase();
    if (!needle || !data) return;
    const hit = data.entities.find(entity =>
      entity.id.toLowerCase().includes(needle) || entity.name.toLowerCase().includes(needle)
      || (entity.imsi ?? "").includes(needle));
    if (!hit) return;
    if (hit.kind === "cran_site") {
      selectCran(hit);
      return;
    }
    mapRef.current?.flyTo({
      center: [hit.lon, hit.lat],
      zoom: hit.kind === "ue" ? 16.5 : 14,
    });
  }

  function resetView() {
    const map = mapRef.current;
    if (!map || !data) return;
    const points = data.entities.filter(entity =>
      entity.source === "managed" && ["gnb", "ue"].includes(entity.kind));
    if (!points.length) {
      map.flyTo({ center: [-98, 39], zoom: 3.6 });
      return;
    }
    const lons = points.map(entity => entity.lon);
    const lats = points.map(entity => entity.lat);
    map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
      { padding: 80, maxZoom: 13.5, duration: 600 });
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
    .sort((left, right) => left.id.localeCompare(right.id));
  const gnbs = data?.entities.filter(entity => entity.kind === "gnb") ?? [];
  const selectedChildren = selected
    ? gnbs.filter(gnb => gnb.cran === selected.id)
    : [];

  return (
    <div className="map-layout">
      <section className="map-panel">
        <div className="map-toolbar">
          <input className="search" value={query} placeholder="Find gNodeB, C-RAN, IMSI"
            onChange={event => setQuery(event.target.value)}
            onKeyDown={event => { if (event.key === "Enter") locate(); }} />
          <button type="button" className="button secondary" onClick={locate}>Locate</button>
          <button type="button" className="button primary" onClick={openForm} disabled={!canWrite}>
            Add gNodeB
          </button>
          <button type="button" className="button secondary" onClick={resetView}>Fit</button>
          <select value={basemap} onChange={event => setBasemap(event.target.value as BasemapKey)}
            aria-label="Basemap">
            <option value="streets">Streets</option>
            <option value="dark">Dark</option>
            <option value="satellite">Satellite</option>
          </select>
          <div className="map-toggles">
            {(["crans", "gnbs", "ues", "nfs", "links"] as LayerKey[]).map(key => (
              <label key={key} className="toggle">
                <input type="checkbox" checked={show[key]} onChange={() => toggle(key)} />
                {key === "crans" ? "C-RANs" : key === "gnbs" ? "gNodeBs" : key === "ues" ? "UEs"
                  : key === "nfs" ? "NFs" : "Links"}
              </label>
            ))}
          </div>
        </div>
        <div className="map-canvas" ref={container} />
        <div className="map-legend">
          <span><i className="dot healthy" /> healthy</span>
          <span><i className="dot fault" /> fault</span>
          <span><i className="dot pending" /> pending</span>
          <span className="muted">Blue dots are UEs; click any dot for details.</span>
        </div>
        {form && (
          <form className="map-form" onSubmit={submit}>
            <h3>Add a gNodeB through TMF652</h3>
            <label>Name
              <input value={form.name} onChange={event => setForm({ ...form, name: event.target.value })} />
            </label>
            <label>C-RAN
              <select value={form.cran} onChange={event => setForm({ ...form, cran: event.target.value })}>
                {data?.managed_crans.map(cran => (
                  <option value={cran.id} key={cran.id}>{cran.id}</option>
                ))}
              </select>
            </label>
            <label>UEs
              <input type="number" min={1} max={10} value={form.ues}
                onChange={event => setForm({ ...form, ues: Number(event.target.value) })} />
            </label>
            <div className="form-actions">
              <button type="submit" className="button primary" disabled={busy}>
                {busy ? "Submitting…" : "Submit order"}
              </button>
              <button type="button" className="button secondary" onClick={() => setForm(null)}>Cancel</button>
            </div>
            {order && <p className="order-state">{order}</p>}
          </form>
        )}
      </section>

      <aside className="map-aside">
        <div className="stat-grid">
          <div className="stat"><b>{counts.cran_site ?? 0}</b><span>C-RANs</span></div>
          <div className="stat"><b>{counts.gnb ?? 0}</b><span>gNodeBs</span></div>
          <div className="stat"><b>{counts.ue ?? 0}</b><span>UEs</span></div>
          <div className="stat"><b>{counts.link ?? 0}</b><span>links</span></div>
        </div>

        <h2 className="aside-title">C-RANs</h2>
        <div className="cran-list">
          {crans.map(cran => (
            <button type="button" key={cran.id}
              className={selected?.id === cran.id ? "cran-item active" : "cran-item"}
              onClick={() => selectCran(cran)}>
              <span className="cran-item-name">{cran.name}</span>
              <span className={`tag ${cran.status ?? "pending"}`}>{cran.status ?? "pending"}</span>
              <span className="muted small">
                <span className="mono">{cran.id}</span> · {cran.healthy ?? 0}/{cran.expected ?? 0} probes
                · {cran.ues ?? 0} UEs
              </span>
            </button>
          ))}
          {crans.length === 0 && <p className="muted small">No C-RANs.</p>}
        </div>

        {selected && (
          <div className="map-selected">
            <h2 className="aside-title">{selected.name}</h2>
            <p className="muted small">
              <span className="mono">{selected.id}</span> · {selected.healthy ?? 0}/{selected.expected ?? 0} probes
              · {selected.ues ?? 0} UEs · {selectedChildren.length} gNodeBs
            </p>
            <div className="selected-gnbs">
              {selectedChildren.map(gnb => (
                <button type="button" className="selected-gnb" key={gnb.id}
                  onClick={() => mapRef.current?.flyTo({ center: [gnb.lon, gnb.lat], zoom: 14 })}>
                  <span className={`status-dot ${gnb.status ?? "pending"}`} />
                  <strong>{gnb.name}</strong>
                  <span className="muted small">{gnb.healthy}/{gnb.expected} · {gnb.ues} UEs</span>
                </button>
              ))}
            </div>
            <button type="button" className="button secondary"
              onClick={() => onFault?.(selected.id)}>Inject site fault</button>
          </div>
        )}

        <p className="muted small">
          Click a C-RAN to select it, or the map and then <strong>Add gNodeB</strong>.
        </p>
      </aside>
    </div>
  );
}