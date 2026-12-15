// One live store fed by /ws/live, and one api() helper for everything else.
import { useSyncExternalStore } from "react";

export type Entity = {
  id: string; kind: string; name: string; parent: string | null;
  lat: number | null; lon: number | null; attrs: Record<string, any>;
};
export type Topology = { name: string; rev: number; spec: any; entities: Entity[] };
export type Signal = {
  as_of?: string; status?: string; running?: boolean; ng_up?: boolean; healthy?: number; expected?: number;
  tunnels?: number; latency_ms?: number | null; stale?: boolean; reject?: string | null; symptoms?: string[];
  pfcp_peers?: number; sessions?: number; route_ok?: boolean;
  ues?: { imsi: string; ip: string | null; status: string; latency_ms: number | null }[];
};
export type IncidentRow = {
  id: string; scope: string; status: string; opened_at: string; updated_at: string; resolved_at: string | null;
  symptoms: number; active_symptoms: number; entities: string[]; finding: any; proposals: string[];
};
export type Proposal = {
  id: string; incident_id: string; action: string; target: string; source: string; rationale: string;
  state: string; created_at: string; approvals: string[]; executed_by: string | null; detail: string;
};
export type HarnessRun = {
  id: string; incident_id: string; harness: string; status: string; started_at: string;
  finished_at?: string; latency_s?: number; tool_calls: number; summary?: string;
  finding?: { fault_class: string; root_entity?: string; confidence?: number } | null;
};
export type LiveState = {
  topology: Topology | null; signals: Record<string, Signal>; signals_at: string | null;
  collector_error: string | null; incidents: IncidentRow[]; proposals: Proposal[]; harness_runs: HarnessRun[];
  policy: { level: number; kill_switch: boolean; two_person: boolean };
  lab: { lab_mode: boolean; active_faults: number; program_running: boolean; match: Match | null };
  job: any; show: any;
};

export type Match = { harnesses: string[]; done: string[]; current: string | null; state: "running" | "finished" | "stopped"; program: string; error: string | null };

const history: Record<string, { at: string; latency: number | null; healthy: number | null }[]> = {};
export const historyOf = (id: string) => history[id] ?? [];

type Store = { connected: boolean; signedOut: boolean; user: { name: string; role: string } | null; data: LiveState | null };
let store: Store = { connected: false, signedOut: false, user: null, data: null };
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((listener) => listener());

function connect() {
  const token = localStorage.getItem("anl4-token");
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const socket = new WebSocket(`${scheme}://${location.host}/ws/live${token ? `?token=${encodeURIComponent(token)}` : ""}`);
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "snapshot") {
      store = { connected: true, signedOut: false, user: message.user, data: message.data };
    } else if (message.type === "delta" && store.data) {
      const signals = { ...store.data.signals, ...message.signals };
      for (const [id, signal] of Object.entries(message.signals ?? {}) as [string, Signal][]) {
        const series = (history[id] ??= []);
        series.push({ at: signal.as_of ?? "", latency: signal.latency_ms ?? null,
                      healthy: signal.expected ? (signal.healthy ?? 0) / signal.expected : null });
        if (series.length > 90) series.shift();
      }
      for (const key of message.removed ?? []) delete signals[key];
      store = { ...store, data: { ...store.data, ...message.data, signals } };
    }
    emit();
  };
  socket.onclose = () => {
    store = { ...store, connected: false };
    emit();
    setTimeout(connect, 2000);
    // A refused socket does not say why: ask who the server thinks we are.
    if (!store.data) api<{ name: string | null }>("/api/me").then((me) => {
      if (store.data) return;
      store = { ...store, signedOut: !me.name };
      emit();
    }).catch(() => {});
  };
}
connect();

export function useLive(): Store {
  return useSyncExternalStore((listener) => { listeners.add(listener); return () => listeners.delete(listener); },
    () => store);
}

export function useEntity(id: string | null | undefined): Entity | undefined {
  const { data } = useLive();
  return id ? data?.topology?.entities.find((entity) => entity.id === id) : undefined;
}

// ---- writes and detail reads ----------------------------------------------------------------
type Toast = { id: number; text: string; error: boolean };
let toasts: Toast[] = [];
const toastListeners = new Set<() => void>();
export function toast(text: string, error = false) {
  const item = { id: Date.now() + Math.random(), text, error };
  toasts = [...toasts, item];
  toastListeners.forEach((listener) => listener());
  setTimeout(() => { toasts = toasts.filter((other) => other !== item); toastListeners.forEach((l) => l()); }, 6000);
}
export function useToasts(): Toast[] {
  return useSyncExternalStore((listener) => { toastListeners.add(listener); return () => toastListeners.delete(listener); },
    () => toasts);
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { "x-anl4-console": "1" };
  const token = localStorage.getItem("anl4-token");
  if (token) headers.Authorization = `Bearer ${token}`;
  if (init.json !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    ...init, headers: { ...headers, ...(init.headers as any) },
    body: init.json !== undefined ? JSON.stringify(init.json) : init.body,
  });
  const text = await response.text();
  const body = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : body?.message ?? JSON.stringify(body?.detail ?? body) /* TMF errors use message */;
    toast(detail || `${response.status}`, true);
    throw new Error(detail);
  }
  return body as T;
}

// ---- small helpers --------------------------------------------------------------------------
export function age(iso: string | null | undefined): number {
  return iso ? Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000) : Infinity;
}
export function ago(iso: string | null | undefined): string {
  const seconds = age(iso);
  if (!isFinite(seconds)) return "—";
  if (seconds < 60) return `${Math.round(seconds)} s ago`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}
export const STALE_S = 6;
export function statusOf(signal: Signal | undefined): "healthy" | "degraded" | "down" | "stale" | "unknown" {
  if (!signal || !signal.status) return "unknown";
  if (age(signal.as_of) > STALE_S || signal.stale) return "stale";
  if (signal.status === "up" || signal.status === "healthy") return "healthy";
  if (signal.status === "down") return "down";
  return "degraded";
}
export type MapState = ReturnType<typeof statusOf>;
const RANK: Record<MapState, number> = { unknown: 0, healthy: 1, stale: 2, degraded: 3, down: 4 };
export const worstOf = (states: MapState[]): MapState => states.reduce<MapState>((w, s) => (RANK[s] > RANK[w] ? s : w), "unknown");
/** Status of an entity from its own subtree only (a gNodeB and its UEs; a site and its equipment; the core and its NFs),
 *  so a fault in one site never colours another. */
export function mapStatus(data: LiveState | null, entities: Entity[], id: string): MapState {
  const below = (root: string): string[] => entities.filter((e) => e.parent === root).flatMap((e) => [e.id, ...below(e.id)]);
  return worstOf([id, ...below(id)].map((x) => statusOf(data?.signals[x])));
}
export const MARK = { healthy: "✓", degraded: "!", down: "×", stale: "?", unknown: "·" } as const;
