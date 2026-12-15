// TM Forum Open APIs: what ANL4 exposes, and conformance checks that run in the browser against the live endpoints.
import { type FormEvent, useEffect, useState } from "react";
import { ago, api as call } from "../store";

type Result = { name: string; state: "pass" | "fail" | "skip"; detail: string };
type Api = { id: string; name: string; version: string; path: string; resource: string; maps: string; filter: [string, string];
             required: string[]; enums: Record<string, string[]>; count: (items: any[]) => string };

const APIS: Api[] = [
  { id: "TMF639", name: "Resource Inventory Management", version: "v4", resource: "resource",
    path: "/tmf-api/resourceInventoryManagement/v4/resource",
    maps: "Every topology entity (region, core, NFs, C-RAN sites, gNodeBs, UPFs, UE blocks, links) with its live operational state.",
    filter: ["category", "gnb"], required: ["id", "href", "@type", "name", "resourceSpecification", "resourceStatus", "operationalState"],
    enums: { resourceStatus: ["alarm", "available", "installed", "notExists", "pendingRemoval", "planned", "reserved", "standby", "suspended", "unknown"],
             operationalState: ["enable", "disable"], administrativeState: ["locked", "unlocked", "shutdown"] },
    count: (items) => `${items.length} resources · ${items.filter((r) => r.resourceStatus === "alarm").length} in alarm` },
  { id: "TMF642", name: "Alarm Management", version: "v4", resource: "alarm",
    path: "/tmf-api/alarmManagement/v4/alarm",
    maps: "Every incident symptom the telemetry raised, as a raised or cleared alarm on the affected resource.",
    filter: ["state", "cleared"], required: ["id", "href", "@type", "alarmType", "perceivedSeverity", "probableCause", "state", "alarmRaisedTime", "alarmedObject", "sourceSystemId"],
    enums: { alarmType: ["communicationsAlarm", "processingErrorAlarm", "environmentalAlarm", "qualityOfServiceAlarm", "equipmentAlarm",
                         "integrityViolation", "operationalViolation", "physicalViolation", "securityService", "mechanismViolation", "timeDomainViolation"],
             perceivedSeverity: ["critical", "major", "minor", "warning", "indeterminate", "cleared"],
             state: ["raised", "updated", "cleared"], ackState: ["acknowledged", "unacknowledged"] },
    count: (items) => `${items.length} alarms · ${items.filter((a) => a.state === "raised").length} raised` },
  { id: "TMF621", name: "Trouble Ticket", version: "v4", resource: "troubleTicket",
    path: "/tmf-api/troubleTicket/v4/troubleTicket",
    maps: "One ticket per incident, with its alarms, its timeline as notes, and a status that follows the incident.",
    filter: ["status", "resolved"], required: ["id", "href", "@type", "status", "name", "description", "severity", "ticketType", "creationDate", "relatedEntity", "note"],
    enums: { status: ["acknowledged", "rejected", "pending", "held", "inProgress", "cancelled", "closed", "resolved"] },
    count: (items) => `${items.length} tickets · ${items.filter((t) => ["acknowledged", "inProgress"].includes(t.status)).length} open` },
  { id: "TMF652", name: "Resource Order Management", version: "v4", resource: "resourceOrder",
    path: "/tmf-api/resourceOrderManagement/v4/resourceOrder",
    maps: "Each network build as a resource order. POSTing an order deploys a topology spec to the lab.",
    filter: ["state", "completed"], required: ["id", "href", "@type", "state", "orderDate", "resourceOrderItem"],
    enums: { state: ["acknowledged", "rejected", "pending", "held", "inProgress", "cancelled", "completed", "failed", "partial",
                     "assessingCancellation", "pendingCancellation"] },
    count: (items) => `${items.length} orders` },
];

const get = (path: string) => fetch(path, { headers: { "x-anl4-console": "1" } });
const pass = (name: string, detail: string): Result => ({ name, state: "pass", detail });
const fail = (name: string, detail: string): Result => ({ name, state: "fail", detail });
const skip = (name: string, detail: string): Result => ({ name, state: "skip", detail });
const check = (name: string, ok: boolean, good: string, bad: string) => (ok ? pass(name, good) : fail(name, bad));

async function conformance(api: Api): Promise<{ results: Result[]; items: any[] }> {
  const results: Result[] = [];
  const response = await get(api.path);
  const items = await response.json().catch(() => null);
  results.push(check("List returns 200 with a JSON array", response.ok && Array.isArray(items), `${items?.length} items`, `HTTP ${response.status}`));
  if (!Array.isArray(items)) return { results, items: [] };
  const first = items[0];
  if (!first) {
    for (const name of ["Mandatory attributes present", "Enumerated values valid", "href resolves to the same entity", "fields= selects attributes", "offset / limit paging", "Attribute filtering"])
      results.push(skip(name, `no ${api.resource} yet to check`));
  } else {
    const missing = items.flatMap((item) => api.required.filter((key) => item[key] === undefined || item[key] === null).map((key) => `${item.id}.${key}`));
    results.push(check("Mandatory attributes present", !missing.length, `${api.required.join(", ")} on all ${items.length}`, `missing ${missing.slice(0, 3).join(", ")}`));
    const bad = items.flatMap((item) => Object.entries(api.enums).filter(([key, allowed]) => item[key] != null && !allowed.includes(item[key])).map(([key]) => `${item.id}.${key}=${item[key]}`));
    results.push(check("Enumerated values valid", !bad.length, Object.keys(api.enums).join(", "), bad.slice(0, 3).join(", ")));
    const own = await get(new URL(first.href).pathname).then((r) => r.json()).catch(() => null);
    results.push(check("href resolves to the same entity", own?.id === first.id, `GET ${new URL(first.href).pathname}`, "href did not return the item"));
    const picked = await get(`${api.path}?fields=${api.required[3] ?? "name"}`).then((r) => r.json()).catch(() => []);
    const keys = new Set(Object.keys(picked[0] ?? {}));
    results.push(check("fields= selects attributes", keys.size > 0 && [...keys].every((k) => ["id", "href", "@type", api.required[3] ?? "name"].includes(k)),
      `?fields=${api.required[3]} → ${[...keys].join(", ")}`, `got ${[...keys].join(", ")}`));
    const paged = await get(`${api.path}?offset=0&limit=1`);
    const total = paged.headers.get("X-Total-Count"), count = paged.headers.get("X-Result-Count");
    results.push(check("offset / limit paging", count === "1" && Number(total) === items.length && paged.status === (items.length > 1 ? 206 : 200),
      `HTTP ${paged.status} · X-Total-Count ${total} · X-Result-Count ${count}`, `HTTP ${paged.status}, headers ${total}/${count}`));
    const [key, value] = api.filter;
    const filtered = await get(`${api.path}?${key}=${value}`).then((r) => r.json()).catch(() => null);
    results.push(check("Attribute filtering", Array.isArray(filtered) && filtered.every((item: any) => item[key] === value) && filtered.length === items.filter((i) => i[key] === value).length,
      `?${key}=${value} → ${filtered?.length} of ${items.length}`, "filter returned other items"));
  }
  const missingOne = await get(`${api.path}/does-not-exist`);
  const error = await missingOne.json().catch(() => ({}));
  results.push(check("Unknown id → 404 with TMF630 error", missingOne.status === 404 && !!error.code && !!error.reason,
    `{code: "${error.code}", reason: "${error.reason}"}`, `HTTP ${missingOne.status} ${JSON.stringify(error).slice(0, 60)}`));
  return { results, items };
}

const HUB = "/tmf-api/alarmManagement/v4/hub";
type Delivery = { event_id: string; event_type: string; title: string; at: string; state: "delivered" | "retrying" | "failed" | "dropped"; attempts: number; detail: string };
type Listener = { id: string; callback: string; query: string; registeredAt: string; deliveries: Delivery[] };

function Listeners() {
  const [items, setItems] = useState<Listener[] | null>(null);
  const [callback, setCallback] = useState("");
  const [query, setQuery] = useState("state=raised");
  const load = () => get(HUB).then((r) => (r.ok ? r.json() : [])).then(setItems).catch(() => {});
  useEffect(() => { load(); const timer = setInterval(load, 3000); return () => clearInterval(timer); }, []);
  const add = (event: FormEvent) => {
    event.preventDefault();
    call(HUB, { method: "POST", json: { callback, query } }).then(() => { setCallback(""); load(); }).catch(() => {});
  };
  return (
    <section className="tmf-guidelines tmf-hub">
      <h3>Alarm event listeners</h3>
      <p className="muted">A registered system gets an HTTP POST when an alarm is raised, cleared or acknowledged, so it does not have to poll TMF642.
        Failed deliveries are tried five times.</p>
      <form onSubmit={add}>
        <label>Callback URL<input type="url" required value={callback} onChange={(e) => setCallback(e.target.value)} placeholder="http://oss.example:9000/alarms" /></label>
        <label>Query<input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="all alarm events" /></label>
        <button className="quiet" type="submit">Register</button>
      </form>
      {items && !items.length && <p className="muted small">No listeners registered.</p>}
      <ul>
        {(items ?? []).map((item) => {
          const last = item.deliveries[0];
          return (
            <li key={item.id} data-state={last?.state ?? "idle"}>
              <div><b>{item.callback}</b><small>{item.query ? <code>?{item.query}</code> : "all alarm events"} · registered {ago(item.registeredAt)}</small></div>
              <div><b>{last ? last.title : "Nothing sent yet"}</b>
                {last && <small><em>{last.state}</em> · {last.detail} · attempt {last.attempts} · {ago(last.at)}</small>}</div>
              <button className="ghost" aria-label={`Remove ${item.callback}`} onClick={() => call(`${HUB}/${item.id}`, { method: "DELETE" }).then(load).catch(() => {})}>Remove</button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default function Tmf() {
  const [runs, setRuns] = useState<Record<string, { results: Result[]; items: any[] }>>({});
  const [open, setOpen] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const run = async () => {
    setRunning(true);
    const next: typeof runs = {};
    for (const api of APIS) next[api.id] = await conformance(api).catch(() => ({ results: [fail("Endpoint reachable", "request failed")], items: [] }));
    setRuns(next);
    setRunning(false);
  };
  useEffect(() => { run(); }, []);
  const all = Object.values(runs).flatMap((r) => r.results);
  const passed = all.filter((r) => r.state === "pass").length, failed = all.filter((r) => r.state === "fail").length;
  return (
    <div className="tmf">
      <section className="tmf-hero">
        <div>
          <p className="eyebrow">TM Forum Open APIs</p>
          <h2>Inventory, alarms, tickets and orders through standard TM Forum APIs.</h2>
          <p className="muted">ANL4 exposes the live network through TMF639, TMF642, TMF621 and TMF652 (v4), following the TMF630 REST design guidelines,
            so an OSS/BSS can read the inventory, follow alarms, track incidents as tickets and order a network build without custom adapters.
            The checks below run in your browser against the live endpoints.</p>
        </div>
        <div className="tmf-score" data-state={failed ? "fault" : running ? "running" : "healthy"}>
          <strong>{running ? "…" : `${passed}/${passed + failed}`}</strong>
          <span>{running ? "running checks" : failed ? `${failed} check${failed > 1 ? "s" : ""} failing` : "checks passing"}</span>
          <button className="quiet" onClick={run} disabled={running}>Run again</button>
        </div>
      </section>
      <div className="tmf-grid">
        {APIS.map((api) => {
          const result = runs[api.id];
          const ok = result?.results.filter((r) => r.state === "pass").length ?? 0;
          const bad = result?.results.filter((r) => r.state === "fail").length ?? 0;
          return (
            <section key={api.id} className="tmf-card" data-state={!result ? "running" : bad ? "fault" : "healthy"}>
              <header>
                <span className="tmf-id">{api.id}</span>
                <div><h3>{api.name}</h3><small>{api.version} · <code>{api.path.replace("/tmf-api", "")}</code></small></div>
              </header>
              <p className="tmf-maps">{api.maps}</p>
              <p className="tmf-live">{result ? api.count(result.items) : "…"}</p>
              <ul className="tmf-checks">
                {(result?.results ?? []).map((r) => (
                  <li key={r.name} data-state={r.state}><i>{r.state === "pass" ? "✓" : r.state === "fail" ? "✕" : "–"}</i>
                    <span><b>{r.name}</b><small>{r.detail}</small></span></li>
                ))}
              </ul>
              <footer>
                <span>{result ? `${ok} passed${bad ? ` · ${bad} failed` : ""}` : "checking…"}</span>
                <button className="ghost" onClick={() => setOpen(open === api.id ? null : api.id)}>{open === api.id ? "Hide sample" : "Sample payload"}</button>
                <a href={api.path} target="_blank" rel="noreferrer">Open ↗</a>
              </footer>
              {open === api.id && <pre className="tmf-sample">{JSON.stringify(result?.items[0] ?? "No items yet", null, 2)}</pre>}
            </section>
          );
        })}
      </div>
      <Listeners />
      <section className="tmf-guidelines">
        <h3>TMF630 REST guidelines in use</h3>
        <div className="tmf-rules">
          <p><code>?fields=name,resourceStatus</code><span>Attribute selection. <code>id</code>, <code>href</code> and <code>@type</code> are always returned.</span></p>
          <p><code>?offset=0&amp;limit=20</code><span>Paging. <code>X-Total-Count</code> and <code>X-Result-Count</code> headers; 206 when the page is partial.</span></p>
          <p><code>?state=raised</code><span>Attribute filtering. Dotted paths reach nested values (<code>resourceSpecification.id=gnb</code>); commas mean OR.</span></p>
          <p><code>{"{code, reason, message, status}"}</code><span>Error body on every 4xx under <code>/tmf-api</code>.</span></p>
          <p><code>GET /tmf-api</code><span>Lists the APIs, their versions and base URLs.</span></p>
        </div>
        <p className="muted small">These checks are modelled on the TMF v4 specifications and the TMF630 guidelines. They are not the TM Forum
          Conformance Test Kit (CTK); official certification comes from running the CTK through TM Forum's Open API conformance programme.
          Full endpoint list: <a href="#/settings/apis">Settings → APIs</a>.</p>
      </section>
    </div>
  );
}
