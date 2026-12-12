# 5G Service Assurance

**Plan and status:** see [plan-v3.md](plan-v3.md) for the consolidated roadmap, milestone status, review findings and the detailed execution plan.

A live Open5GS standalone lab with three UERANSIM subscribers, a shared gNodeB, an edge application, and a browser console. The console starts a read-only Deep Agents investigation after three consecutive failed probe rounds by default. A separate executor applies one fixed N6 route repair when the operator approves it and live preconditions match.

## Milestone 0 structure

The live lab controller is in `anl4/network/lab.py`. `labctl.py` remains the CLI entry point. The in-process harness contract lives in `anl4/harness/contract`, and `anl4/harness/runner.py` supplies a read-only tool client to `anl4/harness/adapters/deepagents`. The console runs investigations through that runner. `diagnose.py` remains a standalone CLI entry point. The adapter imports the contract and its own model settings; it has no import of the network controller or Docker access. This is the v0 in-process seam; the remote/MCP v1 contract in `plan-v2.md` is Milestone 4.

`anl4/faults/catalog.py` is the single list of the four real fixtures, their display names, and descriptions. The console serves it at `/api/faults`; both browser views populate their scenario selector from that endpoint.

## Milestone 1 desired inventory

`anl4/domain` defines typed regions, core/C-RAN/cell sites, gNodeBs, cells, network functions, data networks, edge apps, links, subscribers, UEs, and the later intent, slice, maintenance, ticket, runbook and identity entities. The inventory is desired state only. Its `deployment.status` remains `planned`; the live Compose lab continues to run independently until the Milestone 2 orchestrator exists.

The scenario generator reads `scenarios/dev-small.yaml` or `scenarios/server-national.yaml` and writes a portable inventory YAML file. The national profile deterministically generates 100 C-RAN sites, 1,005 gNodeBs and cells, 10,000 UEs and subscribers, and 1,360 nonoverlapping core, N3, N6, fronthaul and UE-pool subnets with seed 42. These are planned records, not a measured host capacity or running containers.

```sh
uv run python -m anl4.domain.scenario dev-small
uv run python -m anl4.domain.scenario server-national --output national-inventory.yaml
```

The bundled `anl4/domain/us_metros_2024.csv` joins the [2024 Census CBSA Gazetteer coordinates](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_cbsa_national.zip) to [2024 Census metropolitan population estimates](https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/metro/totals/cbsa-est2024-alldata.csv) by CBSA code. It contains the 387 metropolitan areas with matching records, ordered by estimated population. Scenario generation works offline from this bundled file.

The loopback console now serves a revisioned SQLite inventory API:

| Route | Purpose |
| --- | --- |
| `GET /api/inventory/summary`, `/api/inventory?kind=gnb&limit=100&offset=0` | Counts and paginated entities. |
| `GET /api/inventory/{id}`, `/api/inventory/address-plan`, `/api/inventory/changes` | One entity, assigned subnets, and revision history. |
| `GET /api/inventory/scenarios`, `POST /api/inventory/scenarios/{name}/preview` | Discover and preview a generated scenario without saving it. |
| `POST /api/inventory/scenarios/{name}/load` | Replace desired inventory with a scenario. |
| `GET /api/inventory/export`, `POST /api/inventory/import` | Export and import full inventory YAML. |
| `POST /api/inventory`, `PUT /api/inventory/{id}`, `DELETE /api/inventory/{id}` | Create, update, and delete an entity. |
| `POST /api/inventory/bulk` | Apply up to 2,000 edits with one revision and one final graph validation. |

Writes require `X-ANL4-Console: 1` and `If-Match: "<revision>"`; read the current revision from `/api/inventory/summary` or the `ETag` response header. A stale revision returns 409. Edits validate relationships and retain existing subnet assignments. The SQLite file is `.inventory.sqlite3` in the repo root and is ignored by Git. Inventory writes do not operate Docker.

`dev-small` describes the running Compose core, one gNodeB, three UEs, the `10.203.x` networks, and the `10.45.0.0/16` UE pool. Deployment observations live in a separate SQLite table and are omitted from inventory YAML exports. Plain inventory writes reject managed elements; use the deployment expansion API for those. Remove managed expansions before loading or importing a different inventory.

## Run the lab

Use Docker Engine with Compose, Linux SCTP and TUN support, Python 3.12, and Ollama. On Windows, use Docker Desktop’s Linux engine. The Compose stack uses private networks and publishes no lab service ports. Subscriber credentials are public synthetic test values. The subscriber database persists across ordinary Compose restarts.

```sh
docker compose up -d
docker compose exec -T probe python /lab/probe.py
python labctl.py status
```

Repeat the tunnel probe after the subscriber has registered and established its session. Services `probe`, `probe2`, and `probe3` each run in their corresponding subscriber’s network namespace. A healthy result includes `"interface": "uesimtun0"`, a source IP in the `10.45.0.0/16` subscriber pool, and `"http_status": 200`.

### Expand the live RAN (Milestone 2)

Start the Compose lab and console first. The reconciler adds labeled Docker resources to the running lab: one fronthaul network per C-RAN, one container per managed gNodeB, a UERANSIM process for each block of up to 100 consecutive synthetic UEs, and a probe fleet beside each UE process. It provisions subscriber records in Open5GS before starting UEs. The existing three subscriber Compose lab keeps running. Managed resources are recreated from the SQLite desired inventory when the console restarts.

For the laptop acceptance run, stop the console, then run `uv run python -m deploy.laptop_demo --apply` and restart the console. This creates two managed gNodeBs with three UEs each: **nine real UEs across three gNodeBs** including the Compose baseline. Use `--ues 6` through `--ues 10` to change the total; pass the same total to `uv run python -m deploy.acceptance --ues 10` after the console starts. The acceptance check verifies UE HTTP paths, AMF registrations, and the N6 route. The profile command replaces the current managed expansions, so export desired inventory first if you need to keep a custom layout. On this laptop, managed fronthaul uses `10.96.0.0/11`; its Docker default bridge continues to use `172.17.0.0/16`.

Read the current revision, then add a gNodeB and 20 UEs:

```sh
curl -s http://127.0.0.1:8184/api/inventory/summary
curl -X POST http://127.0.0.1:8184/api/deployments/expansions \
  -H 'Content-Type: application/json' -H 'X-ANL4-Console: 1' -H 'If-Match: "0"' \
  -d '{"gnb_id":"gnb-demo-1","ue_count":20}'
curl -s http://127.0.0.1:8184/api/deployments
curl -s 'http://127.0.0.1:8184/api/deployments/telemetry?history=5'
```

Use the revision returned by `/api/inventory/summary` in `If-Match`; the value above is illustrative. The add request returns a queued job. Poll `/api/deployments` until its job is `ready`; `actual.healthy_ues` then counts real HTTP 200 probes over UE tunnels. Telemetry samples every 10 seconds from the AMF, SMF and UPF Prometheus endpoints, UERANSIM `nr-cli`, probe fleet logs, Docker network state, and the N6 route. `/api/deployments/telemetry?history=120` returns up to 20 minutes of samples. A manual `POST /api/deployments/reconcile` is idempotent after a successful deployment.

The telemetry bus also exposes typed events at `/api/telemetry/events?limit=100` and persists Parquet batches under `.anl4-runtime/telemetry/`. The Parquet `ts` column is UTC.

Remove the expansion with the current revision:

```sh
curl -X DELETE http://127.0.0.1:8184/api/deployments/expansions/gnb-demo-1 \
  -H 'X-ANL4-Console: 1' -H 'If-Match: "1"'
```

The delete job removes only labeled resources that are no longer needed and the provisioned dynamic subscribers. The dev-small driver currently uses the existing Compose Open5GS core and N6 services. It rejects managed AMF, SMF and UPF entries rather than reporting them as deployed. Telemetry includes NF logs, Docker events and container resource readings; `/api/incidents/managed` shows incidents raised from managed UE probe failures. The managed flow panel in the operator console can stop or restore a managed gNodeB, and the expo view shows its UE impact. The original three-UE incident monitor still covers the Compose subscribers.

The dedicated Linux VM profile reserves **all of `172.17.0.0/16` for managed fronthaul**, divided into `/24` networks per C-RAN. Move Docker's default bridge and automatic pools outside that range before deploying. Run `uv run python deploy/check_host.py` on the VM. [VM networking and a possible second VM](deploy/NETWORKING.md) describe the Swarm overlay and macvlan acceptance checks. The current orchestrator is single-host; cross-host placement is a planned implementation gate, not an assumed feature.

## Deploy the managed lab from a scenario and profile

`profiles/` describes where the network runs (hosts, network driver, address pools, rollout). `scenarios/dev-managed.yaml` describes a one-region lab with two C-RANs, three gNodeBs and eight UEs. The one-host `laptop` profile runs on the local Docker Engine:

```sh
python -m anl4 plan --scenario dev-managed --profile laptop
python -m anl4 up --scenario dev-managed --profile laptop --yes
python -m anl4 status
python -m anl4 down
```

`plan` prints the pods, host budgets and the derived deployer design without touching Docker. `up` deploys the inventory-derived core, UPFs, gNodeBs, UE blocks and probes into the `anl4-inventory` stack and prints the live probe baseline; it leaves the legacy `anl4-managed-core` stack alone. `status` samples the saved design and `down` removes the stack. `check` verifies each profile host's Docker endpoint and CPU/memory budget.

Live changes edit the saved inventory, re-place it and reconcile the same stack:

```sh
python -m anl4 add-gnb --name demo-1 --cran cran-west --ues 2
python -m anl4 add-ues --gnb gnb-demo-1 --count 1
python -m anl4 remove-gnb --gnb gnb-demo-1
```

New UEs use the gNodeB's reserved IMSI range, so a block stays contiguous. Removing a gNodeB also removes its UE/subscriber records. `up` and `plan` accept `--ues 6` through `--ues 10` for the managed scenario.

When a saved managed deployment exists, the console's managed RAN panel reads `/api/managed/status` and sends **TMF652 orders** to `/api/managed/orders`; add gNodeB, append UEs and remove gNodeB all use the order path, and the panel shows the latest order state. Without a saved managed deployment it falls back to the legacy expansion panel.

The current deployer targets **one Docker Engine**. `laptop-overlay` and `laptop-2vm` plan correctly (placement, drivers and addresses) but `up` refuses them until the driver-based multi-host reconciler lands. The two-VM rehearsal setup is in [`deploy/hyperv/`](deploy/hyperv/).

## TM Forum tier-1 APIs

The console exposes the tier-1 TM Forum APIs under `/tmf-api/...`:

| API | Path |
| --- | --- |
| TMF639 resource inventory | `/tmf-api/resourceInventoryManagement/v4/resource` |
| TMF642 alarms | `/tmf-api/alarmManagement/v4/alarm` |
| TMF656 service problems | `/tmf-api/serviceProblemManagement/v4/serviceProblem` |
| TMF652 resource orders | `/tmf-api/resourceOrderManagement/v4/resourceOrder` |
| TMF688 event hub | `/tmf-api/eventManagement/v4/hub` |
| TMF634 catalog / TMF673 addresses / TMF675 sites | `/tmf-api/resourceCatalogManagement/v4`, `/tmf-api/geographicAddressManagement/v4`, `/tmf-api/geographicSiteManagement/v4` |

List endpoints implement TMF630 (`offset`, `limit`, `fields`, `filter`, `sort`, `X-Total-Count`, `Content-Range`). TMF652 orders drive the same change service as `anl4 add-gnb`/`remove-gnb`; `ANL4_TMF_STACK` and `ANL4_TMF_PROFILE` select the managed deployment (defaults `anl4-inventory` and `laptop`). The console wraps the same orders at `/api/managed/orders`. `PATCH /resource/{id}` updates `administrativeState` (locked/unlocked/shutdown), and `PATCH /alarm/{id}` sets `ackState`. Orders process in the background — poll the order or register a TMF688 callback:

```sh
curl -s 'http://127.0.0.1:8184/tmf-api/resourceInventoryManagement/v4/resource?limit=5'
curl -X POST http://127.0.0.1:8184/tmf-api/resourceOrderManagement/v4/resourceOrder \
  -H 'Content-Type: application/json' \
  -d '{"orderItem":[{"action":"add","resource":{"resourceType":"GNodeB","name":"tmf-1",
       "resourceCharacteristic":[{"name":"cran","value":"cran-west"},{"name":"ueCount","value":2}]}}]}'
```

Orders and hub registrations persist in `.anl4-runtime/tmf/<stack>.json`; an order interrupted by a console restart is marked failed on load. Pinned versions and scope are in [`anl4/tmf/VERSIONS.md`](anl4/tmf/VERSIONS.md).

**Conformance-lite.** The CTK is still not available offline, so `anl4.tmf.conformance` checks the facade against the published v4 Swagger documents instead:

```sh
python -m anl4.tmf.conformance --url http://127.0.0.1:8184
```

It downloads the public schemas once into `.anl4-runtime/tmf-specs` (or `--offline`), then checks operation coverage, model fields and live payloads for unknown fields, required fields, scalar types and enums. The last live run on an active incident: **28 pass, 2 gap, 0 fail**. The two gaps are honest: the facade does not create or delete resources (`POST /resource`, `DELETE /resource/{id}`). Resource `PATCH` (administrative state) and alarm `PATCH` (ack state) are implemented. The run also proves that `Cell` and `UPF` resources are present, schema-valid and carry a `containedBy` relationship. Cells and UPFs are not orderable over TMF652 in the laptop profile (one UPF per site, one cell per gNodeB); such an order returns 422 with that reason.

Results: `.anl4-runtime/tmf-conformance.json` and `.md`.

## Assurance and autonomy

`/api/assurance` exposes incidents, proposals, approvals, autonomy and audit. A proposal re-checks live preconditions, applies the action, verifies the result and rolls back on failure. At **L3** a named operator must approve; at **L4** a certified action runs automatically; the kill switch returns to L3 immediately. A **two-person rule** (`two_person` on `PUT /api/assurance/autonomy`) requires two distinct approvers: the first approval leaves the proposal awaiting, a repeat from the same operator returns 409, and the second distinct approver executes it. The console exposes the toggle and uses the signed-in user as the approver. Failed verification rolls back and escalates. Supported actions today: `restart_gnb` (certified), `restore_route` (certified; verifies the N6 route and edge reachability and rolls back when the edge is unreachable) and `restart_nf` (approval only).

The assurance core also includes a seeded chaos scheduler with a hidden answer key, a symptom correlator that groups by the lowest common inventory dependency, a multi-incident store and answer-key scoring. The operator console has an assurance panel showing incidents with scorecards (detect, RCA, expected action, MTTR), proposals with approve/decline, the autonomy level and the kill switch. **Fault injection is on demand**: the **Inject fault** button in the header opens a drawer from any view (or click a gNodeB in Topology/Services to preselect it). Pick one of the 22 mechanisms for that target class, choose a target, and either clear it yourself or after a TTL. Active faults are listed with a Clear button each and Clear all; the map, Topology and Services turn the target red immediately, and the incident closes and scores when cleared. The API is `POST /api/assurance/injections` and `DELETE /api/assurance/injections[/{id}]`; `GET /api/assurance/faults` lists the catalog. Random/stress chaos remains available through `POST /api/assurance/chaos/start` with optional `targets` and `once`. With `ANL4_ASSURANCE_SYMPTOMS=1`, probe failures are fed into the correlator and probe incidents close after two healthy samples. The Milestone 4 exit criteria can be re-run against a running console and an 8/8 lab with `python deploy/m4_acceptance.py --url http://127.0.0.1:8184`.

## Post-incident reports and runbook memory

Every incident can be turned into a signed report:

```sh
curl -X POST http://127.0.0.1:8184/api/assurance/incidents/<id>/report \
  -H 'Content-Type: application/json' -H 'X-ANL4-Console: 1' -d '{"user":"nadia.ops"}'
curl http://127.0.0.1:8184/api/reports/<id>.md
```

A report carries the timeline, symptoms, root cause and fault class, the actions with their approval, the scorecard, the matching runbook, recommendations, and a SHA-256 digest over the canonical payload plus the signer. Signing a correct incident **learns a runbook** for that fault/action pair (`/api/runbooks`, `.anl4-runtime/runbooks/<stack>.json`); a repeat incident reinforces it (`uses`). Failed incidents are not learned. The show app ends every storyline on the signed report.

| Route | Purpose |
| --- | --- |
| `GET /api/assurance/incidents/{id}/report` | Unsigned preview |
| `POST /api/assurance/incidents/{id}/report` | Sign, save and learn |
| `GET /api/reports`, `/api/reports/{id}`, `/api/reports/{id}.md` | Saved reports |
| `GET /api/runbooks[?fault=...]`, `POST /api/runbooks` | Curated and learned runbooks |

## Harness contract v1 and tool gateway

The console serves the plug-and-play harness contract and a read-only tool gateway:

| Route | Purpose |
| --- | --- |
| `GET /api/harness/contract` | JSON Schemas for `IncidentEnvelope`, `HarnessResult`, `HarnessEvent`, `ToolResult` and `ToolSpec` |
| `GET /api/harness/adapters` | Available harnesses (`rules` today) |
| `POST /api/harness/conformance/{name}` | Run the conformance kit |
| `POST /api/harness/incidents/{id}/token` | Issue a per-incident, scoped, expiring tool token |
| `POST /api/tools/{tool}` | HTTP tool call with `Authorization: Bearer <token>` |
| `POST /mcp` | MCP JSON-RPC `initialize`, `tools/list`, `tools/call` |
| `GET/POST /api/harnesses`, `DELETE /api/harnesses/{name}` | Harness registry (built-in `rules`/`deepagents`, registered remote harnesses) |
| `POST /api/harness/replay` | A/B replay: run selected harnesses on one incident and compare |
| `POST /api/auth/users`, `GET /api/auth/whoami` | Issue a one-time bearer token for an admin, operator or partner |
| `GET /api/partner/harnesses`, `/api/partner/runs`, `POST /api/partner/replay` | Partner portal surface (own harnesses and runs only) |

Tools are `list_resources`, `get_resource`, `get_incident` and `check_probe`. Every call is scope- and budget-checked, expires with the token, and returns one `ToolResult` envelope — `ok`, `not_found`, `unavailable`, `timeout`, `out_of_scope` or `budget_exhausted`. The deterministic `rules` adapter passes the conformance kit (gNodeB fault, route loss, ambiguous evidence); `deepagents` passes through the same kit with its rules fallback; a registered remote harness is validated through the same contract. The operator console has a harness registry and A/B replay panel, and `/partner.html` is the partner portal. The primary live incident investigation still uses the v0 Deep Agents path; switching it to the registry picker is the remaining integration.

## Arena console (React + US map)

The React/Vite console is served at `/app/` from the committed `frontend/dist`, and `/` redirects there. Rebuild it with:

```sh
cd frontend
npm install
npm run build
```

The default **Topology** tab shows the managed network end to end: the 5G core with its network functions, each C-RAN with its UPF and edge app, every gNodeB with live probe counts, and every UE as a chip with its IMSI tail and tunnel address. Faulted gNodeBs and their UEs turn red as the probes fail. Display names follow the Dallas-area coordinates (Farmers Branch, Addison, Irving, Las Colinas); the stable IDs (`cran-west`, `gnb-west-1`, …) are unchanged.

The **Services** tab is the animated flow: one lane per site with its gNodeBs and UEs, N3 to the UPF, N6 to the edge app and the HTTP probe, with packets moving along each user-plane path. A fault turns the lane red and the control-plane strip (N2/N4 to AMF and SMF) stays independent.

Tabs are Topology, Services, US map, Incidents, Deployments, Harnesses, Inventory and Configuration. **Deployments** lists the managed stack with a UE table per gNodeB. **Inventory** includes UEs and UE blocks, human-readable kinds and parent links. The **US map** is street level for the managed lab: each gNodeB is a labelled green dot and every UE a blue dot at its inventory coordinate, with click popups (IMSI, tunnel, state); national feeds fall back to C-RAN markers. The Configuration tab embeds `/config.html?embed=1` (agent settings, lab profiles, fault library) without its own toolbar; those panels can be ported natively later. The legacy `/expo.html` redirects to the recorded show at `/show`, and `/index.html` to `/app/`, so there is one console instance. The header follows `/ws/live` counts and prefers the managed probe count.

**Data:** `/api/ues` reads the saved managed deployment when one exists (falling back to the legacy Compose inventory otherwise), and `/api/map` carries `ue`/`ue_block` entities plus per-gNodeB health from the managed sample, so the console no longer depends on the removed Compose lab.

`frontend/scripts/ui-review.mjs` captures every tab and reports console errors and horizontal overflow; `show-shot.mjs` captures a page and measures FPS.

**Roles:** use **Sign in** with a bearer token created through `/api/auth/users`. Operator and admin sessions can write; viewer and partner sessions are read-only. Without a token the page uses the local operator console header. Write endpoints accept the local console or an operator/admin token (`operator_write`), and user creation requires local or admin access (`admin_write`).

**Basemap:** the map uses online Esri raster tiles (keyless) with three choices in the toolbar — **Streets**, **Dark** and **Satellite** — persisted in `localStorage`. Attribution is shown on the map. Without network access the bundled `us-atlas` state outlines remain underneath as an offline fallback. `VITE_BASEMAP_TILES`, `VITE_BASEMAP_STYLE_URL` and `VITE_PMTILES_URL` still override the default tiles at build time.

The scenario spreads the managed lab over a few kilometres around Dallas (C-RANs, gNodeBs and UEs each have their own coordinate), so the street map shows a real topology instead of one stacked point.

**Measured:** 122.6 fps in headless Edge at 1920×1080 with the national feed (100 C-RANs, 1,008 gNodeBs, 3,430 links) under software WebGL. Target hardware should be at least as fast. The classic console remains at `/`.

## Expo show app

A wall-sized show runs at `/show` and its control desk at `/show/director`. The show page only reads `/api/show/state`; the director posts commands, so one laptop can drive a 4K wall.

**Storylines** (`GET /api/show/storylines`):

| Id | Story | Duration |
|---|---|---|
| `golden-path` | A gNodeB drops, probes notice, a harness proposes, the operator approves, the cell heals, the answer key scores it. | ~37 s |
| `l3-vs-l4` | The same fault twice: L3 waits for a named approval, L4 auto-executes the certified action; human touches and MTTR differ. | ~42 s |
| `harness-race` | `rules` and `deepagents` investigate one incident; status, action and latency are compared, then the operator applies the fix. | ~48 s |
| `storm` | Three gNodeBs fail across two C-RANs; the correlator finds `core-lab` as the shared dependency and reports one incident, not three. | ~43 s |

Every step performs a real action: inject a managed fault, set autonomy, propose, approve, run the A/B replay, clear and score. The director can **Skip** a dwell, **Stop** (which clears the fault), set a replay speed and enable an attract **loop** that restarts the scene.

**Recording and replay:** each live run is saved under `.anl4-runtime/show/<run_id>.json`; every event carries the step, narration, lab counts, incidents, proposals and scorecards, so replay reproduces the wall frame for frame. Replay needs the console but **not Docker, the lab or a model**, which is the offline fallback. Switching from a live scene to a replay stops the scene and clears its fault.

**Wall:** SVG topology (C-RAN → gNodeB fan → 5G core) with live per-gNodeB health, fault halos, the step rail, incident/proposal/race/scorecard cards and a narration ticker. Measured **165 fps at 3840×2160** in headless Edge, no console errors; the 4K layout scales the rail and wraps step details.

**Hot standby:** run a second console against the same `.anl4-runtime` (see `deploy/show.ps1`) and point the wall at its port; `GET /api/show/health` reports the service state. The 8-hour loop is implemented (`loop: true` on start) but has not been soak-tested for 8 hours.

## Start the browser console

Ensure Ollama is running and `qwen3.5:9b` is available. To use another model or a different local Ollama address, set `ANL4_MODEL` or `ANL4_OLLAMA_URL` before launching the console.

```sh
uv venv --python 3.12
uv pip install -r requirements.txt
uv run python -m uvicorn console:app --host 127.0.0.1 --port 8184
```

Open [the local console](http://127.0.0.1:8184). For remote viewing on a Linux VM, keep the console bound to loopback and forward port 8184 over SSH from the viewing computer. Run Docker, Ollama, and the console on that VM.

Configuration lives on [`/config.html`](http://127.0.0.1:8184/config.html): agent model settings, lab profiles and the fault scenario library. The operator console keeps the live fleet, managed RAN, topology and incident views.

### Serve the console on a trusted LAN

The default launch accepts connections from this machine. For LAN use, set the laptop's Wi-Fi IPv4 address and its private subnet, then start Uvicorn with proxy headers disabled. PowerShell example:

```powershell
$env:ANL4_LAN_ADDRESS = "192.168.1.89"
$env:ANL4_LAN_SUBNET = "192.168.1.0/24"
uv run python -m uvicorn console:app --host 0.0.0.0 --port 8184 --no-proxy-headers
```

Open `http://192.168.1.89:8184/` from a device on that subnet. Replace both values if the laptop's network changes. HTTP and WebSocket clients are restricted to the configured subnet and loopback. LAN clients within that subnet can use the operator controls. This mode uses plain HTTP and is intended for a trusted LAN. If another device cannot connect, check Windows inbound TCP rules for port 8184 and the Wi-Fi access point's client isolation.

### Lab profiles

In **Lab profiles**, choose a template and enter a new name to **Save as**. Edit the C-RAN and UE counts, then **Save version**. Changing the name with **Save version** renames the profile and keeps its history. Use **Use running network** to copy the current inventory into the selected draft. Save it as a new version or select **Discard edits**.

**Preview deployment** compares a saved version with the current desired inventory. Review the changes and choose **Apply to laptop** to submit them. If the profile or inventory changes after the preview, preview it again. The current shared core supports only its existing C-RAN, UPF count, and Compose subscribers. Larger designs can be saved and exchanged as YAML, and the preview reports which settings prevent deployment.

Run `uv run python -m anl4 up --lab-profile profile.yaml --plan-only` against the running console to preview the same YAML bundle from the CLI. Omit `--plan-only` to submit it after reviewing and confirming the preview.

### Managed core fault scenarios

Open **Fault scenarios** in the operator console and select **Deploy managed lab**. This starts a separate Docker stack from `scenarios/deployments/managed-laptop.yaml`. It has its own Open5GS control plane and MongoDB, two UPFs with separate N3 and N6 paths, three gNodeBs, and eight UEs. The SMF selects the UPF using the gNodeB's TAC. The SMF assigns addresses from a shared UE pool and each site routes responses through its own UPF. The original Compose lab runs alongside it.

When all eight probes pass, choose **West C-RAN fibre cut and UPF outage**, set **C-RAN scope** to `cran-west`, enter seed `42`, and select **Run scenario**. The timeline shows the Docker fronthaul disconnect, UPF stop, independent probe detections, fault clearance, and restored UE probes. The score compares observed and expected affected cells and verifies recovery. It measures service impact, not model root cause accuracy.

The YAML library in `scenarios/faults/` includes 35 scenarios built from 22 mechanisms. `managed-laptop.yaml` holds the 20 impact scenarios built from the seven original mechanisms (fibre, UPF, gNodeB, edge, N3, N6 and return-route faults). `protocol-and-capacity.yaml` adds 15 single-mechanism scenarios in five groups:

| Group | Mechanisms |
| --- | --- |
| Transport | `n2-sctp-loss`, `n4-pfcp-loss`, `n3-mtu-mismatch`, `n3-reorder-duplicate`, `n3-reorder` |
| Core control plane | `nrf-down`, `udr-down`, `ausf-down`, `pcf-down` |
| Subscriber data | `subscriber-deprovisioned`, `wrong-subscriber-key` |
| RAN | `tac-not-served` |
| Capacity and load | `upf-cpu-starved`, `ue-pool-exhausted`, `registration-storm` |

The protocol and capacity scenarios set `expected: protocol-or-resource-signal` and `scoring: evidence-and-recovery`: each injects one mechanism, requires the lab to be fully healthy first, records the specific protocol or resource evidence it observed, and still requires all UE probes to recover. They are limited to one fault per scenario so the evidence stays attributable. The console shows the evidence in the run score. Use the scenario editor to save a custom scenario or duplicate a built-in one. Completed runs and their answer keys are saved under `.anl4-runtime/fault-runs/`.

For the live integration suite, set `ANL4_MANAGED_FAULT_TESTS=1` and run `uv run python -m unittest discover -s tests -p test_fault_scenarios.py -v`. The suite deploys the managed lab and runs the scenarios one at a time, including the protocol and capacity set. Keep the console scenario runner idle during the suite. This path runs on a single Docker Engine. Multi-host placement, managed lab profile apply, chaos scheduling, incident correlation and L4 guardrails are separate work.

For a projector, open [Expo view](http://127.0.0.1:8184/expo.html) and select **Full screen**. Its animation reflects live probe state and diagnostic events. Green traces the user plane, blue traces signaling, gold carries tool evidence toward the agent, and red marks the interrupted path. **Pause motion** keeps the live status and timeline updating. The operator console has the settings, TM Forum overlays, and full incident evidence.

```sh
ssh -L 8184:127.0.0.1:8184 user@lab-vm
```

Select a node or link in the topology to inspect its function, configured endpoint, and available lab evidence. The view uses shades of blue for simulated access and the control plane, green for the user plane, and red for faults or service impact. The diagram includes the Linux edge router and the N2, N3, N4, N6, and N11 interfaces.

Switch between **Live**, **ANL3**, and **ANL4** above the map. ANL3 shows the operator-reviewed workflow with detection, diagnosis, approved N6 repair, and verified recovery. ANL4 maps the scenario to a target with service intent, policy-based decisions, automated repair, and escalation. TM Forum assesses AN levels per scenario. [TM Forum Autonomous Networks](https://projects.tmforum.org/missions/autonomous-networks)

## Rehearse the incidents

| Scenario | Expected subscriber impact | Evidence to show |
| --- | --- | --- |
| N6 route outage | 3 of 3 | The edge app is healthy. The UPF route is missing and PDU sessions remain active. |
| DNN mismatch | 1 of 3 | UE-02 requests an unprovisioned DNN. The other two still get HTTP 200. |
| Edge application outage | 3 of 3 | The edge HTTP service is stopped. The N6 route and PDU sessions remain present. |
| gNodeB outage | 3 of 3 | The gNodeB is stopped. The UPF and the edge service can still communicate. |

Start from three healthy subscribers, pick a scenario, and select **Simulate fault**. During the N6 run, wait for **N6 repair preview**. Review the prefix and gateway, then choose **Approve N6 repair** or **Decline**. The executor checks the observed route and live application path again before adding the fixed route. A changed route makes the proposal stale. The console confirms recovery only after two passing probe rounds across all three subscribers and, for an approved repair, verification of the restored next hop.

Use **Reset lab** to restore the lab for the other scenarios or after declining an N6 repair. **Incident scorecard** shows detection, investigation, approval wait, and time to verified recovery when those events are available. **Download brief** exports a Markdown incident summary. **Evidence JSON** exports model attribution, observations, approvals, metrics, and the complete current timeline.

**Incident flow** shows the timestamped handoffs between the operator, lab, subscriber probe, diagnostics, and Deep Agents. Expand an event to see its probe or tool evidence as it arrives. A reset adds separate events for baseline restoration and recovery verified by the subscriber.

## Configure model endpoints

In **Settings**, select a provider, enter a base URL and tool-capable model ID, and use **Test connection** if you want to check it before saving. The test sends a synthetic prompt and reports whether the model returned a tool call. Investigations send the displayed lab evidence to the configured endpoint.

| Provider | Base URL | Authentication |
| --- | --- | --- |
| Ollama | Native server URL, for example `http://127.0.0.1:11434` | The local integration uses Ollama without authentication. |
| OpenRouter | Preset `https://openrouter.ai/api/v1` | Paste a key in Settings or set `OPENROUTER_API_KEY` before launching the server. |
| OpenAI-compatible | API base path, for example `https://api.openai.com/v1` or a loopback server ending in `/v1` | Paste an optional key, or set `ANL4_OPENAI_BASE_URL` and `ANL4_OPENAI_API_KEY` for the same endpoint. Use HTTPS when authenticating to a non-loopback address. |

The console persists the endpoint, model, temperature, and detection threshold locally. Keys pasted in Settings stay in server memory for the configured endpoint. Enter the key again after a server restart or use the corresponding environment variable. Changes apply to the next investigation, and the incident displays the provider and model it started with.

The manual lab CLI supports `python labctl.py n6-outage`, `python labctl.py dnn-mismatch`, `python labctl.py edge-app-down`, `python labctl.py gnb-down`, and `python labctl.py reset`. For a standalone diagnosis using the environment defaults, run `uv run python diagnose.py`.

The console serves the latest incident from memory. Download its evidence before starting a new run or restarting the server. Browser simulation, reset, and repair operate on the same isolated Docker lab as the CLI. The agent’s diagnostic tools are read-only.
