import { useMemo, useState } from "react";
import type { MapData } from "../types";

export function InventoryView({ data }: { data: MapData | null }) {
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const kinds = useMemo(
    () => Array.from(new Set((data?.entities ?? []).map(entity => entity.kind))).sort(),
    [data],
  );
  const items = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (data?.entities ?? []).filter(entity =>
      (!kind || entity.kind === kind) &&
      (!needle || [entity.id, entity.name, entity.kind, entity.source]
        .some(value => String(value).toLowerCase().includes(needle))))
      .slice(0, 2000);
  }, [data, kind, query]);

  return (
    <section className="panel">
      <h2>Inventory</h2>
      <div className="controls">
        <input value={query} onChange={event => setQuery(event.target.value)}
          placeholder="Search id, name, kind" className="search" />
        <select value={kind} onChange={event => setKind(event.target.value)}>
          <option value="">All kinds</option>
          {kinds.map(item => <option key={item} value={item}>{item}</option>)}
        </select>
        <span className="chip">{items.length} shown</span>
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>ID</th><th>Name</th><th>Kind</th><th>Source</th><th>Status</th><th>Probes</th></tr></thead>
          <tbody>
            {items.map(entity => (
              <tr key={entity.id}>
                <td>{entity.id}</td>
                <td>{entity.name}</td>
                <td>{entity.kind}</td>
                <td>{entity.source}</td>
                <td>{entity.status ?? "—"}</td>
                <td>{entity.expected ? `${entity.healthy}/${entity.expected}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}