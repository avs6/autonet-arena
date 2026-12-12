import { api } from "../api";
import type { ManagedStatus } from "../types";

type Props = {
  managed: ManagedStatus | null;
  refresh: () => Promise<void>;
  notify: (message: string) => void;
  canWrite: boolean;
};

export function DeploymentsView({ managed, refresh, notify, canWrite }: Props) {
  async function deploy() {
    try {
      const job = await api<any>("/api/fault-scenarios/deploy",
        { method: "POST", body: {}, console: true });
      notify(`Managed lab deploy started: ${job.id ?? "job"}`);
      setTimeout(refresh, 5000);
    } catch (error) {
      notify(String(error));
    }
  }

  if (!managed?.available) {
    return (
      <section className="panel">
        <h2>Managed lab</h2>
        <p className="muted">
          No saved managed deployment. Deploy the laptop lab from here or run
          <code> python -m anl4 up --scenario dev-managed --profile laptop --yes</code>.
        </p>
        {canWrite && <button type="button" className="button primary" onClick={deploy}>Deploy managed lab</button>}
        {!canWrite && <p className="chip">read-only session</p>}
      </section>
    );
  }

  const summary = managed.summary ?? { ues: 0, probes_ok: 0, fault: 0 };
  const cells = Object.values(managed.gnbs ?? {});
  return (
    <div className="stack">
      <section className="panel controls">
        <span className="chip">stack {managed.stack ?? "anl4-inventory"}</span>
        <span className="chip">{summary.probes_ok}/{summary.ues} probes OK</span>
        <span className="chip">{cells.length} gNodeBs</span>
        <button type="button" className="button secondary" onClick={refresh}>Refresh</button>
      </section>
      <section className="card-grid">
        {cells.map(cell => (
          <article className="panel cell-card" key={cell.id} data-state={cell.status}>
            <strong>{cell.id}</strong>
            <span className={cell.status === "ready" ? "ok" : "bad"}>
              {cell.healthy}/{cell.expected} probes · {cell.status}
            </span>
            <div className="dots">
              {Array.from({ length: Math.min(cell.expected, 20) }).map((_, index) => (
                <i key={index} className={index < cell.healthy ? "dot healthy" : "dot fault"} />
              ))}
            </div>
          </article>
        ))}
      </section>
      <section className="panel">
        <h2>TMF652 orders</h2>
        {(managed.orders ?? []).length === 0 && <p className="muted">No orders in this session.</p>}
        {(managed.orders ?? []).slice(-10).reverse().map((order: any) => (
          <div className="proposal" key={order.id}>
            <span>{order.id} · {order.state}{order.failureReason ? ` · ${order.failureReason}` : ""}</span>
            <span className="muted">{order.orderItem?.map((item: any) => item.action).join(", ")}</span>
          </div>
        ))}
      </section>
    </div>
  );
}