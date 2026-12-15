// Protocol ladder: the signalling between UE, gNodeB, AMF, SMF and UPF around an incident, from the functions' own logs.
import { type CSSProperties, useEffect, useState } from "react";
import { api, useLive } from "../store";

const LANES = [["ue", "UE"], ["gnb", "gNodeB"], ["amf", "AMF"], ["smf", "SMF"], ["upf", "UPF"]] as const;
const LANE = Object.fromEntries(LANES.map(([id], index) => [id, index]));
const LABEL = Object.fromEntries(LANES);
type Message = { at: string; protocol: string; from: string; to: string; name: string; state: "ok" | "failed" | "missing"; detail: string; entity: string; count: number };
type Note = { at: string; note: string; kind: string };
type Data = { rows: (Message | Note)[]; left_out: number; left_out_after: string | null; gnbs: string[]; unreadable: string[] };
const isNote = (row: Message | Note): row is Note => "note" in row;
const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour12: false }) + "." + String(new Date(iso).getMilliseconds()).padStart(3, "0");

export default function Ladder({ incidentId, open }: { incidentId: string; open: boolean }) {
  const { data: live } = useLive();
  const name = (id: string) => live?.topology?.entities.find((entity) => entity.id === id)?.name ?? id;
  const [data, setData] = useState<Data | null>(null);
  const [problems, setProblems] = useState(false);
  const [gnb, setGnb] = useState("");
  useEffect(() => {
    let current = true;
    setData(null); setGnb("");
    const load = () => api<Data>(`/api/incidents/${incidentId}/ladder`).then((next) => current && setData(next)).catch(() => {});
    load();
    const timer = open ? setInterval(load, 5000) : undefined;
    return () => { current = false; clearInterval(timer); };
  }, [incidentId, open]);
  if (!data) return <p className="muted">Reading the logs…</p>;
  const messages = data.rows.filter((row) => !isNote(row)) as Message[];
  if (!messages.length) return <p className="muted">No signalling is left for this incident. The logs go when the lab is redeployed; incidents that resolve while the console runs keep theirs.</p>;
  const rows = data.rows.filter((row) => isNote(row) || ((!problems || row.state !== "ok") && (!gnb || row.entity === gnb || !data.gnbs.includes(row.entity))));
  const bad = messages.filter((row) => row.state !== "ok").length;
  const cut = data.left_out ? rows.findIndex((row) => row.at > data.left_out_after!) : -1;
  return (
    <div className="ladder">
      <div className="ladder-bar">
        <label><input type="checkbox" checked={problems} onChange={(e) => setProblems(e.target.checked)} /> Only problems ({bad})</label>
        {data.gnbs.length > 1 && (
          <select value={gnb} onChange={(e) => setGnb(e.target.value)} aria-label="gNodeB">
            <option value="">All gNodeBs</option>
            {data.gnbs.map((id) => <option key={id} value={id}>{name(id)}</option>)}
          </select>
        )}
        <span className="ladder-key"><i data-state="ok" /> sent <i data-state="failed" /> ✕ failed <i data-state="missing" /> ? no answer</span>
      </div>
      <div className="ladder-scroll" tabIndex={0} role="region" aria-label="Signalling messages">
        <div className="ladder-head"><span />{LANES.map(([id, label]) => <b key={id}>{label}</b>)}</div>
        <ol>
          {rows.map((row, index) => (
            <li key={index} className={isNote(row) ? "note" : ""} data-kind={isNote(row) ? row.kind : undefined} data-cut={index === cut ? `${data.left_out} rows left out` : undefined}>
              <time>{clock(row.at)}</time>
              {isNote(row) ? <span>{row.note}</span> : <Arrow row={row} where={data.gnbs.length > 1 && !gnb && data.gnbs.includes(row.entity) ? name(row.entity) : ""} />}
            </li>
          ))}
        </ol>
      </div>
      {data.unreadable.length > 0 && <p className="muted small">Could not read the logs of {data.unreadable.join(", ")}.</p>}
    </div>
  );
}

function Arrow({ row, where }: { row: Message; where: string }) {
  const from = LANE[row.from], to = LANE[row.to], inside = from === to;
  const style = { "--from": Math.min(from, to), "--span": Math.abs(from - to) } as CSSProperties;
  const mark = row.state === "failed" ? "✕ " : row.state === "missing" ? "? " : "";
  const more = [row.protocol, row.state === "missing" ? "no answer" : row.detail, where].filter(Boolean).join(" · ");
  return (
    <div className="ladder-lanes">
      <div className="ladder-arrow" data-state={row.state} data-way={inside ? "inside" : to > from ? "right" : "left"} style={style}
           title={`${LABEL[row.from]}${inside ? "" : ` → ${LABEL[row.to]}`}: ${row.name}${more ? ` (${more})` : ""}`}>
        <span>{mark}{row.name}{row.count > 1 && <em> ×{row.count}</em>}</span>
        {!inside && <i />}
        {more && <small>{more}</small>}
      </div>
    </div>
  );
}
