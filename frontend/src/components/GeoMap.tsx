// Geography view of the same entities: sites placed by lat/lon, coloured from the live store.
import { useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { statusOf, useLive } from "../store";

const BASEMAP = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}";
const COLOR = { healthy: "#76B900", degraded: "#FFB020", down: "#FF4D4F", stale: "#6b7280", unknown: "#6b7280" };

export default function GeoMap({ onSelect }: { onSelect?: (id: string) => void }) {
  const { data } = useLive();
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const topology = data?.topology;

  useEffect(() => {
    if (!box.current || map.current || !topology) return;
    const core = topology.entities.find((entity) => entity.kind === "core");
    const instance = new maplibregl.Map({
      container: box.current,
      style: { version: 8, sources: { base: { type: "raster", tiles: [BASEMAP], tileSize: 256, attribution: "Esri" } },
               layers: [{ id: "base", type: "raster", source: "base" }] },
      center: [core?.lon ?? -96.8, core?.lat ?? 32.8], zoom: 9.3,
    });
    instance.on("load", () => {
      instance.addSource("links", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      instance.addSource("sites", { type: "geojson", data: { type: "FeatureCollection", features: [] } });
      instance.addLayer({ id: "links", type: "line", source: "links", paint: { "line-color": ["get", "color"], "line-width": 2, "line-opacity": 0.7 } });
      instance.addLayer({ id: "sites", type: "circle", source: "sites",
        paint: { "circle-color": ["get", "color"], "circle-radius": ["get", "radius"], "circle-stroke-color": "#0b0f14", "circle-stroke-width": 2 } });
      instance.addLayer({ id: "labels", type: "symbol", source: "sites",
        layout: { "text-field": ["get", "name"], "text-size": 11, "text-offset": [0, 1.4], "text-anchor": "top" },
        paint: { "text-color": "#d1d5db", "text-halo-color": "#0b0f14", "text-halo-width": 1.5 } });
      instance.on("click", "sites", (event) => onSelect?.(event.features?.[0]?.properties?.id));
      instance.on("mouseenter", "sites", () => { instance.getCanvas().style.cursor = "pointer"; });
      instance.on("mouseleave", "sites", () => { instance.getCanvas().style.cursor = ""; });
      map.current = instance;
      instance.fire("anl4:update");
    });
    return () => { instance.remove(); map.current = null; };
  }, [topology?.rev]);

  useEffect(() => {
    const instance = map.current;
    if (!instance || !topology) return;
    const placed = topology.entities.filter((e) => e.lat != null && ["core", "cran", "gnb"].includes(e.kind));
    const color = (id: string) => COLOR[statusOf(data?.signals[id])];
    const position = (id: string) => { const e = topology.entities.find((x) => x.id === id); return [e?.lon, e?.lat]; };
    (instance.getSource("sites") as maplibregl.GeoJSONSource)?.setData({
      type: "FeatureCollection",
      features: placed.map((e) => ({ type: "Feature", geometry: { type: "Point", coordinates: [e.lon!, e.lat!] },
        properties: { id: e.id, name: e.name, color: color(e.id), radius: e.kind === "gnb" ? 6 : 9 } })),
    });
    (instance.getSource("links") as maplibregl.GeoJSONSource)?.setData({
      type: "FeatureCollection",
      features: placed.filter((e) => e.kind !== "core").map((e) => ({
        type: "Feature", properties: { color: color(e.id) },
        geometry: { type: "LineString", coordinates: [[e.lon!, e.lat!], position(e.kind === "gnb" ? e.parent! : "core") as number[]] },
      })),
    });
  });

  if (!topology) return null;
  return <div ref={box} className="geomap" />;
}
