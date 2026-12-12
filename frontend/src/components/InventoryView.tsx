import { useMemo, useState } from "react";

import type { MapData, MapEntity } from "../types";

const KIND_LABEL: Record<string, string> = {
  region: "Region",
  core_site: "Core site",
  cran_site: "C-RAN",
  cell_site: "Cell site",
  gnb: "gNodeB",
  cell: "Cell",
  network_function: "Core NF",
  edge_app: "Edge app",
  ue: "UE",
  ue_block: "UE block",
  host: "Host",
};

const ORDER = ["region", "core_site", "cran_site", "cell_site", "gnb", "cell",
  "network_function", "edge_app", "ue_block", "ue"];

function parentOf(entity: MapEntity): string {
  if (entity.kind === "gnb") return entity.cran ?? "—";
  if (entity.kind === "cell_site") return entity.cran ?? "—";
  if (entity.kind === "ue" || entity.kind === "ue_block") return entity.gnb ?? "—";
  if (entity.kind === "cell") return entity.gnb ?? "—";
  if (entity.kind === "network_function" || entity.kind === "edge_app") return (entity as any).site ?? "—";
  return "—";
}

function detailOf(entity: MapEntity): string {
  if (entity.kind === "gnb") {
    return `${entity.status ?? "—"} · ${entity.healthy ?? 0}/${entity.expected ?? 0} probes · ${entity.ues ?? 0} UEs`;
  }
  if (entity.kind === "cran_site") {
    return `${entity.status ?? "—"} · ${entity.healthy ?? 0}/${entity.expected ?? 0} probes · ${entity.ues ?? 0} UEs`;
  }
  if (entity.kind === "ue") {
    return `${entity.imsi ?? entity.id} · ${entity.ue_ip ?? "no tunnel"} · ${entity.status ?? "pending"}`;
  }
  if (entity.kind === "ue_block") return `${entity.count ?? 0} UEs`;
  if (entity.kind === "network_function") return entity.nf_type ?? "network function";
  return entity.status ?? "—";
}

function stateClass(entity: MapEntity): string {
  if (entity.kind === "ue") return entity.status === "healthy" ? "healthy"
    : entity.status === "fault" ? "fault" : "pending";
  return entity.status ?? "";
}

export function InventoryView({ data }: { data: MapData | null }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");

  const rows = useMemo(() => {
    if (!data) return [];
    const needle = query.trim().toLowerCase();
    return data.entities
      .filter(entity => kind === "all" || entity.kind === kind)
      .filter(entity => !needle
        || entity.id.toLowerCase().includes(needle)
        || entity.name.toLowerCase().includes(needle)
        || (entity as any).imsi?.includes(needle))
      .sort((left, right) => {
        const byKind = ORDER.indexOf(left.kind) - ORDER.indexOf(right.kind);
        return byKind !== 0 ? byKind : left.name.localeCompare(right.name);
      });
  }, [data, kind, query]);

  const kinds = useMemo(() => {
    const present = new Set((data?.entities ?? []).map(entity => entity.kind));
    return ORDER.filter(item => present.has(item));
  }, [data]);

  if (!data) return <p className="muted">Loading inventory…</p>;

  const gnbs = data.entities.filter(entity => entity.kind === "gnb").length;
  const ues = data.entities.filter(entity => entity.kind === "ue").length;

  return (
    <div className="stack inventory">
      <section className="panel controls">
        <input className="search" value={query} placeholder="Search id, name or IMSI"
          onChange={event => setQuery(event.target.value)} aria-label="Search inventory" />
        <select value={kind} onChange={event => setKind(event.target.value)}
          aria-label="Filter kind">
          <option value="all">All kinds</option>
          {kinds.map(item => (
            <option value={item} key={item}>{KIND_LABEL[item] ?? item}</option>
          ))}
        </select>
        <span className="chip">{rows.length} of {data.entities.length}</span>
        <span className="chip">{gnbs} gNodeBs</span>
        <span className="chip">{ues} UEs</span>
      </section>

      <section className="panel table-panel">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th><th>Kind</th><th>Parent</th><th>Detail</th><th>ID</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(entity => (
                <tr key={entity.id} className={stateClass(entity)}>
                  <td>{entity.name}</td>
                  <td>{KIND_LABEL[entity.kind] ?? entity.kind}</td>
                  <td className="mono">{parentOf(entity)}</td>
                  <td className="detail-cell">{detailOf(entity)}</td>
                  <td className="mono muted">{entity.id}</td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={5} className="muted">Nothing matches that filter.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}