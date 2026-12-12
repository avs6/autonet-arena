import type { AssuranceState, MapData, MapEntity } from "../types";

type Props = { data: MapData | null; assurance?: AssuranceState | null;
              onFault?: (targetId: string) => void };

function dot(status?: string) {
  return <span className={`status-dot ${status ?? "pending"}`} />;
}

function ueChips(ues: MapEntity[]) {
  if (ues.length === 0) return <span className="muted small">no UEs</span>;
  return (
    <div className="ue-grid">
      {ues.map(ue => (
        <div className={`ue-chip ${ue.status ?? "pending"}`} key={ue.id} title={ue.imsi ?? ue.id}>
          <span className="ue-imsi">IMSI …{(ue.imsi ?? ue.id).slice(-6)}</span>
          <span className="ue-ip">{ue.ue_ip ?? "no tunnel"}</span>
        </div>
      ))}
    </div>
  );
}

function GnbRow({ gnb, ues, onFault }: { gnb: MapEntity; ues: MapEntity[];
                                          onFault?: (targetId: string) => void }) {
  return (
    <div className={`gnb-block clickable ${gnb.status ?? "pending"}`}
      onClick={() => onFault?.(gnb.id)}
      title="Click to inject a fault on this gNodeB">
      <div className="gnb-head">
        {dot(gnb.status)}
        <strong>{gnb.name}</strong>
        <span className="mono muted small">{gnb.id}</span>
        <span className="gnb-meta">
          {gnb.healthy ?? 0}/{gnb.expected ?? 0} probes · {ues.length} UEs
        </span>
      </div>
      {ueChips(ues)}
    </div>
  );
}

export function TopologyView({ data, assurance, onFault }: Props) {
  if (!data) return <p className="muted">Loading the network…</p>;
  const region = data.entities.find(entity => entity.kind === "region");
  const core = data.entities.find(entity => entity.kind === "core_site");
  const nfs = data.entities.filter(entity => entity.kind === "network_function"
    && entity.nf_type !== "UPF");
  const crans = data.entities.filter(entity => entity.kind === "cran_site");
  const gnbs = data.entities.filter(entity => entity.kind === "gnb");
  const ues = data.entities.filter(entity => entity.kind === "ue");
  const edges = data.entities.filter(entity => entity.kind === "edge_app");
  const healthy = gnbs.filter(gnb => gnb.status === "healthy").length;
  const openIncidents = (assurance?.incidents ?? []).filter(incident => incident.status === "open").length;
  const scored = (assurance?.incidents ?? []).filter(incident =>
    incident.scorecard && Object.keys(incident.scorecard).length > 0).length;
  const lastIncident = assurance?.incidents?.[0];
  const totals = crans.reduce(
    (acc, cran) => {
      acc.expected += cran.expected ?? 0;
      acc.healthy += cran.healthy ?? 0;
      return acc;
    },
    { expected: 0, healthy: 0 },
  );

  return (
    <div className="topology">
      <header className="topology-head">
        <div>
          <h1>{region?.name ?? "Managed network"}</h1>
          <p className="muted">
            {crans.length} C-RANs · {gnbs.length} gNodeBs · {ues.length} UEs
          </p>
        </div>
        <div className="topology-totals">
          <span className="pill healthy">{totals.healthy}/{totals.expected} probes</span>
          <span className="pill">{healthy}/{gnbs.length} gNodeBs ready</span>
          <span className="pill">{ues.length} UEs attached</span>
        </div>
      </header>

      <section className="core-strip">
        <div className="core-node">
          <span className="status-dot healthy" />
          <div>
            <strong>{core?.name ?? "5G core"}</strong>
            <span className="muted small">AMF · SMF · UPF · NRF and the rest of the core</span>
          </div>
        </div>
        <div className="nf-grid">
          {nfs.map(nf => (
            <span className="nf-chip" key={nf.id} title={nf.id}>
              {nf.name}
            </span>
          ))}
          {edges.map(edge => (
            <span className="nf-chip edge" key={edge.id} title={edge.id}>
              {edge.name}
            </span>
          ))}
        </div>
      </section>

      {crans.length === 0 ? (
        <section className="panel empty-state">
          <h2>No C-RANs in the current inventory</h2>
          <p className="muted">Load a managed scenario with <code>python -m anl4 up</code>.</p>
        </section>
      ) : (
        <section className="cran-grid">
          {crans.map(cran => {
            const children = gnbs.filter(gnb => gnb.cran === cran.id);
            const cranUes = ues.filter(ue => children.some(gnb => gnb.id === ue.gnb));
            const edge = edges.find(item => item.id === `edge-${cran.id}`);
            const upf = data.entities.find(item => item.kind === "network_function"
              && item.nf_type === "UPF" && (item as any).site === cran.id);
            return (
              <article className={`cran-card ${cran.status ?? "pending"}`} key={cran.id}>
                <header className="cran-head">
                  <div>
                    <div className="cran-title">
                      {dot(cran.status)}
                      <h2>{cran.name}</h2>
                      <span className="mono muted small">{cran.id}</span>
                    </div>
                    <p className="muted small">
                      {cran.healthy ?? 0}/{cran.expected ?? 0} probes · {cranUes.length} UEs
                      {upf ? ` · ${upf.name}` : ""}
                      {edge ? ` · ${edge.name}` : ""}
                    </p>
                  </div>
                  <span className={`pill ${cran.status ?? "pending"}`}>
                    {cran.status ?? "pending"}
                  </span>
                  <button type="button" className="button secondary small-button"
                    onClick={() => onFault?.(cran.id)}>Inject</button>
                </header>
                <div className="gnb-list">
                  {children.map(gnb => (
                    <GnbRow key={gnb.id} gnb={gnb}
                      ues={ues.filter(ue => ue.gnb === gnb.id)} onFault={onFault} />
                  ))}
                  {children.length === 0 && <p className="muted small">No gNodeBs.</p>}
                </div>
              </article>
            );
          })}
        </section>
      )}

      <footer className="topology-cards">
        <div className="glance">
          <b>{nfs.length + edges.length}</b>
          <span>core functions</span>
          <p className="muted small">AMF, SMF, UPFs, edge apps and the rest of the core.</p>
        </div>
        <div className="glance">
          <b>{ues.length}</b>
          <span>UEs attached</span>
          <p className="muted small">{totals.healthy}/{totals.expected} probes healthy across {crans.length} C-RANs.</p>
        </div>
        <div className="glance">
          <b>{openIncidents}</b>
          <span>open incidents</span>
          <p className="muted small">
            {scored} scored · {lastIncident ? `last at ${lastIncident.scope}` : "none yet"}
          </p>
        </div>
      </footer>

      <footer className="topology-foot muted small">
        Live probe evidence from the managed lab. UEs are grouped by gNodeB; each chip shows the
        IMSI tail and tunnel address. Faulted gNodeBs turn red and their UEs follow.
      </footer>
    </div>
  );
}