// The Expo service flow for one C-RAN: control plane above, subscriber path below,
// animated packets on live wires and amber evidence pulses when the Autonomous Network Harness inspects a node.
// Every node and wire state comes from that entity's own live signal.
import { useEffect, useRef } from "react";
import { Entity, Signal, statusOf, useLive } from "../store";

type NodeName = "amf" | "smf" | "agent" | "ue" | "ran" | "upf" | "router" | "edge";
type WireState = "live" | "idle" | "fault";

const LAYOUT: Record<NodeName, { x: number; y: number; id: string; title: string; control?: boolean; agent?: boolean }> = {
  amf: { x: 29, y: 24, id: "AMF", title: "Registration", control: true },
  smf: { x: 51, y: 24, id: "SMF", title: "Session control", control: true },
  agent: { x: 82, y: 24, id: "ANH", title: "Autonomous Network Harness", agent: true },
  ue: { x: 10, y: 69, id: "UE", title: "Subscribers" },
  ran: { x: 29, y: 69, id: "RAN", title: "gNodeB" },
  upf: { x: 51, y: 69, id: "UPF", title: "User plane" },
  router: { x: 72, y: 69, id: "IP", title: "Edge router" },
  edge: { x: 91, y: 69, id: "APP", title: "Edge app" },
};
const LABELS = [
  { text: "N11", x: 40, y: 24 }, { text: "N2", x: 29, y: 46.5 }, { text: "N4", x: 51, y: 46.5, wire: "n4" },
  { text: "Uu", x: 19.5, y: 69 }, { text: "N3", x: 40, y: 69 }, { text: "N6", x: 61.5, y: 69, wire: "n6" }, { text: "LAN", x: 81.5, y: 69 },
];

export type Flow = {
  nodes: Record<NodeName, { state: "ok" | "fault" | "idle" | "working"; note: string }>;
  wires: { n2: WireState; n11: WireState; n4: WireState; uu: WireState; n3: WireState; n6: WireState; lan: WireState };
  healthy: number; total: number;
};

const worst = (states: string[]) => states.includes("down") || states.includes("degraded") ? "fault"
  : states.length && states.every((s) => s === "stale" || s === "unknown") ? "idle" : "ok";

/** Derive the flow for one C-RAN from live signals only. */
export function deriveFlow(cranId: string, entities: Entity[], signals: Record<string, Signal>, agentNote: string, agentBusy: boolean): Flow {
  const of = (kind: string, parent?: string) => entities.filter((e) => e.kind === kind && (!parent || e.parent === parent));
  const nf = (type: string) => entities.find((e) => e.kind === "nf" && e.attrs.nf_type === type);
  const gnbs = of("gnb", cranId);
  const blocks = gnbs.flatMap((g) => of("ue_block", g.id));
  const upf = of("upf", cranId)[0], router = of("router", cranId)[0], edge = of("edge", cranId)[0];
  const st = (e?: Entity) => statusOf(e ? signals[e.id] : undefined);
  const amf = nf("amf"), smf = nf("smf");
  const total = blocks.reduce((n, b) => n + (b.attrs.count ?? 0), 0);
  const healthy = blocks.reduce((n, b) => n + (st(b) === "stale" ? 0 : signals[b.id]?.healthy ?? 0), 0);
  const fresh = blocks.some((b) => st(b) !== "stale" && st(b) !== "unknown");
  const pathBroken = fresh && healthy < total;
  const ngDown = gnbs.some((g) => signals[g.id]?.ng_up === false || signals[g.id]?.running === false);
  const upfSignal = upf ? signals[upf.id] : undefined;
  const user = (fault: boolean): WireState => (fault ? "fault" : fresh ? "live" : "idle");
  const node = (states: string[], note: string) => ({ state: worst(states) as "ok" | "fault" | "idle", note });
  const gnbUp = gnbs.filter((g) => signals[g.id]?.running && signals[g.id]?.ng_up !== false).length;
  return {
    total, healthy,
    nodes: {
      amf: node([st(amf)], signals[amf?.id ?? ""]?.running === false ? "Stopped" : "Serving"),
      smf: node([st(smf)], signals[smf?.id ?? ""]?.running === false ? "Stopped" : "Serving"),
      agent: { state: agentBusy ? "working" : "ok", note: agentNote },
      ue: { state: pathBroken ? "fault" : fresh ? "ok" : "idle", note: `${healthy}/${total} reach the app` },
      ran: node(gnbs.map((g) => st(g)), `${gnbUp}/${gnbs.length} gNodeB${gnbs.length === 1 ? "" : "s"} on air`),
      upf: node([st(upf)], upfSignal?.running === false ? "Stopped" : upfSignal?.route_ok === false ? "No route to edge"
        : upfSignal?.pfcp_peers === 0 ? "No PFCP peer" : upfSignal?.sessions == null ? "Forwarding" : `${upfSignal.sessions} sessions`),
      router: node([st(router)], "N6 gateway"),
      edge: node([st(edge)], signals[edge?.id ?? ""]?.running === false ? "Stopped" : "HTTP :8080"),
    },
    wires: {
      n2: ngDown || st(amf) === "down" ? "fault" : "live",
      n11: st(amf) === "down" || st(smf) === "down" ? "fault" : "live",
      n4: upfSignal?.pfcp_peers === 0 || st(upf) === "down" ? "fault" : "live",
      uu: user(pathBroken), n3: user(pathBroken), n6: user(pathBroken || upfSignal?.route_ok === false), lan: user(pathBroken),
    },
  };
}

export default function ServiceFlow({ flow, pulses, paused, wall }: {
  flow: Flow; pulses: { node: NodeName; at: number }[]; paused?: boolean; wall?: boolean;
}) {
  const board = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const nodes = useRef<Partial<Record<NodeName, HTMLElement | null>>>({});
  const state = useRef({ flow, pulses, paused });
  state.current = { flow, pulses, paused };

  useEffect(() => {
    const css = getComputedStyle(document.documentElement);
    const color = (name: string) => css.getPropertyValue(name).trim();
    const colors = { control: color("--signal"), user: color("--plane-user"), fault: color("--fault"), idle: color("--link-idle"), evidence: color("--evidence") };
    const pen = canvas.current!.getContext("2d")!;
    let geometry: Record<string, { x: number; y: number; w: number; h: number }> = {};
    const measure = () => {
      const box = board.current!.getBoundingClientRect();
      const ratio = Math.min(devicePixelRatio || 1, 2);
      canvas.current!.width = Math.round(box.width * ratio);
      canvas.current!.height = Math.round(box.height * ratio);
      pen.setTransform(ratio, 0, 0, ratio, 0, 0);
      geometry = Object.fromEntries(Object.entries(nodes.current).filter(([, el]) => el).map(([name, el]) => {
        const r = el!.getBoundingClientRect();
        return [name, { x: r.left - box.left + r.width / 2, y: r.top - box.top + r.height / 2, w: r.width / 2, h: r.height / 2 }];
      }));
    };
    const outside = (a: any, b: any) => {
      const dx = b.x - a.x, dy = b.y - a.y;
      const s = Math.min((a.w + 1) / Math.abs(dx || 1e-6), (a.h + 1) / Math.abs(dy || 1e-6));
      return { x: a.x + dx * s, y: a.y + dy * s };
    };
    const dot = (p: { x: number; y: number }, c: string, r: number) => {
      pen.fillStyle = c; pen.shadowColor = c; pen.shadowBlur = 11; pen.beginPath(); pen.arc(p.x, p.y, r, 0, Math.PI * 2); pen.fill(); pen.shadowBlur = 0;
    };
    const wire = (from: NodeName, to: NodeName, s: WireState, kind: "control" | "user", t: number, offset: number, still: boolean) => {
      if (!geometry[from] || !geometry[to]) return;
      const a = outside(geometry[from], geometry[to]), b = outside(geometry[to], geometry[from]);
      const c = s === "fault" ? colors.fault : s === "idle" ? colors.idle : colors[kind];
      pen.strokeStyle = c; pen.lineWidth = s === "fault" ? 2.3 : 1.7;
      pen.setLineDash(s === "fault" ? [5, 5] : kind === "control" ? [4, 4] : []);
      pen.beginPath(); pen.moveTo(a.x, a.y); pen.lineTo(b.x, b.y); pen.stroke(); pen.setLineDash([]);
      if (still || s !== "live") return;
      const k = (t / 1050 + offset) % 1;
      dot({ x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k }, c, 2.7);
    };
    let frame = 0;
    const draw = (now: number) => {
      const { flow: f, pulses: p, paused: still } = state.current;
      const box = board.current;
      if (!box) return;
      pen.clearRect(0, 0, box.clientWidth, box.clientHeight);
      const w = f.wires;
      wire("ue", "ran", w.uu, "user", now, 0.11, !!still);
      wire("ran", "amf", w.n2, "control", now, 0.75, !!still);
      wire("amf", "smf", w.n11, "control", now, 0.1, !!still);
      wire("smf", "upf", w.n4, "control", now, 0.45, !!still);
      wire("ran", "upf", w.n3, "user", now, 0.3, !!still);
      wire("upf", "router", w.n6, "user", now, 0.87, !!still);
      wire("router", "edge", w.lan, "user", now, 0.56, !!still);
      const wall = Date.now();
      for (const pulse of p) {
        const age = wall - pulse.at;
        if (age < 0 || age > 3900 || !geometry[pulse.node] || !geometry.agent) continue;
        const a = outside(geometry[pulse.node], geometry.agent), b = outside(geometry.agent, geometry[pulse.node]);
        const bend = { x: b.x - 7, y: a.y };
        pen.save(); pen.globalAlpha = Math.max(0.22, 1 - age / 3900);
        pen.strokeStyle = colors.evidence; pen.lineWidth = 1.6; pen.setLineDash([3, 5]);
        pen.beginPath(); pen.moveTo(a.x, a.y); pen.quadraticCurveTo(bend.x, bend.y, b.x, b.y); pen.stroke();
        if (!still) {
          const t = 1 - ((age / 1250) % 1), u = 1 - t;
          dot({ x: u * u * a.x + 2 * u * t * bend.x + t * t * b.x, y: u * u * a.y + 2 * u * t * bend.y + t * t * b.y }, colors.evidence, 3);
        }
        pen.restore();
      }
      for (const [name, el] of Object.entries(nodes.current)) {
        if (el) el.dataset.evidence = p.some((x) => x.node === name && wall - x.at < 3900) ? "fresh" : "";
      }
    };
    const loop = (t: number) => { draw(t); frame = requestAnimationFrame(loop); };
    const observer = new ResizeObserver(measure);
    observer.observe(board.current!);
    measure();
    frame = requestAnimationFrame(loop);
    return () => { cancelAnimationFrame(frame); observer.disconnect(); };
  }, []);

  return (
    <div className="map-scroll">
      <div ref={board} className={`map ${wall ? "wall-map" : ""}`}>
        <canvas ref={canvas} className="links" aria-hidden="true" />
        <div className="map-band control-band" /><div className="map-band user-band" />
        <span className="plane-name control-name">Control plane</span>
        <span className="plane-name user-name">User plane</span>
        {(Object.keys(LAYOUT) as NodeName[]).map((name) => {
          const spec = LAYOUT[name];
          const node = flow.nodes[name];
          return (
            <article key={name} ref={(el) => { nodes.current[name] = el; }}
                     className={`asset ${spec.control ? "control-asset" : ""} ${spec.agent ? "agent-asset" : ""}`}
                     data-state={node.state} style={{ ["--x" as any]: `${spec.x}%`, ["--y" as any]: `${spec.y}%` }}>
              <span className="asset-id">{spec.id}</span><strong>{spec.title}</strong><small>{node.note}</small>
            </article>
          );
        })}
        {LABELS.map((label) => (
          <span key={label.text} className="wire-label" style={{ ["--x" as any]: `${label.x}%`, ["--y" as any]: `${label.y}%` }}
                data-state={label.wire && (flow.wires as any)[label.wire] === "fault" ? "fault" : ""}>{label.text}</span>
        ))}
      </div>
    </div>
  );
}

export function FlowLegend() {
  return (
    <div className="map-footer">
      <span className="key control-key">Control signaling</span><span className="key user-key">Subscriber path</span>
      <span className="key diagnostic-key">Harness evidence</span><span className="key fault-key">Interrupted path</span>
    </div>
  );
}

export function useLiveFlow(cranId: string | undefined, agentNote: string, agentBusy: boolean): Flow | null {
  const { data } = useLive();
  if (!cranId || !data?.topology) return null;
  return deriveFlow(cranId, data.topology.entities, data.signals, agentNote, agentBusy);
}
