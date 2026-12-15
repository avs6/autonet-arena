// Incident replay: rebuilds the service flow and the map at any moment of a recorded incident.
// Raw signals are not stored, so each frame is a healthy network plus the symptoms active at that time.
import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import { Entity, Signal, useLive } from "../store";
import ServiceFlow, { deriveFlow, FlowLegend } from "./ServiceFlow";
import { cranOf, flowNode } from "./Story";

const GeoMap = lazy(() => import("./GeoMap"));

const QUIET_S = 8;      // a longer gap between two events plays as this many seconds
const LEAD_S = 2;       // healthy network before the first event, and time after the last
const FOREVER = "2999-01-01T00:00:00Z"; // keeps a rebuilt signal from ever reading as stale
const SPEEDS = [1, 4, 16];
const TICK: Record<string, string> = {
  opened: "fault", symptom: "fault", tool: "agent", finding: "agent", harness_started: "agent", proposal: "agent",
  approval: "human", action: "action", verify: "ok", resolved: "ok", closed: "ok",
};

const ms = (iso: string) => new Date(iso).getTime();

/** The signal a symptom implies on its entity. The counts come from the detector's own text. */
function applySymptom(signal: Signal, type: string, detail: string): Signal {
  const numbers = (detail.match(/\d+(\.\d+)?/g) ?? []).map(Number);
  const expected = signal.expected ?? 0;
  const serving = (n: number): Signal => {
    const healthy = Math.max(0, Math.min(signal.healthy ?? expected, n));
    return { ...signal, healthy, status: healthy ? "degraded" : "down" };
  };
  switch (type) {
    case "probe_failure":
    case "registration_failure": return serving(expected - (numbers[0] ?? expected));
    case "pdu_session_missing": return serving(numbers[0] ?? 0);
    case "probe_latency_slo": return { ...signal, status: "degraded", latency_ms: numbers[0] ?? null };
    case "gnb_not_running": return { ...signal, status: "down", running: false, ng_up: false };
    case "gnb_ng_down": return { ...signal, status: "degraded", ng_up: false };
    case "nf_down": return { ...signal, status: "down", running: false };
    case "pfcp_peer_lost": return { ...signal, status: "degraded", pfcp_peers: 0 };
    case "upf_route_missing": return { ...signal, status: "degraded", route_ok: false };
    default: return { ...signal, status: "degraded" };
  }
}

/** Every entity's signal given the events so far. Pure. */
function signalsAt(entities: Entity[], events: any[]): Record<string, Signal> {
  const signals: Record<string, Signal> = Object.fromEntries(entities.map((e) => {
    const count = e.attrs.count ?? 0;
    return [e.id, {
      as_of: FOREVER, status: "healthy", running: true,
      ...(e.kind === "gnb" ? { ng_up: true } : {}),
      ...(e.kind === "ue_block" ? { expected: count, tunnels: count, healthy: count } : {}),
      ...(e.kind === "upf" ? { pfcp_peers: 1, route_ok: true } : {}),
    }];
  }));
  const active = new Map<string, any>();
  for (const e of events) {
    if (e.kind !== "symptom") continue;
    const key = `${e.type}:${e.entity_id}`;
    if (e.state === "cleared") active.delete(key); else active.set(key, e);
  }
  for (const e of active.values()) {
    if (signals[e.entity_id]) signals[e.entity_id] = applySymptom(signals[e.entity_id], e.type, e.detail ?? "");
  }
  return signals;
}

export type ReplayState = ReturnType<typeof useReplay>;

/** The playhead over an incident's timeline. `count` events have happened at the current position. */
export function useReplay(detail: any) {
  const timeline: any[] = detail?.timeline ?? [];
  const { at, total } = useMemo(() => {
    let p = LEAD_S;
    const at = timeline.map((e, i) => (p += i ? Math.min(QUIET_S, Math.max(0, (ms(e.at) - ms(timeline[i - 1].at)) / 1000)) : 0));
    return { at, total: p + LEAD_S };
  }, [detail?.id, timeline.length]);
  const [position, setPosition] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(4);
  const [started, setStarted] = useState(false);
  useEffect(() => { setPosition(0); setPlaying(false); setStarted(false); }, [detail?.id]);
  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    const id = setInterval(() => {
      const now = performance.now(), step = ((now - last) / 1000) * speed;
      last = now;
      setPosition((p) => Math.min(total, p + step));
    }, 80);
    return () => clearInterval(id);
  }, [playing, speed, total]);
  useEffect(() => { if (position >= total) setPlaying(false); }, [position, total]);
  const count = at.filter((x) => x <= position).length;
  // The recorded time under the playhead, interpolated inside a shortened gap.
  const clock = (() => {
    if (!timeline.length) return null;
    if (!count) return ms(timeline[0].at) - (at[0] - position) * 1000;
    const from = ms(timeline[count - 1].at), next = timeline[count];
    if (!next) return from + (position - at[count - 1]) * 1000;
    return from + (ms(next.at) - from) * ((position - at[count - 1]) / (at[count] - at[count - 1] || 1));
  })();
  return {
    timeline, at, total, position, playing, speed, started, count, clock, setSpeed,
    seek: (p: number) => { setStarted(true); setPlaying(false); setPosition(p); },
    toggle: () => { setStarted(true); if (!playing && position >= total) setPosition(0); setPlaying(!playing); },
  };
}

export default function Replay({ detail, replay, describe }: { detail: any; replay: ReplayState; describe: (event: any) => string }) {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  const [view, setView] = useState<"flow" | "map">("flow");
  const { timeline, at, total, position, playing, speed, count, clock } = replay;
  const signals = useMemo(() => signalsAt(entities, timeline.slice(0, count)), [data?.topology?.rev, detail.id, count]);

  const past = timeline.slice(0, count);
  const ids = [detail.scope, ...timeline.filter((e) => e.kind === "symptom").map((e) => e.entity_id)];
  const cran = ids.map((id) => cranOf(entities, id)).find(Boolean) ?? entities.find((e) => e.kind === "cran")?.id;
  if (!cran) return null;
  const begun = past.filter((e) => e.kind === "harness_started").length;
  const ended = past.filter((e) => ["finding", "harness_done", "harness_failed"].includes(e.kind)).length;
  const busy = begun > ended;
  const note = busy ? "Investigating" : past.some((e) => e.kind === "finding") ? "Finding published" : "Watching";
  const now = Date.now();
  const pulses = past.flatMap((e, i) => {
    const node = e.kind === "tool" ? flowNode(entities, e.params?.entity_id ?? e.params?.from_id) : null;
    const age = ((position - at[i]) / speed) * 1000;
    return node && age < 3900 ? [{ node, at: now - age }] : [];
  });
  const flow = deriveFlow(cran, entities, signals, note, busy);
  const ok = flow.healthy === flow.total && !Object.values(flow.nodes).some((n) => n.state === "fault");
  const caption = past.length ? describe(past[past.length - 1]) : "Network healthy, before the first symptom";
  return (
    <section className="stage-panel replay" aria-label="Incident replay">
      <div className="panel-top">
        <div><h2>Incident replay</h2><p>Rebuilt from the recorded events. Pauses over {QUIET_S} s are shortened.</p></div>
        <div className="actions">
          <span className="probe-result" data-state={ok ? "healthy" : "fault"}>{flow.healthy}/{flow.total} subscribers served</span>
          <div className="view-switch" role="group" aria-label="Replay view">
            <button className={view === "flow" ? "on" : ""} aria-pressed={view === "flow"} onClick={() => setView("flow")}>Service flow</button>
            <button className={view === "map" ? "on" : ""} aria-pressed={view === "map"} onClick={() => setView("map")}>Map</button>
          </div>
        </div>
      </div>
      {view === "flow" ? <><ServiceFlow flow={flow} pulses={pulses} paused={!playing} /><FlowLegend /></>
        : <Suspense fallback={<p className="feed-empty">Loading map…</p>}><GeoMap signals={signals} /></Suspense>}
      <div className="replay-bar">
        <button className="primary replay-play" onClick={replay.toggle} aria-label={playing ? "Pause replay" : "Play replay"}>
          {playing ? "❚❚" : position >= total ? "↺" : "▶"}</button>
        <div className="replay-track">
          <div className="replay-ticks" aria-hidden="true">
            {timeline.map((e, i) => <i key={i} data-kind={TICK[e.kind] ?? ""} data-past={i < count} style={{ left: `${(at[i] / total) * 100}%` }} />)}
          </div>
          <input type="range" min={0} max={total} step={0.05} value={position} aria-label="Replay position"
                 aria-valuetext={`${clock ? new Date(clock).toLocaleTimeString() : ""} ${caption}`}
                 onChange={(e) => replay.seek(+e.target.value)} />
        </div>
        <time>{clock ? new Date(clock).toLocaleTimeString() : ""}</time>
        <div className="view-switch" role="group" aria-label="Replay speed">
          {SPEEDS.map((s) => <button key={s} className={speed === s ? "on" : ""} aria-pressed={speed === s} onClick={() => replay.setSpeed(s)}>{s}×</button>)}
        </div>
      </div>
      <p className="replay-caption" title={caption}>{caption}</p>
    </section>
  );
}
