import { useEffect, useState } from "react";

import { api } from "../api";
import type { Fleet, MapData, MapEntity } from "../types";

type Props = { data: MapData | null; onFault?: (targetId: string) => void };

function shortName(name: string) {
  return name.replace(" gNodeB", "").replace(" C-RAN", "");
}

function Lane({ lane, index, averageLatency, onFault }: {
  lane: { cran: MapEntity; gnbs: MapEntity[]; upf?: MapEntity; edge?: MapEntity; ues: MapEntity[] };
  index: number;
  averageLatency: number | null;
  onFault?: (targetId: string) => void;
}) {
  const y = 120 + index * 135;
  const fault = lane.gnbs.some(gnb => gnb.status === "fault")
    || lane.ues.some(ue => ue.status === "fault");
  const status = fault ? "fault" : lane.gnbs.every(gnb => gnb.status === "healthy") ? "healthy" : "pending";
  const chips = lane.gnbs.length;
  const chipTop = y - (chips > 1 ? 34 : 17);
  const n3 = `M210 ${y} C 290 ${y - 16}, 355 ${y + 16}, 430 ${y}`;
  const n6 = `M550 ${y} C 620 ${y - 14}, 690 ${y + 14}, 760 ${y}`;
  const probe = `M880 ${y} L 936 ${y}`;
  return (
    <g className={`svc-lane ${status}`}>
      <rect className="svc-band" x={8} y={y - 62} width={984} height={118} rx={14} />
      <text className="svc-lane-title" x={24} y={y - 40}>
        {lane.cran.name}
        <tspan className="svc-lane-id"> · {lane.cran.id}</tspan>
      </text>
      <text className="svc-lane-meta" x={24} y={y - 24}>
        {lane.gnbs.length} gNodeB{lane.gnbs.length === 1 ? "" : "s"} · {lane.ues.length} UEs
        · {lane.upf?.name ?? "no UPF"}
      </text>

      {lane.gnbs.map((gnb, gnbIndex) => {
        const chipY = chipTop + gnbIndex * 34;
        return (
          <g key={gnb.id} className={`svc-gnb clickable ${gnb.status ?? "pending"}`}
            onClick={() => onFault?.(gnb.id)}>
            <rect x={24} y={chipY} width={190} height={28} rx={8} />
            <circle cx={38} cy={chipY + 14} r={4}
              className={`svc-dot ${gnb.status ?? "pending"}`} />
            <text x={50} y={chipY + 18}>{shortName(gnb.name)}</text>
            <text className="svc-chip-meta" x={206} y={chipY + 18} textAnchor="end">
              {gnb.healthy ?? 0}/{gnb.expected ?? 0} · {gnb.ues ?? 0} UE{(gnb.ues ?? 0) === 1 ? "" : "s"}
            </text>
            <path className={`svc-line ${gnb.status === "fault" ? "fault" : ""}`}
              d={`M210 ${chipY + 14} C 300 ${chipY + 14}, 360 ${y}, 430 ${y}`} />
          </g>
        );
      })}

      <path className={`svc-line ${fault ? "fault" : ""}`} d={n3} />
      <path className={`svc-line ${fault ? "fault" : ""}`} d={n6} />
      <path className={`svc-line ${fault ? "fault" : ""}`} d={probe} />

      <g className={`svc-node ${status}`}>
        <rect x={430} y={y - 20} width={120} height={40} rx={9} />
        <text x={490} y={y - 3} textAnchor="middle">UPF</text>
        <text className="svc-node-sub" x={490} y={y + 13} textAnchor="middle">
          {lane.upf ? shortName(lane.upf.name) : "—"}
        </text>
      </g>
      <g className={`svc-node ${status}`}>
        <rect x={760} y={y - 20} width={120} height={40} rx={9} />
        <text x={820} y={y - 3} textAnchor="middle">Edge app</text>
        <text className="svc-node-sub" x={820} y={y + 13} textAnchor="middle">
          {lane.edge ? shortName(lane.edge.name) : "—"}
        </text>
      </g>
      <g className="svc-probe">
        <circle className={fault ? "fault" : "healthy"} cx={948} cy={y} r={9} />
        <text x={948} y={y - 16} textAnchor="middle">HTTP</text>
        <text className="svc-node-sub" x={948} y={y + 25} textAnchor="middle">
          {averageLatency === null ? "probe" : `${averageLatency} ms`}
        </text>
      </g>

      <text className="svc-link-label" x={315} y={y - 22} textAnchor="middle">N3</text>
      <text className="svc-link-label" x={655} y={y - 20} textAnchor="middle">N6</text>
      <text className="svc-link-label" x={908} y={y - 12} textAnchor="middle">probe</text>

      {!fault && (
        <>
          <circle className="packet" r={3.5}>
            <animateMotion dur={`${2.2 + index * 0.3}s`} repeatCount="indefinite" path={n3} />
          </circle>
          <circle className="packet" r={3.5}>
            <animateMotion dur={`${2.6 + index * 0.3}s`} repeatCount="indefinite" path={n6} />
          </circle>
          <circle className="packet" r={3}>
            <animateMotion dur="1.8s" repeatCount="indefinite" path={probe} />
          </circle>
        </>
      )}
      {fault && (
        <circle className="packet fault" r={3.5}>
          <animateMotion dur="4s" repeatCount="indefinite" path={n3} />
        </circle>
      )}
    </g>
  );
}

export function ServicesView({ data, onFault }: Props) {
  const [fleet, setFleet] = useState<Fleet | null>(null);

  useEffect(() => {
    let alive = true;
    async function load() {
      try {
        const next = await api<Fleet>("/api/ues?limit=200");
        if (alive) setFleet(next);
      } catch {
        /* the view keeps the last sample */
      }
    }
    load();
    const timer = setInterval(load, 5000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  if (!data) return <p className="muted">Loading service flows…</p>;

  const crans = data.entities.filter(entity => entity.kind === "cran_site");
  const gnbs = data.entities.filter(entity => entity.kind === "gnb");
  const nfs = data.entities.filter(entity => entity.kind === "network_function");
  const edges = data.entities.filter(entity => entity.kind === "edge_app");
  const ues = data.entities.filter(entity => entity.kind === "ue");
  const coreNfs = nfs.filter(entity => entity.nf_type !== "UPF");

  const lanes = crans.map(cran => {
    const laneGnbs = gnbs.filter(gnb => gnb.cran === cran.id);
    return {
      cran,
      gnbs: laneGnbs,
      upf: nfs.find(entity => entity.nf_type === "UPF" && (entity as any).site === cran.id),
      edge: edges.find(entity => (entity as any).site === cran.id),
      ues: ues.filter(ue => laneGnbs.some(gnb => gnb.id === ue.gnb)),
    };
  });
  const latencies = (fleet?.ues ?? [])
    .map(ue => ue.probe?.elapsed_ms)
    .filter((value): value is number => typeof value === "number");
  const averageLatency = latencies.length
    ? Math.round(latencies.reduce((sum, value) => sum + value, 0) / latencies.length)
    : null;
  const httpOk = (fleet?.ues ?? []).filter(ue => ue.probe?.http_status === 200).length;
  const healthyLanes = lanes.filter(lane =>
    lane.gnbs.every(gnb => gnb.status === "healthy")).length;

  return (
    <div className="services">
      <header className="services-head">
        <div>
          <h1>Service flows</h1>
          <p className="muted">
            UE → gNodeB → N3 → UPF → N6 → edge app → HTTP probe, with the N2/N4 control plane below.
          </p>
        </div>
        <div className="service-chips">
          <span className="pill healthy">{httpOk}/{ues.length} probes HTTP 200</span>
          <span className="pill">{healthyLanes}/{lanes.length} sites healthy</span>
          <span className="pill">{averageLatency === null ? "—" : `${averageLatency} ms`} avg</span>
          <span className="pill">{coreNfs.length} core NFs</span>
        </div>
      </header>

      <section className="service-panel">
        <div className="service-canvas">
          <svg viewBox="0 0 1000 400" role="img" aria-label="Animated service flow">
            {lanes.map((lane, index) => (
              <Lane key={lane.cran.id} lane={lane} index={index}
                averageLatency={averageLatency} onFault={onFault} />
            ))}
            <g className="svc-control">
              <line x1={8} y1={368} x2={992} y2={368} className="svc-control-line" />
              <text className="svc-control-title" x={24} y={358}>Control plane</text>
              {coreNfs.slice(0, 10).map((nf, index) => (
                <g key={nf.id}>
                  <rect x={140 + index * 78} y={346} width={70} height={24} rx={7} className="svc-nf" />
                  <text x={175 + index * 78} y={362} textAnchor="middle" className="svc-nf-label">
                    {nf.name}
                  </text>
                </g>
              ))}
              <text className="svc-control-note" x={24} y={390}>
                N2 from the gNodeBs to the AMF · N4 from the UPFs to the SMF · dashed links are control,
                solid links are user plane
              </text>
            </g>
          </svg>
        </div>
      </section>

      <section className="service-cards">
        <article className="panel">
          <h2>User plane</h2>
          <p className="service-big">{healthyLanes}/{lanes.length}</p>
          <p className="muted small">sites with every gNodeB serving; {ues.length} UEs attached.</p>
        </article>
        <article className="panel">
          <h2>Edge probe</h2>
          <p className="service-big">{httpOk}/{ues.length}</p>
          <p className="muted small">
            UEs reaching the edge over N6 · {averageLatency === null ? "no latency sample" : `${averageLatency} ms average`}.
          </p>
        </article>
        <article className="panel">
          <h2>Control plane</h2>
          <p className="service-big">{coreNfs.length}</p>
          <p className="muted small">
            AMF, SMF, NRF, PCF and the rest of the core; N2/N4 links stay up even when a lane faults.
          </p>
        </article>
      </section>

      <footer className="service-legend muted small">
        Animated dots follow the user-plane path. A fault turns the lane red and stops its healthy
        packets; the control strip stays independent.
      </footer>
    </div>
  );
}