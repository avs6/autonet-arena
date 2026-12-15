// Trends over the last 30 days, from the scored runs (GET /api/lab/trends).
import { useEffect, useRef, useState } from "react";
import { api, useLive } from "../store";

type TrendPoint = {
  run: string; fault: string; target: string; injected_at: string; detected: boolean; incident: string | null;
  diagnose_s: number | null; mttr_s: number | null; rca: number | null; harnesses: Record<string, number>;
};
const DAYS = 30;
const DAY_MS = 86_400_000;
const SERIES = [
  { key: "diagnose", label: "Time to diagnose", color: "var(--series-1)" },
  { key: "fix", label: "Time to fix", color: "var(--series-2)" },
] as const;

const mean = (values: (number | null | undefined)[]) => {
  const known = values.filter((v): v is number => v != null);
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null;
};
const seconds = (v: number | null) => (v == null ? "—" : `${v < 100 ? v.toFixed(1) : Math.round(v)} s`);
const day = (when: string | number) => new Date(when).toLocaleDateString(undefined, { month: "short", day: "numeric" });

export function useTrends(): TrendPoint[] {
  const { data } = useLive();
  const [points, setPoints] = useState<TrendPoint[]>([]);
  const lab = data?.lab.lab_mode;
  const faults = data?.lab.active_faults;
  useEffect(() => {
    if (!lab) { setPoints([]); return; }
    api(`/api/lab/trends?days=${DAYS}`).then(setPoints).catch(() => {});
  }, [lab, faults, data?.show?.running, data?.lab.program_running]);
  return points;
}

type Mark = { x: number; title: string; count: number; diagnose: number | null; fix: number | null };

/** One mark per day. With fewer than 3 days of history, one mark per scored fault, so the chart still says something. */
function plan(points: TrendPoint[]): { perDay: boolean; marks: Mark[]; ticks: { x: number; label: string }[] } {
  const days = new Map<string, TrendPoint[]>();
  for (const p of points) {
    const key = new Date(p.injected_at).toDateString();
    days.set(key, [...(days.get(key) ?? []), p]);
  }
  if (days.size >= 3) {
    const start = Date.now() - DAYS * DAY_MS;
    return {
      perDay: true,
      ticks: [0, 10, 20, 30].map((n) => ({ x: n / DAYS, label: day(start + n * DAY_MS) })),
      marks: [...days.entries()].map(([key, list]) => ({
        x: Math.max(0, Math.min(1, (new Date(key).getTime() + DAY_MS / 2 - start) / (DAYS * DAY_MS))), title: day(key), count: list.length,
        diagnose: mean(list.map((p) => p.diagnose_s)), fix: mean(list.map((p) => p.mttr_s)),
      })),
    };
  }
  const n = points.length;
  return {
    perDay: false,
    ticks: n > 1 ? [{ x: 0, label: "Oldest" }, { x: 1, label: "Latest" }] : [],
    marks: points.map((p, i) => ({
      x: n > 1 ? i / (n - 1) : 0.5, count: 1, diagnose: p.diagnose_s, fix: p.mttr_s,
      title: `${p.fault} · ${new Date(p.injected_at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}`,
    })),
  };
}

const H = 170, PAD = { l: 44, r: 12, t: 10, b: 24 };
function niceStep(max: number) {
  const raw = max / 3, unit = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * unit).find((s) => s >= raw)!;
}

export function TrendPanel() {
  const points = useTrends();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(560);
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const empty = points.length === 0;
  useEffect(() => {
    if (!box.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, [empty, table]);
  const { perDay, marks, ticks } = plan(points);
  const most = Math.max(10, ...marks.flatMap((m) => [m.diagnose ?? 0, m.fix ?? 0]));
  const step = niceStep(most), top = step * Math.ceil(most / step);
  const X = (x: number) => PAD.l + x * (width - PAD.l - PAD.r);
  const Y = (v: number) => H - PAD.b - (v / top) * (H - PAD.t - PAD.b);
  const path = (key: "diagnose" | "fix") => marks.filter((m) => m[key] != null)
    .map((m, i) => `${i ? "L" : "M"}${X(m.x).toFixed(1)},${Y(m[key]!).toFixed(1)}`).join("");
  const active = hover != null ? marks[hover] : undefined;
  const pick = (clientX: number) => {
    const x = clientX - box.current!.getBoundingClientRect().left;
    setHover(marks.reduce((best, m, i) => (Math.abs(X(m.x) - x) < Math.abs(X(marks[best].x) - x) ? i : best), 0));
  };
  return (
    <section className="trend-panel">
      <div className="trend-head">
        <div>
          <h2>Trends</h2>
          <p className="muted">{empty ? `Last ${DAYS} days of scored runs` : `${points.length} scored faults, last ${DAYS} days · ${perDay ? "daily mean" : "each fault in order"}`}</p>
        </div>
        {!empty && <button className="ghost" onClick={() => setTable(!table)}>{table ? "Show chart" : "Show table"}</button>}
      </div>
      {empty ? <p className="feed-empty">No scored runs yet. Inject a fault or run a scenario; it is scored when the run ends.</p> : (
        <>
          <div className="trend-legend">
            {SERIES.map((s) => (
              <span key={s.key}><i style={{ background: s.color }} />{s.label} · mean <b>{seconds(mean(points.map((p) => (s.key === "fix" ? p.mttr_s : p.diagnose_s))))}</b></span>
            ))}
          </div>
          {table ? (
            <div className="trend-table"><table>
              <thead><tr><th>{perDay ? "Day" : "Fault"}</th><th>Diagnose</th><th>Fix</th></tr></thead>
              <tbody>{[...marks].reverse().map((m, i) => (
                <tr key={i}><td>{m.title}{perDay ? ` (${m.count})` : ""}</td><td>{seconds(m.diagnose)}</td><td>{seconds(m.fix)}</td></tr>))}</tbody>
            </table></div>
          ) : (
            <div ref={box} className="trend-plot" onPointerMove={(e) => pick(e.clientX)} onPointerLeave={() => setHover(null)}>
              <svg width={width} height={H} role="img" aria-label="Time to diagnose and time to fix, in seconds">
                {Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step).map((v) => (
                  <g key={v}>
                    <line x1={PAD.l} x2={width - PAD.r} y1={Y(v)} y2={Y(v)} className="trend-grid" />
                    <text x={PAD.l - 8} y={Y(v) + 4} textAnchor="end">{v} s</text>
                  </g>
                ))}
                {ticks.map((t) => <text key={t.label} x={X(t.x)} y={H - 6} textAnchor={t.x === 0 ? "start" : t.x === 1 ? "end" : "middle"}>{t.label}</text>)}
                {active && <line x1={X(active.x)} x2={X(active.x)} y1={PAD.t} y2={H - PAD.b} className="trend-cross" />}
                {SERIES.map((s) => <path key={s.key} d={path(s.key)} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" />)}
                {SERIES.map((s) => marks.map((m, i) => m[s.key] != null && (hover === i || marks.length <= 12)
                  && <circle key={`${s.key}${i}`} cx={X(m.x)} cy={Y(m[s.key]!)} r={4.5} fill={s.color} stroke="var(--panel)" strokeWidth={2} />))}
              </svg>
              {active && (
                <div className="trend-tip" style={X(active.x) > width / 2 ? { right: width - X(active.x) + 10 } : { left: X(active.x) + 10 }}>
                  <b>{active.title}</b>{perDay && <small>{active.count} faults</small>}
                  {SERIES.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label} <b>{seconds(active[s.key])}</b></span>)}
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}

const verdict = (v: number) => (v === 1 ? "correct" : v > 0 ? "half right" : "wrong");

/** A harness's diagnosis accuracy: mean score, and one bar for each of its latest scored faults. */
export function AccuracySpark({ points, harness }: { points: TrendPoint[]; harness: string }) {
  const scored = points.filter((p) => p.harnesses[harness] != null);
  if (!scored.length) return <div className="accuracy"><span className="muted">No scored faults in the last {DAYS} days</span></div>;
  const latest = scored.slice(-30);
  return (
    <div className="accuracy">
      <div className="accuracy-head">
        <span>Scored accuracy</span><b>{Math.round(mean(scored.map((p) => p.harnesses[harness]))! * 100)}%</b>
        <small>{scored.length} fault{scored.length === 1 ? "" : "s"}, last {DAYS} days</small>
      </div>
      <div className="accuracy-bars" role="img" aria-label={`Latest scored faults, oldest first: ${latest.map((p) => verdict(p.harnesses[harness])).join(", ")}`}>
        {latest.map((p) => (
          <span key={`${p.run}${p.injected_at}`} title={`${p.fault} · ${day(p.injected_at)} · ${verdict(p.harnesses[harness])}`}>
            <i style={{ height: `${Math.max(8, p.harnesses[harness] * 100)}%` }} />
          </span>
        ))}
      </div>
    </div>
  );
}
