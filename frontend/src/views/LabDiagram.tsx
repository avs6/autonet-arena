// How the lab is built: the console, the 5G core and each C-RAN site as Docker containers on Docker networks,
// drawn from the live topology with each container's live status.
import { Entity, statusOf, useLive } from "../store";

function Box({ e, title, sub, lines, kind }: { e?: Entity; title: string; sub?: string; lines?: (string | false | undefined)[]; kind: string }) {
  const { data } = useLive();
  const state = e ? statusOf(data?.signals[e.id]) : "unknown";
  return (
    <div className={`lab-box ${kind}`} data-state={state} title={e ? `${e.id} · ${state}` : undefined}>
      <span className="lab-box-head"><i />{title}</span>
      {sub && <small className="lab-box-sub">{sub}</small>}
      {lines?.filter(Boolean).map((line) => <code key={line as string}>{line}</code>)}
    </div>
  );
}

const Pipe = ({ label, net, side }: { label: string; net?: string; side?: string }) => (
  <div className="lab-pipe"><span className="lab-pipe-line" /><span className="lab-pipe-label"><b>{label}</b>{net && <code>{net}</code>}</span>
    {side && <span className="lab-pipe-side">{side}</span>}</div>
);

export default function LabDiagram() {
  const { data } = useLive();
  const entities = data?.topology?.entities ?? [];
  if (!data?.topology) return <p className="muted">No network deployed. Apply a topology in <a href="#/settings/network">Network build</a>.</p>;
  const region = entities.find((e) => e.kind === "region");
  const nfs = entities.filter((e) => e.kind === "nf");
  const amf = nfs.find((e) => e.attrs.nf_type === "amf"), smf = nfs.find((e) => e.attrs.nf_type === "smf");
  const crans = entities.filter((e) => e.kind === "cran");
  const containers = entities.filter((e) => e.attrs.container).length + entities.filter((e) => e.attrs.probe_container).length;
  const kids = (id: string, kind: string) => entities.filter((e) => e.parent === id && e.kind === kind);
  return (
    <div className="lab-diagram">
      <header className="lab-head">
        <div>
          <p className="eyebrow">Lab setup</p>
          <h2>{data.topology.name ?? "Lab"}: {containers} containers on {1 + crans.length * 4} Docker networks</h2>
          <p className="muted">Open5GS 5G core and UERANSIM radio and phones, one Docker network per interface. The console reads
            telemetry from probes and containers, and the harnesses act only through its tool gateway.</p>
        </div>
        <div className="lab-legend">
          <span><i className="lg-box" />Container</span><span><i className="lg-net" />Docker network</span>
          <span><i className="lg-ok" />Running</span><span><i className="lg-bad" />Down / degraded</span>
        </div>
      </header>

      <div className="lab-host">
        <p className="lab-host-title">Host · Docker Engine</p>
        <div className="lab-top">
          <div className="lab-console">
            <Box kind="console" title="ANL4 console" sub={`${location.host} · FastAPI + React`}
                 lines={["/ws/live  live state to the browser", "/api  operator and lab API", "/tmf-api  TMF639 · 642 · 652", "/mcp  harness tool gateway"]} />
            <div className="lab-console-parts">
              <Box kind="part" title="Telemetry collector" sub="every 2 s" lines={["probe results, container state, NF logs"]} />
              <Box kind="part" title="Incident engine" sub="detectors → incidents" lines={["only telemetry opens incidents"]} />
              <Box kind="part" title="Harnesses" sub="investigate, propose" lines={["read-only tools, per-incident token"]} />
              <Box kind="part" title="Executor and policy" sub={`autonomy L${data.policy.level}`} lines={["fixes run here, then verified"]} />
            </div>
          </div>
          <div className="lab-arrow"><span>Docker API · docker exec</span></div>
          <div className="lab-core">
            <Pipe label="core_net" net={region?.attrs.core_net} side={`PLMN ${region?.attrs.plmn} · UE pool ${region?.attrs.ue_pool}`} />
            <div className="lab-nfs">
              {nfs.map((nf) => <Box key={nf.id} e={nf} kind="nf" title={nf.name} lines={[nf.attrs.ip]} />)}
            </div>
            <p className="lab-caption">5G core (Open5GS) · {nfs.length} network functions</p>
          </div>
        </div>

        <div className="lab-sites" style={{ gridTemplateColumns: `repeat(${crans.length}, minmax(15rem, 1fr))` }}>
          {crans.map((cran) => {
            const gnbs = kids(cran.id, "gnb");
            const upf = kids(cran.id, "upf")[0], router = kids(cran.id, "router")[0], edge = kids(cran.id, "edge")[0];
            return (
              <section key={cran.id} className="lab-site">
                <header><b>{cran.name}</b><small>TAC {cran.attrs.tac}</small></header>
                <div className="lab-row">
                  {gnbs.map((gnb) => {
                    const ues = entities.find((e) => e.kind === "ue_block" && e.parent === gnb.id);
                    return ues ? <Box key={ues.id} e={ues} kind="ue" title={`${ues.attrs.count} UEs`} sub="UERANSIM nr-ue"
                                      lines={[ues.attrs.fh_ip, `probe: ${ues.attrs.probe_container}`]} /> : null;
                  })}
                </div>
                <Pipe label="Fronthaul (radio)" net={cran.attrs.fronthaul} />
                <div className="lab-row">
                  {gnbs.map((gnb) => <Box key={gnb.id} e={gnb} kind="gnb" title={gnb.name.replace(`${cran.name.replace(/ C-RAN$/, "")} `, "")}
                                          sub="UERANSIM nr-gnb" lines={[`fh ${gnb.attrs.fh_ip}`, `n3 ${gnb.attrs.n3_ip}`]} />)}
                </div>
                <Pipe label="N3 · GTP-U" net={cran.attrs.n3} side={`N2 · NGAP → AMF ${amf?.attrs.ip ?? ""} (core_net)`} />
                {upf && <Box e={upf} kind="upf" title={upf.name} sub="Open5GS UPF" lines={[`n3 ${upf.attrs.n3_ip} · n6 ${upf.attrs.n6_ip}`]} />}
                <Pipe label="N6" net={cran.attrs.n6} side={`N4 · PFCP ${upf?.attrs.pfcp_ip ?? ""} → SMF ${smf?.attrs.ip ?? ""}`} />
                {router && <Box e={router} kind="router" title={router.name} sub="Linux router" lines={[`${router.attrs.n6_ip} ↔ ${router.attrs.edge_ip}`]} />}
                <Pipe label="Edge LAN" net={cran.attrs.edge} />
                {edge && <Box e={edge} kind="edge" title={edge.name} sub="HTTP service" lines={[`${edge.attrs.ip}:${edge.attrs.port}`]} />}
              </section>
            );
          })}
        </div>
      </div>
      <p className="muted small">Addresses and names come from the deployed topology ({data.topology.name}, revision {data.topology.rev}).
        Change the layout in <a href="#/settings/network">Network build</a>.</p>
    </div>
  );
}
