import { useEffect, useState } from "react";

import { api } from "../api";
import type { Fleet, ManagedStatus } from "../types";

type Props = {
  managed: ManagedStatus | null;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  canWrite: boolean;
};

function ProbeDots({ healthy, expected }: { healthy: number; expected: number }) {
  return (
    <span className="dots" aria-label={`${healthy}/${expected} probes healthy`}>
      {Array.from({ length: Math.max(expected, 0) }).map((_, index) => (
        <span key={index} className={`dot ${index < healthy ? "healthy" : "fault"}`} />
      ))}
    </span>
  );
}

export function DeploymentsView({ managed, refresh, notify, canWrite }: Props) {
  const [fleet, setFleet] = useState<Fleet | null>(null);

  async function loadFleet() {
    try {
      setFleet(await api<Fleet>("/api/ues?limit=200&include_gnbs=true"));
    } catch (error) {
      notify(String(error));
    }
  }

  useEffect(() => {
    loadFleet();
    const timer = setInterval(loadFleet, 5000);
    return () => clearInterval(timer);
  }, []);

  if (!managed?.available) {
    return (
      <section className="panel empty-state">
        <h2>No managed deployment</h2>
        <p className="muted">Start one with <code>python -m anl4 up --scenario dev-managed</code>.</p>
      </section>
    );
  }

  const summary = managed.summary ?? { ues: 0, probes_ok: 0, fault: 0 };
  const gnbs = Object.values(managed.gnbs ?? {});
  const ues = fleet?.ues ?? [];
  const orders = managed.orders ?? [];

  return (
    <div className="stack">
      <section className="stat-grid">
        <div className="stat">
          <b>{summary.probes_ok}/{summary.ues}</b>
          <span>probes healthy</span>
        </div>
        <div className="stat">
          <b>{ues.length}</b>
          <span>UEs attached</span>
        </div>
        <div className="stat">
          <b>{gnbs.length}</b>
          <span>gNodeBs</span>
        </div>
        <div className="stat">
          <b>{orders.length}</b>
          <span>TMF652 orders</span>
        </div>
      </section>

      <section className="panel controls">
        <span className="chip">stack {managed.stack ?? "—"}</span>
        <span className="chip">{summary.fault ? `${summary.fault} probes faulted` : "all probes OK"}</span>
        <button type="button" className="button secondary"
          onClick={() => { loadFleet(); refresh(); }}>Refresh</button>
        <span className="muted small">Live view refreshes every 5 seconds.</span>
      </section>

      <section className="deploy-grid">
        {gnbs.map(gnb => {
          const rows = ues.filter(ue => ue.gnb === gnb.id);
          return (
            <article className={`panel deploy-card ${gnb.status ?? "pending"}`} key={gnb.id}>
              <header className="deploy-head">
                <div>
                  <h2>{gnb.id}</h2>
                  <p className="muted small">{gnb.status} · {gnb.healthy}/{gnb.expected} probes</p>
                </div>
                <ProbeDots healthy={gnb.healthy ?? 0} expected={gnb.expected ?? 0} />
              </header>
              <div className="ue-table">
                <div className="ue-table-head">
                  <span>UE</span><span>IMSI</span><span>Tunnel</span><span>State</span>
                </div>
                {rows.map(ue => (
                  <div className="ue-table-row" key={ue.id}>
                    <span className="mono">{ue.probe?.interface ?? ue.id.replace("ue-", "…")}</span>
                    <span className="mono" title={ue.imsi ?? ""}>{ue.imsi ?? "—"}</span>
                    <span className="mono">{ue.ue_ip ?? "—"}</span>
                    <span className={`tag ${ue.state}`}>{ue.state}</span>
                  </div>
                ))}
                {rows.length === 0 && <p className="muted small">No UEs in this cell.</p>}
              </div>
              {canWrite && (
                <button type="button" className="button secondary"
                  onClick={async () => {
                    try {
                      const order = await api<{ id: string; state: string }>("/api/managed/orders", {
                        method: "POST", console: true,
                        body: { action: "add-ues", gnb: gnb.id, cran: "cran-west", ues: 1 },
                      });
                      notify(`Order ${order.id} · ${order.state}`);
                      await refresh();
                    } catch (error) {
                      notify(String(error));
                    }
                  }}>
                  Add one UE
                </button>
              )}
            </article>
          );
        })}
      </section>

      <section className="panel">
        <h2>TMF652 orders</h2>
        {orders.length === 0 ? (
          <p className="muted">No orders in this session.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Order</th><th>State</th><th>Action</th><th>Resource</th></tr></thead>
              <tbody>
                {orders.map((order: any) => (
                  <tr key={order.id}>
                    <td className="mono">{order.id}</td>
                    <td><span className={`tag ${order.state}`}>{order.state}</span></td>
                    <td>{(order.orderItem ?? []).map((item: any) => item.action).join(", ")}</td>
                    <td className="mono">
                      {(order.orderItem ?? []).map((item: any) =>
                        item.resource?.id ?? item.resource?.name ?? item.resource?.resourceType ?? "—"
                      ).join(", ")}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}