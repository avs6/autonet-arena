// Map view of the whole network: every region, C-RAN site and gNodeB, on a street or satellite map.
// Each site is coloured only from its own equipment, so a fault in one site never colours another.
import { useEffect, useMemo, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { LiveState, mapStatus, Signal, MapState as State, statusOf, useLive, worstOf as worst } from "../store";

const own = (data: LiveState | null, id: string): State => statusOf(data?.signals[id]);

const COLOR: Record<State, string> = { healthy: "#1e8e3e", degraded: "#f29900", down: "#d93025", stale: "#80868b", unknown: "#80868b" };
const WORD: Record<State, string> = { healthy: "In service", degraded: "Degraded", down: "Down", stale: "No fresh data", unknown: "No data" };
const US: [[number, number], [number, number]] = [[-125, 24.5], [-66.9, 49.4]];
const SITE_ZOOM = 7.5;   // below this, a region shows as one pin
const GNB_ZOOM = 10.5;   // from this, gNodeBs appear

const ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services";
const TILES = {
  map: { tiles: [`${ESRI}/World_Street_Map/MapServer/tile/{z}/{y}/{x}`],
         attribution: "Esri, HERE, Garmin, USGS, EPA, NPS, © OpenStreetMap contributors" },
  satellite: { tiles: [`${ESRI}/World_Imagery/MapServer/tile/{z}/{y}/{x}`],
               attribution: "Imagery © Esri, Maxar, Earthstar Geographics" },
  labels: { tiles: [`${ESRI}/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}`,
                    `${ESRI}/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}`], attribution: "Esri" },
};

/** Live by default. With `signals` (a replay) it draws those instead, and starts close enough to see every site. */
export default function GeoMap({ onSelect, focus, onOpenSite, signals }: {
  onSelect?: (id: string) => void; focus?: string; onOpenSite?: (cranId: string) => void; signals?: Record<string, Signal>;
}) {
  const { data: live } = useLive();
  const data = signals && live ? { ...live, signals } : live;
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const markers = useRef(new Map<string, { marker: maplibregl.Marker; el: HTMLElement }>());
  const [ready, setReady] = useState(false);
  const [base, setBase] = useState<"map" | "satellite">("map");
  const [zoom, setZoom] = useState(3.5);
  const [card, setCard] = useState<string | null>(null);
  const topology = data?.topology;
  const entities = topology?.entities ?? [];
  const placed = useMemo(() => entities.filter((e) => e.lat != null && ["region", "core", "cran", "gnb"].includes(e.kind)), [topology?.rev]);

  // One map instance; starts on the whole continental US.
  useEffect(() => {
    if (!box.current || map.current || !topology) return;
    const instance = new maplibregl.Map({
      container: box.current, bounds: US, fitBoundsOptions: { padding: 20 }, attributionControl: { compact: true },
      style: { version: 8, sources: {
        map: { type: "raster", tiles: TILES.map.tiles, tileSize: 256, attribution: TILES.map.attribution, maxzoom: 19 },
        satellite: { type: "raster", tiles: TILES.satellite.tiles, tileSize: 256, attribution: TILES.satellite.attribution, maxzoom: 19 },
        roads: { type: "raster", tiles: [TILES.labels.tiles[0]], tileSize: 256, attribution: TILES.labels.attribution, maxzoom: 19 },
        places: { type: "raster", tiles: [TILES.labels.tiles[1]], tileSize: 256, attribution: TILES.labels.attribution, maxzoom: 19 },
      }, layers: [
        { id: "map", type: "raster", source: "map" },
        { id: "satellite", type: "raster", source: "satellite", layout: { visibility: "none" } },
        { id: "roads", type: "raster", source: "roads", layout: { visibility: "none" } },
        { id: "places", type: "raster", source: "places", layout: { visibility: "none" } },
      ] },
    });
    instance.addControl(new maplibregl.NavigationControl({ visualizePitch: false }), "bottom-right");
    instance.addControl(new maplibregl.FullscreenControl(), "bottom-right");
    instance.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-left");
    instance.on("zoom", () => setZoom(instance.getZoom()));
    instance.on("click", () => setCard(null));
    instance.on("load", () => {
      instance.addSource("links", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      instance.addLayer({ id: "links-casing", type: "line", source: "links", minzoom: SITE_ZOOM,
        paint: { "line-color": "#ffffff", "line-width": 5, "line-opacity": 0.8 } });
      instance.addLayer({ id: "links", type: "line", source: "links", minzoom: SITE_ZOOM,
        paint: { "line-color": ["get", "color"], "line-width": 2.5 } });
      map.current = instance;
      if (signals) {
        const sites = new maplibregl.LngLatBounds();
        placed.filter((e) => e.kind === "cran" || e.kind === "core").forEach((e) => sites.extend([e.lon!, e.lat!]));
        if (!sites.isEmpty()) instance.fitBounds(sites, { padding: 80, maxZoom: 11, duration: 0 });
      }
      setZoom(instance.getZoom());
      setReady(true);
    });
    return () => { markers.current.forEach(({ marker }) => marker.remove()); markers.current.clear(); instance.remove(); map.current = null; setReady(false); };
  }, [topology?.rev]);

  // Street or satellite base layer.
  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready) return;
    instance.setLayoutProperty("map", "visibility", base === "map" ? "visible" : "none");
    instance.setLayoutProperty("satellite", "visibility", base === "satellite" ? "visible" : "none");
    instance.setLayoutProperty("roads", "visibility", base === "satellite" ? "visible" : "none");
    instance.setLayoutProperty("places", "visibility", base === "satellite" ? "visible" : "none");
  }, [base, ready]);

  // Pins and links, recoloured on every live update.
  useEffect(() => {
    const instance = map.current;
    if (!instance || !ready) return;
    const status = (id: string) => mapStatus(data, entities, id);
    const ues = (root: string) => {
      const blocks = entities.filter((e) => e.kind === "ue_block" && (e.parent === root || entities.find((g) => g.id === e.parent)?.parent === root
        || entities.find((c) => c.id === entities.find((g) => g.id === e.parent)?.parent)?.parent === root));
      return { total: blocks.reduce((n, b) => n + (b.attrs.count ?? 0), 0),
               healthy: blocks.reduce((n, b) => n + (own(data, b.id) === "stale" ? 0 : data?.signals[b.id]?.healthy ?? 0), 0) };
    };
    for (const e of placed) {
      const crans = entities.filter((c) => c.kind === "cran" && c.parent === e.id);
      const state: State = e.kind === "region" ? worst(crans.map((c) => status(c.id))) : status(e.id);
      let entry = markers.current.get(e.id);
      if (!entry) {
        const el = document.createElement("button");
        el.className = `map-pin pin-${e.kind}`;
        el.addEventListener("click", (event) => {
          event.stopPropagation();
          const m = map.current!;
          if (e.kind === "region") {
            const bounds = new maplibregl.LngLatBounds();
            entities.filter((x) => x.lat != null && ["core", "cran"].includes(x.kind)).forEach((x) => bounds.extend([x.lon!, x.lat!]));
            m.fitBounds(bounds, { padding: 90, maxZoom: 11, duration: 1200 });
          } else {
            setCard(e.id);
            if (e.kind === "cran" && m.getZoom() < GNB_ZOOM) m.flyTo({ center: [e.lon!, e.lat!], zoom: 12, duration: 900 });
          }
        });
        const marker = new maplibregl.Marker({ element: el, anchor: e.kind === "gnb" ? "center" : "bottom" }).setLngLat([e.lon!, e.lat!]).addTo(instance);
        entry = { marker, el };
        markers.current.set(e.id, entry);
      }
      const { el } = entry;
      el.dataset.state = state;
      el.title = `${e.name} · ${WORD[state]}`;
      if (e.kind === "gnb") continue;
      const count = ues(e.id);
      const sub = e.kind === "region"
        ? `${crans.length} sites · ${crans.filter((c) => ["down", "degraded"].includes(status(c.id))).length || "none"} affected`
        : e.kind === "core" ? WORD[state]
        : `${WORD[state]} · ${count.healthy}/${count.total} UEs`;
      el.innerHTML = `<span class="pin-head"><span class="pin-glyph">${e.kind === "core" ? "◆" : e.kind === "region" ? crans.length : "▲"}</span></span>`
        + `<span class="pin-label"><b>${e.name.replace(/ C-RAN$/, "")}</b><small>${sub}</small></span>`;
    }
    const position = (id?: string | null) => { const x = entities.find((y) => y.id === id); return [x?.lon, x?.lat] as number[]; };
    (instance.getSource("links") as maplibregl.GeoJSONSource)?.setData({
      type: "FeatureCollection",
      features: placed.filter((e) => e.kind === "cran" || e.kind === "gnb").map((e) => {
        // A site's backhaul is coloured by the site's own transport; a gNodeB's fronthaul by the gNodeB.
        const state = e.kind === "cran"
          ? worst([own(data, e.id), ...entities.filter((x) => x.parent === e.id && x.kind === "upf").map((x) => own(data, x.id))])
          : status(e.id);
        return { type: "Feature", properties: { color: COLOR[state] },
                 geometry: { type: "LineString", coordinates: [[e.lon!, e.lat!], position(e.kind === "gnb" ? e.parent : "core")] } };
      }),
    });
  });

  // The side nav picked a site: fly to it (the first render keeps the whole-US view).
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const site = entities.find((e) => e.id === focus);
    if (!map.current || site?.lat == null) return;
    map.current.flyTo({ center: [site.lon!, site.lat], zoom: 12, duration: 900 });
    setCard(site.id);
  }, [focus]);

  if (!topology) return null;
  const level = zoom < SITE_ZOOM ? "country" : zoom < GNB_ZOOM ? "metro" : "street";
  const picked = entities.find((e) => e.id === card);
  const pickedState = picked ? mapStatus(data, entities, picked.id) : "unknown";
  const pickedCran = picked?.kind === "cran" ? picked.id : picked?.kind === "gnb" ? picked.parent ?? undefined : undefined;
  return (
    <div className="geomap" data-level={level} data-base={base}>
      <div ref={box} className="geomap-canvas" />
      <div className="map-type" role="group" aria-label="Map type">
        <button className={base === "map" ? "on" : ""} onClick={() => setBase("map")}>Map</button>
        <button className={base === "satellite" ? "on" : ""} onClick={() => setBase("satellite")}>Satellite</button>
      </div>
      <button className="map-home" onClick={() => { setCard(null); map.current?.fitBounds(US, { padding: 20, duration: 1000 }); }}>Whole US</button>
      {picked && (
        <div className="map-card" data-state={pickedState}>
          <button className="map-card-close" onClick={() => setCard(null)} aria-label="Close">✕</button>
          <p className="map-card-kind">{picked.kind === "cran" ? "C-RAN site" : picked.kind === "gnb" ? "gNodeB" : picked.kind === "core" ? "5G core" : "Region"}</p>
          <h3>{picked.name}</h3>
          <p className="map-card-state"><i />{WORD[pickedState]}</p>
          {picked.kind === "cran" && <p className="map-card-note">{entities.filter((e) => e.kind === "gnb" && e.parent === picked.id).length} gNodeBs</p>}
          <div className="map-card-actions">
            {pickedCran && onOpenSite && <button className="map-btn primary" onClick={() => onOpenSite(pickedCran)}>Open service flow</button>}
            {onSelect && <button className="map-btn" onClick={() => onSelect(picked.id)}>Details</button>}
          </div>
        </div>
      )}
    </div>
  );
}
