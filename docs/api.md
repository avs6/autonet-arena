# APIs

Everything the console does goes through these APIs, so anything you can do in the UI you can also script. All of them are served by `python -m anl4 serve`, at `http://127.0.0.1:8184` by default.

> **Interactive explorer:** FastAPI serves an OpenAPI explorer at [/docs](/docs) and the raw schema at [/openapi.json](/openapi.json). Use this page to learn which API to use when, and the explorer to try individual calls.

## Who can call what

The console only accepts connections from this machine (loopback), plus the LAN subnet if one is set in `ANL4_LAN_SUBNET`.

| Caller | How it identifies itself | Role |
|---|---|---|
| The console on this machine | Loopback request with header `x-anl4-console: 1` and a same-origin `Origin` | `admin` (as `local-operator`) |
| Anyone else | `Authorization: Bearer <token>`; an admin creates tokens in **Settings → Identity and users** | the token's role |
| A harness calling tools | `Authorization: Bearer <per-incident tool token>` from its incident envelope | tools only, scoped to the incident |

Roles rank `viewer` < `partner` < `operator` < `admin`. Read (`GET`) routes are open to any allowed caller. Each write route needs the role listed below; a call without an identity gets `401`, and a call with too low a role gets `403`.

```bash
# Examples below use a token; on this machine you can use the console header instead.
TOKEN=...            # from Settings → Identity and users
B=http://127.0.0.1:8184
curl -s $B/api/health
curl -s -X POST $B/api/lab/inject -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" -d '{"fault": "gnb-down", "target": "cran-1-gnb-1"}'
```

## Live state

Use these to watch the network and the incidents as they change, instead of polling many endpoints.

| Method | Path | Role | Use it for |
|---|---|---|---|
| WS | `/ws/live` | loopback, or `?token=` | The one live feed. The first message is `{"type": "snapshot", "data": {...}}`, and later messages are `{"type": "delta", "data": {<only changed keys>}}`. Keys: `topology`, `signals`, `incidents`, `proposals`, `harness_runs`, `policy`, `lab`, `job`, `show`. |
| GET | `/api/health` | – | Liveness check: `ok`, the deployed topology revision, the time of the last telemetry sample, and any collector error. |
| GET | `/api/me` | – | Who the server thinks you are (name and role). |

```javascript
const socket = new WebSocket("ws://127.0.0.1:8184/ws/live?token=" + TOKEN);
let state = {};
socket.onmessage = (event) => {
  const message = JSON.parse(event.data);
  state = message.type === "snapshot" ? message.data : { ...state, ...message.data };
};
```

## Network build (topology)

Use these to describe the lab as a small spec, see what would change, and deploy it. A spec looks like this:

```yaml
name: laptop-1cran
city: dallas
crans:
  - {id: cran-1, gnbs: 2, ues_per_gnb: 4}
```

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/topology` | – | The deployed topology: every entity (C-RAN, gNodeB, UE block, UPF, router, edge, core NF) with its parent, location and attributes. |
| GET | `/api/topology/specs` | – | The saved example specs (`topologies/*.yaml`). |
| GET | `/api/topology/specs/{name}` | – | One saved spec. |
| GET | `/api/topology/revisions` | – | Every applied revision, newest last. |
| POST | `/api/topology/parse` | viewer | Turns YAML into a validated spec. Body: `{"yaml": "..."}`. |
| POST | `/api/topology/plan` | operator | Dry run: which containers would be created, recreated or removed. Body: a spec. |
| POST | `/api/topology/apply` | operator | Deploys the spec as a background job. Body: a spec. Watch `job` on the live feed, or poll `/api/job`. |
| GET | `/api/job` | – | The current or last build job, with its log. |
| POST | `/api/lab/down` | admin | Tears the whole lab down. |

## Fault injection and scoring (lab)

Use these to break the lab on purpose and to score the harnesses. Faults only change containers and links. They never open incidents; telemetry has to notice them. Lab mode must be on (**Settings → Model and autonomy**).

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/lab/catalog` | – | The 13 faults by layer, with a description of each and the valid targets in the current topology. |
| POST | `/api/lab/inject` | operator | Injects one fault. Body: `{"fault": "gnb-down", "target": "cran-1-gnb-1", "ttl_s": 300}`. After `ttl_s` the lab reverts the fault itself. |
| POST | `/api/lab/clear/{injection_id}` | operator | Reverts one injected fault now. |
| POST | `/api/lab/clear-all` | operator | Reverts every active fault. |
| GET | `/api/lab/scenarios` | – | Scripted scenarios (`scenarios/*.yaml`). |
| POST | `/api/lab/scenario/{name}` | operator | Runs a scenario: a fixed schedule of faults. |
| POST | `/api/lab/chaos` | operator | Runs a seeded random fault schedule. Body: `{"seed": 42, "duration_s": 600, "mean_interval_s": 90, "faults": null, "ttl_s": 120}`. |
| GET | `/api/lab/runs` | – | Runs (manual, chaos or scenario) and their injections. |
| POST | `/api/lab/runs/{run_id}/end` | operator | Ends a run and stops its program, which makes the report available. |
| GET | `/api/lab/trends?days=30` | – | Time to diagnose, time to fix and accuracy per harness for every scored fault, oldest first. The values come from the run reports. |
| POST | `/api/lab/match` | operator | Runs one fault program once per harness, each harness working alone. Body: `{"harnesses": ["rules", "llm"], "scenario": "near-twins"}`, or `"seed": 42, "count": 5` in place of `scenario` for random faults, one at a time. 409 while the lab is busy. |
| POST | `/api/lab/match/stop` | operator | Stops the match. The run it cuts short is not ranked. |
| GET | `/api/lab/leaderboard` | – | One ranked table per fault program, newest first: accuracy, verified fixes, median times and tool calls, and accuracy per fault. |
| GET | `/api/lab/runs/{run_id}/report` | – | The score against the answer key: detection, false positives, time to detect and diagnose, RCA, correct action and MTTR, overall and per harness. Add `?format=markdown` for a printable report. Returns `409` until the run has ended. |

## Incidents, fixes and autonomy

Use these to follow incidents, ask for another opinion, and approve or decline fixes.

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/incidents` | – | The newest 200 incidents: scope, status, symptoms, finding and proposals. |
| GET | `/api/incidents/{id}` | – | One incident with its full timeline: symptoms, tool calls, findings, proposals, approvals, actions and verification. |
| GET | `/api/incidents/{id}/ladder` | – | The signalling around an incident, from the network functions' own logs: `rows` in time order, each a message (`from`, `to`, `name`, `state` of `ok`, `failed` or `missing`, `count`) or a note from the timeline. Saved when the incident resolves; before that it is read live. |
| POST | `/api/incidents/{id}/investigate` | operator | Runs a harness on the incident. Body: `{"harness": "llm", "propose": false}`. With `propose: false` it gives a second opinion only. |
| GET | `/api/incidents/{incident_id}/report` | – | The root-cause report as `{"markdown": …}`. 409 while the incident is open. |
| POST | `/api/incidents/{id}/close` | operator | Closes an incident by hand. |
| POST | `/api/proposals/{id}/approve` | operator | Approves a fix. At L3 a fix runs only after approval; with two-person approval it needs two different people. |
| POST | `/api/proposals/{id}/decline` | operator | Declines a fix. Body: `{"reason": "..."}`. |
| POST | `/api/policy` | operator | Changes autonomy on the fly. Body (any subset): `{"level": 3 or 4, "kill_switch": true, "two_person": false}`. The kill switch stops every automatic action at once. |
| GET | `/api/audit` | – | Append-only audit log: who proposed, approved, executed and verified what. |

## Autonomous Network Harnesses

Use these to manage harnesses. **Settings → Harness registration** has the full guide to building one.

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/harnesses` | – | Built-in and registered harnesses. |
| POST | `/api/harnesses` | admin | Registers a remote harness. Body: `{"name", "endpoint", "description", "api_key"}`. |
| DELETE | `/api/harnesses/{name}` | admin | Removes a remote harness. |
| POST | `/api/harnesses/{name}/conformance` | operator | Runs the canned conformance cases against a harness. |
| GET | `/api/harness-runs` | – | Harness runs: latency, tool calls, summary. Filter with `?incident_id=`. |
| GET | `/api/contract` | – | JSON schemas of the harness contract v1: envelope, result, events and tool results. |
| GET | `/api/tools` | – | The 10 read-only tools and their input schemas. |
| POST | `/api/tools/{tool}` | tool token | Calls one tool. The body holds its parameters. |
| POST | `/mcp` | tool token | The same tools over MCP (JSON-RPC over HTTP): `initialize`, `tools/list`, `tools/call`. |

## Settings and users

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/settings` | – | Operator settings: model provider, autonomy level, two-person approval, lab mode and the harnesses run on incident open. The API key and the alert webhook address are never returned. |
| PUT | `/api/settings` | admin | Saves settings. Body: the object from `GET`. |
| POST | `/api/settings/test-model` | admin | Sends one prompt to the configured model and reports whether it answered. |
| POST | `/api/settings/test-alert` | admin | Sends one test message to the saved Slack or Teams webhook and reports its answer. 409 while alerts are off. |
| GET | `/api/users` | admin | Users and roles. |
| POST | `/api/users` | admin | Creates a user. Body: `{"name", "role", "partner_id"}`. The token is returned **once**. |

## Show wall

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/api/show/storylines` | – | The scripted storylines for the show wall. |
| POST | `/api/show/start/{name}` | operator | Starts a storyline. It sets the storyline's autonomy level, injects one fault, then only waits, and finally restores your settings. |
| POST | `/api/show/presence` | operator | `{wall, input}`: a show wall's heartbeat, and operator input. Attract mode (`attract_idle_min` in the settings, 0 is off) needs the first and stops on the second. |
| GET | `/api/show/state` | – | Stage, narration and events of the current storyline. The same state is in `show` on the live feed. |

## TM Forum Open APIs

For OSS/BSS integrations that speak TMF. TMF639, TMF642, TMF621 and TMF652 v4, backed by the same data, following the TMF630 REST guidelines. Live conformance checks: **Settings → TM Forum**.

Every list endpoint supports `?fields=a,b` (attribute selection; `id`, `href`, `@type` always returned), `?offset=&limit=` (paging, with `X-Total-Count` and `X-Result-Count` headers and 206 for a partial page) and attribute filtering `?name=value` (dotted paths such as `resourceSpecification.id=gnb`; commas mean OR). Errors under `/tmf-api` use the TMF630 body `{code, reason, message, status}`.

| Method | Path | Role | Use it for |
|---|---|---|---|
| GET | `/tmf-api` | – | The TMF APIs exposed, with versions and base URLs. |
| GET | `/tmf-api/resourceInventoryManagement/v4/resource` | – | TMF639: the topology as resources. Filter with `?category=gnb` or `?resourceStatus=alarm`. |
| GET | `/tmf-api/resourceInventoryManagement/v4/resource/{id}` | – | TMF639: one resource. |
| GET | `/tmf-api/alarmManagement/v4/alarm` | – | TMF642: incident symptoms as alarms. Filter with `?state=raised` or `?state=cleared`. |
| GET | `/tmf-api/alarmManagement/v4/alarm/{id}` | – | TMF642: one alarm. |
| PATCH | `/tmf-api/alarmManagement/v4/alarm/{id}` | operator | TMF642: acknowledges an alarm, `{"ackState": "acknowledged", "ackUserId": "…", "ackSystemId": "…"}`, or takes it back with `unacknowledged`. |
| POST | `/tmf-api/alarmManagement/v4/ackAlarms` | operator | TMF642: acknowledges every alarm that fits `alarmPattern`. See [Acknowledging and clearing](#acknowledging-and-clearing). |
| POST | `/tmf-api/alarmManagement/v4/clearAlarms` | operator | TMF642: clears every alarm that fits `alarmPattern`. |
| GET | `/tmf-api/alarmManagement/v4/hub` | operator | TMF642: registered event listeners, each with its latest 20 deliveries. |
| POST | `/tmf-api/alarmManagement/v4/hub` | operator | TMF642: registers a listener, `{"callback": "http://…", "query": "state=raised"}`. See [Alarm events](#alarm-events). |
| DELETE | `/tmf-api/alarmManagement/v4/hub/{id}` | operator | TMF642: removes a listener. |
| GET | `/tmf-api/troubleTicket/v4/troubleTicket` | – | TMF621: one ticket per incident. Filter with `?status=inProgress`. See [Trouble tickets](#trouble-tickets). |
| GET | `/tmf-api/troubleTicket/v4/troubleTicket/{id}` | – | TMF621: one ticket. Its id is the incident id. |
| PATCH | `/tmf-api/troubleTicket/v4/troubleTicket/{id}` | operator | TMF621: adds a note, `{"note": [{"text": "…", "author": "…"}]}`. |
| GET | `/tmf-api/resourceOrderManagement/v4/resourceOrder` | – | TMF652: network builds as resource orders. |
| GET | `/tmf-api/resourceOrderManagement/v4/resourceOrder/{id}` | – | TMF652: one order, including one still in progress. |
| POST | `/tmf-api/resourceOrderManagement/v4/resourceOrder` | operator | TMF652: deploys a topology. `orderItem[0].resource.resourceCharacteristic` must hold `{"name": "spec", "value": <spec>}`. |

### Acknowledging and clearing

`alarmPattern` is a list. An alarm fits when it has every attribute of at least one entry, so `[{"id": "…"}]` names one alarm and `[{"state": "raised", "alarmedObject": {"id": "cran-1-upf"}}]` takes all raised alarms on one UPF. An empty entry is refused, because it would fit every alarm. The answer lists the alarms in `ackedAlarm` or `clearedAlarm`; the task itself is not kept.

`ackUserId` / `clearUserId` default to whoever signed in, and the console sets the times. The incident timeline records each change, including who signed in when the request names somebody else. `ackTime` on an alarm is our addition to TMF642.

Neither one changes an incident. A cleared alarm stays cleared while its symptom goes on, but the incident stays open until telemetry shows the symptom is gone. If the symptom stops and comes back, the alarm is raised again and unacknowledged.

### Alarm events

Each listener gets an HTTP POST of `{eventId, eventTime, eventType, correlationId, domain, title, event: {alarm}}` at its callback URL. `alarm` is the TMF642 alarm and `correlationId` is the incident id.

| `eventType` | Sent when |
|---|---|
| `AlarmCreateEvent` | Telemetry raises a new symptom. |
| `AlarmStateChangeEvent` | The symptom stops, a person clears the alarm, or a cleared symptom comes back while its incident is still open. |
| `AlarmAttributeValueChangeEvent` | The alarm is acknowledged or unacknowledged. A change of `specificProblem` text alone sends nothing. |

`query` filters on alarm attributes as list endpoints do, also takes `eventType=…`, and an empty query means every event. With `state=raised` a listener is not told when alarms clear. Any 2xx answer counts as delivered. Anything else is tried five times, waiting 1, 2, 4 and 8 seconds in between. Redirects are not followed. Listeners survive a console restart, but events still waiting to be sent do not.

### Trouble tickets

| Ticket `status` | Incident |
|---|---|
| `acknowledged` | Open, not investigated yet. TMF621 has no `open` status. |
| `inProgress` | Open, and a harness has started investigating. |
| `resolved` | Telemetry shows every symptom is gone. |
| `closed` | A person closed it in the console. |

`relatedEntity` links the affected resource and every alarm. `note` holds the main steps from the incident timeline: diagnosis, proposals, approvals, fixes and people's notes. `severity` is `Critical` when a whole site or the core is affected, `Minor` when only latency is, and `Major` otherwise.

A `PATCH` can only add notes. Notes that carry an `id` are taken as already there and skipped. Tickets cannot be created, deleted or given a status here, because they follow incidents, and only telemetry opens those.

## Common recipes

**Break something and watch it heal (L3):**

```bash
curl -s -X POST $B/api/lab/inject -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"fault": "n6-route-lost", "target": "cran-1-upf"}'
curl -s $B/api/incidents                       # an incident opens within about 10 s
curl -s $B/api/incidents/<id>                  # timeline: tools, finding, proposal
curl -s -X POST $B/api/proposals/<proposal>/approve -H "Authorization: Bearer $TOKEN"
```

**Score a harness over a chaos run:**

```bash
curl -s -X POST $B/api/lab/chaos -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"seed": 7, "duration_s": 900}'
# ... later
curl -s -X POST $B/api/lab/runs/<run>/end -H "Authorization: Bearer $TOKEN"
curl -s "$B/api/lab/runs/<run>/report?format=markdown"
```

**Let every fix run on its own (L4), then stop everything:**

```bash
curl -s -X POST $B/api/policy -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"level": 4}'
curl -s -X POST $B/api/policy -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"kill_switch": true}'
```
