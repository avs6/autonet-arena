> **Superseded by [plan-v4.md](plan-v4.md).** Kept for history only.

# Review log

Running review log, newest first. Entries are read-only unless they say otherwise: no tests are run and no lab resources are changed while reviewing. Reviewed against `plan-v2.md`.
**Consolidated (2026-12-11): see [`plan-v3.md`](plan-v3.md) for the current status, the consolidated findings register and the execution plan. This log remains append-only history.**

## Status review (2026-12-11)

Unit tests are green (18 pass, 1 Docker integration test skipped). The protocol and capacity fault set (15 mechanisms in `anl4/faults/advanced.py` plus `scenarios/faults/protocol-and-capacity.yaml`) is written but has not yet been verified against the Docker lab. The library is now 35 scenarios over 22 mechanisms. README and the plan's milestone status were corrected to match the tree: milestone 2 is partial and single-host, milestone 4 is partial, and milestones 3 and 5–13 have not started.
## Verification update (2026-12-11)
After a fresh managed-lab redeploy reached 8/8 probes, `n3-packet-reordering` passed with out-of-order evidence `[1, 4, 2, 5, 3, 6]` and `subscriber-key-mismatch` completed with 8/8 recovery. All 15 protocol and capacity scenarios now have recorded passing runs; the gated suite still needs one end-to-end pass for the record.

## Phase A review · commits `963339b`, `96db2bd`, `d6ee033` (2026-12-10)

Reviewed against "Instructions for Codex · AutoNet Arena product changes", Phase A (below). Read the code and looked at both pages live at 1920×1080. Read-only: no tests run, nothing added or removed in the lab, so the Phase A exit test (add 2 gNodeBs and watch them appear on both pages) was **not** exercised.

**Summary:** Phase A is mostly done and the pages look much better: the AutoNet Arena name, the green dark theme on both pages, a live UE fleet of all 13 UEs, a WebSocket feed, gNodeBs drawn side by side, bulk add and "add UEs to a gNodeB", and confirmations. Four things need fixing before Phase B: the WebSocket does full work per client every half second (won't scale), managed UE state can be attributed to the wrong IMSI, the UE view is a one-per-row list rather than a grouped grid, and the live-edit API re-adds the `us-dev-small` gate and the 60/2,000 cap that the Milestone 2 rework removes.

### Done

| Phase A item | Status |
| --- | --- |
| 1. Rename | **Done.** Page titles ("AutoNet Arena · Operator console", "· Live show"), headers, FastAPI title, incident report. "AN Level 3 / AN Level 4" in the UI; no "ANL3/ANL4" visible. Internal `X-ANL4-Console` header is fine |
| 2. Theme | **Done.** `theme.css` has the §12.0 tokens exactly; no literal colours outside it; console is dark; user plane is teal; brand green for healthy and primary actions |
| 3. Every UE, dynamically | **Mostly.** `GET /api/ues` with `gnb`, `state`, `q`, pagination; panel shows all 13 UEs (3 Compose + 10 managed) with live counts in the header and a detail dialog; search and filters work. Grouping and layout fall short (below) |
| 4. Self-updating views | **Mostly.** `/ws/live` snapshot + keyed deltas at 2 Hz with reconnect/backoff; UE panel, RAN view and counters subscribe. gNodeBs drawn in parallel including the Compose gNodeB; fronthaul IPs of existing gNodeBs are now preserved when others are removed (good fix). Scalability problem below |
| 5. Confirmations | **Done** with `window.confirm` naming the target and UE count |
| 6. Bulk add | **Done.** "N gNodeBs × M UEs" and "add M UEs to this gNodeB"; edits serialised with a new `deployment_lock` (fixes a race between two edits) |
| Expo controls off the audience screen | Scenario controls are now `hidden` on the expo page (good), but there is no director page yet, so the show can't be driven from a tablet |

### Must fix

1. **WebSocket does full work per client, per tick.** Each connection calls `fleet_snapshot()` every 0.5 s: reads the **whole inventory** from SQLite, rebuilds every UE row, deep-copies everything and diffs it. Two browsers mean twice the work. At national scale (a full inventory read was ~2–3 s in the Milestone 1 measurements) this can't keep 2 Hz even for one client. Fix: one producer task computes the snapshot once per tick and broadcasts deltas to all clients; cache the inventory part by revision (only rebuild when `revision` changes); compute UE state from telemetry deltas.
2. **Probe results can be matched to the wrong UE.** `build_rows` zips a block's IMSIs (sorted) with probe results ordered by `uesimtunN`. UERANSIM numbers tunnels in the order PDU sessions come up, not by IMSI, so if one UE fails to establish a session the rest shift by one, and the wrong UEs show as failed, exactly during a fault. Fix: have the probe fleet record each tunnel's UE (map via `nr-cli <imsi> -e ps-list` or the tunnel's IP from the PDU session) and join on IMSI or IP. Add a test with a missing tunnel.
3. **The live-edit API re-adds the laptop gates.** `_edit_expansions` now refuses any inventory other than `us-dev-small` and enforces 60 gNodeBs / 2,000 UEs. The Milestone 2 rework instructions remove both. Fine as a stop-gap, but don't build more on them; Phase B's apply and the Milestone 2 change service must replace this endpoint, not wrap it.
4. **UE view isn't the grouped tile grid.** The list's aria-label says "grouped by serving gNodeB", but it's one full-width row per UE sorted by gNodeB, with no group headers. A 1080p screen shows about 4 UEs at once in a short scroll box (about 2 on the expo page). Requested: tiles in a grid grouped under gNodeB headers (with per-gNodeB counts), so dozens to hundreds of UEs are visible at once, and the virtual scroll working over grid rows.

### Should fix

5. **Naming of UEs is inconsistent:** "UE-00001" for Compose UEs, "Dynamic UE 100001" for managed ones. Use one scheme (e.g. `UE-<last 6 IMSI digits>` with the gNodeB as context). "Dynamic" is an implementation word, not a product word.
6. **Every C-RAN shows as `cran-live`** and the UE detail shows Host "Unknown" for every UE (`host` is hard-coded `None`). Expected until Milestone 2, but the UI should hide empty fields instead of showing "Unknown" everywhere.
7. **Appending a few UEs at a time creates many containers.** Each append gets new, non-consecutive IMSIs, so each becomes its own UE block container (adding 1 UE ten times = 10 containers + 10 probe containers). Block ids are also positional (`ue-block-<gnb>-<n>`), so ids shift if blocks change. Allocate IMSIs per gNodeB in reserved ranges so appends extend the last block, and key blocks by first IMSI.
8. **gNodeB stack in the RAN view is a small scroll box** showing about 3 of 4 gNodeBs on both pages. Fine for now; at dozens it needs grouping by C-RAN or a compact grid, and the expo must never require scrolling.
9. **`versioned_document()` runs a bare `BEGIN`** to get a consistent read; it works, but end it explicitly (`COMMIT`/`ROLLBACK`) or use SQLAlchemy's `session.begin()` so the intent is clear and no transaction is left open on errors.
10. **WebSocket has no authentication** (only an Origin check, and a missing Origin is accepted). It's read-only and loopback-only today; it must use the login session once login exists.
11. **Native `window.confirm` dialogs** don't follow the theme and can't show detail. Acceptable for Phase A; use a themed dialog in the React console.
12. **Small text remains:** UE tiles at .72–.78 rem, section labels at .65 rem. Fine for the console, too small for the expo wall.

### Tests

Only one new test (`tests/test_ues.py`, row mapping). Add tests for: WebSocket delta (add/remove/upsert, reconnect gets a fresh snapshot), bulk add and append-UEs validation and IMSI allocation, fronthaul IP preservation when a gNodeB is removed, the probe-to-UE mapping with a missing tunnel (item 2), and the edit lock (concurrent edits → one 409).

### Next

Fix items 1–4, then start Phase B (lab profiles). Item 3 and Phase B's `apply` should be built on the Milestone 2 change service; if Milestone 2 isn't started yet, Phase B's backend (store, versions, import/export, plan) can proceed and `apply` should refuse clearly for anything the current driver can't do.

## Instructions for Codex · AutoNet Arena product changes

**Read first:** `plan-v2.md` §12.0 (name, theme, live rendering), §12.4 (lab profiles), §7 (additional faults and fault scenarios), §16 (productization). The UI review below explains what is wrong with the current pages. Same ground rules as the Milestone 2 instructions further down (don't change plan scope, small commits, no push, no hard-coded topology).

The work is in three phases so the visible improvements don't wait for the full rebuild.

### Phase A · now, on the current pages (independent of Milestone 2)

1. **Rename to AutoNet Arena** everywhere a user can see it: `<title>`, headers, logo text, expo page, console, settings, API title in FastAPI (`title="AutoNet Arena"`), exported incident reports. Remove "ANL4"/"ANL3" from the UI; autonomy labels become "AN Level 3" / "AN Level 4". Keep the Python package name `anl4`.
2. **One theme for both pages:** create `web/theme.css` tokens exactly as in plan §12.0 (`--arena-green: #76B900`, etc.) and make `console.css`, `expo.css`, `deployments.css`, `incident-extras.css` use only tokens; no literal colours outside `theme.css`. The console switches to the dark theme so both pages match. User plane flows change from green to teal (`--plane-user`); brand green is for healthy state and primary actions. Check WCAG AA contrast for every text/background pair and add icons or labels so status is not colour-only. No NVIDIA name or logo.
3. **Show every UE dynamically:**
   - New endpoint `GET /api/ues` returning every UE known to the inventory and the Compose lab: id, IMSI, gNodeB, C-RAN, UPF, host, registration state, PDU session state, UE IP, last probe result and time. Supports `?gnb=`, `?state=`, `?q=`, pagination.
   - Replace the hard-coded UE-01..03 strip and "Three simulated subscribers" text with a UE panel built from that endpoint: grouped by gNodeB, a tile per UE coloured by state, counts in the header ("9 UEs · 9 registered · 9 probes OK"), search and filter, and a virtualised list so 10,000 UEs scroll smoothly.
   - Clicking a UE opens the existing subscriber inspector for that UE.
4. **Self-updating views and animation:**
   - Add a WebSocket `/ws/live` that sends a snapshot, then deltas (element added/removed/state changed, UE state, probe results, incident events) at ≤ 2 Hz.
   - The RAN strip, UE panel, topology and counters subscribe to it and re-render when elements appear or disappear. Adding a gNodeB or UEs from the form shows them immediately as "pending", then "ready", with no reload.
   - Draw gNodeBs in **parallel** (each with its own N2 to the AMF and N3 to the UPF) and include the Compose gNodeB; the layout is computed from the element list, not from fixed DOM nodes.
   - Clear a gNodeB's stale fault reason when it recovers.
5. **Confirm destructive actions** ("Remove", "Simulate gNodeB down", "Reset lab") with a dialog naming the target.
6. **Bulk add:** the add form accepts "N gNodeBs with M UEs each" and "add M UEs to this gNodeB", within the current driver's limits, each shown as it comes up.

Exit test for Phase A: both pages say AutoNet Arena and share one dark theme; adding 2 gNodeBs with 3 UEs each from the console makes them appear on both pages (open side by side) within seconds without reload, and every UE in the lab (Compose + managed) appears in the UE panel with live state; removing them makes them disappear.

### Phase B · lab profiles (backend now, UI on the current console; moves into the React console in Milestone 6)

1. **Model and store:** `LabProfile` with `name`, `description`, `network_design` (scenario), `deployment_target` (deployment profile), `fault_scenarios[]`, `chaos`, `autonomy`, `harness`, `format_version`. Every save creates a `LabProfileVersion` (author, time, comment, full content). Stored in the inventory database.
2. **API:** `GET/POST /api/lab-profiles`, `GET/PUT/DELETE /api/lab-profiles/{name}` (If-Match), `GET /api/lab-profiles/{name}/versions`, `GET .../versions/{v}`, `GET .../diff?from=&to=`, `POST .../restore/{v}`, `POST /api/lab-profiles/import` (YAML bundle), `GET .../export` (YAML bundle), `POST .../plan` (reconcile plan against the running lab, nothing changed), `POST .../apply` (requires the plan's revision; places changes through the change service from the Milestone 2 instructions).
3. **Templates:** ship `dev-small`, `metro-10`, `regional-25`, `national-100` as read-only templates; "Save as" makes an editable copy.
4. **Builder UI** (in the current console for now): a "Lab profiles" panel with list, Save / Save as / Duplicate / Delete / Rename, version history with diff and restore, import/export, and an editor table per C-RAN (cell sites, gNodeBs, UEs per gNodeB, UPFs) with bulk actions ("add N gNodeBs to this C-RAN", "N UEs per gNodeB"). Show totals and estimated host load while editing; show validation errors inline. "Load" always shows the plan and asks for confirmation before applying.
5. **Save back:** live changes made on the running lab can be saved into the active profile as a new version, or discarded.
6. **Format:** one YAML bundle; the same file works from the CLI (`anl4 up --lab-profile file.yaml`) and the UI; `format_version` with forward migration.

Exit test for Phase B: build a profile in the UI with 2 C-RAN, 3 gNodeBs and 8 UEs; save; change to 10 UEs and save again; diff the versions; export, delete, import; load it onto the laptop and see the plan, apply it, and see all 10 UEs appear live. Until Milestone 2 lands, `apply` may be limited to what the current driver supports, but it must refuse clearly rather than half-apply.

### Phase C · more fault scenarios (after Milestone 2's managed core exists)

1. Add the 16 faults in plan §7 "Additional faults" to `anl4/faults/catalog.py`, each with: real mechanism executed by the node agent, applicable target kinds, expected symptoms, and a reset step. Unit-test each mechanism's command generation; integration-test each on `dev-small`.
2. Add fault scenarios as YAML in `scenarios/faults/` (schema: faults, target selection, timing, duration/auto-clear, expected outcome, scoring) with at least 20 scenarios across the groups in plan §7. Validate them in CI.
3. UI: a scenario library (list, filter by group, create/edit/save/load/duplicate, run on a chosen target or random scope, seed), replacing the four-item dropdown; right-click on a map/topology element lists the faults applicable to it.
4. Answer key and scoring extended to multi-fault scenarios.

Exit test for Phase C: each new fault opens the expected incident on `dev-small` and resets cleanly; a multi-fault scenario (fibre cut + UPF down in the same C-RAN) runs from the UI with a seed and is scored.

## UI review · expo page and operator console (as running on 2026-12-09)

Reviewed live at `http://127.0.0.1:8184/expo.html` and `http://127.0.0.1:8184/`, at 1920×1080 and in a narrow window, against the eight goals, the expo, and plan §12 (operator console + expo show app) and §13.2 (TM Forum). Read-only: nothing was clicked that changes the lab.

**Summary:** both pages are well crafted for what they were built for, a single-subscriber incident story on the Compose lab. The dark expo theme, the five-step incident progression, the scorecard and the logical topology animation are worth keeping. But neither page shows the network the project is now about: there is no US map, no sites, no C-RAN/UPF structure, no hosts, no scale, no login or roles, no approval queue, no TM Forum level selection, and no harness choice. The managed RAN expansion has been bolted on as a separate strip that contradicts the rest of the page. The two pages are also near-duplicates of each other rather than two different tools. Treat them as the starting point for the logical topology view (§12.1 "site" zoom) and the storyline engine, not as the console or the show app.

### What works and should be kept

- **Expo visual language:** dark background, green accent, rounded cards, clear type. A good base for the AutoNet Arena theme (plan §12.0).
- **Incident progression strip:** Fault injected → Probe detects → Agent investigates → Diagnosis → Recovery verified. Easy to follow from a distance; becomes the TM Forum loop ribbon.
- **Logical topology with control/user plane lanes** and interface labels (N2, N3, N4, N6, N11, Uu, LAN), with a legend. Keep as the site-level drill-down.
- **Incident scorecard** (detect, diagnose, approval wait, verified recovery) and the live incident feed. Becomes the harness race lane metrics.
- **Agent activity checklist** (registration/PDU, UPF/N6, N3 GTP-U, model diagnosis). Good way to show what an agent is checking.
- **Pause motion / full screen** on the expo page. Accessibility and venue use both need these.
- **Subscriber inspector** in the console (registration, tunnel, IP, probe result). Keep as the UE detail panel.

### Problems on both pages

| # | Finding | Goal affected |
| --- | --- | --- |
| 1 | **No US map, no geography.** The only views are a single logical chain and a strip of gNodeBs. Nothing has a location; elements can't be placed by coordinates. | 7, 8 |
| 2 | **No network structure.** No regions, cell sites, C-RAN sites, UPF modes, SMF↔UPF control, hosts. One "UPF", one "AMF", one "EDGE" box regardless of inventory. | 4, 1 |
| 3 | **Doesn't scale past a handful of elements.** Every UE and gNodeB is a card in a row. At 10 gNodeBs the strip wraps; at 1,000 it is unusable. No aggregation, search or filtering. | 5 |
| 4 | **Two disconnected views of the same lab.** "Subscriber impact" shows UE-01..03 (Compose), the RAN expansion strip shows 6 managed UEs, the header says "Three simulated subscribers". The lab actually has 9 UEs and 3 gNodeBs, but no view shows all 9. | 4 |
| 5 | **Wrong topology drawing in the RAN expansion strip.** AMF → gnb-laptop-a → gnb-laptop-b → UPF → EDGE reads as gNodeBs in series. gNodeBs are parallel: each has its own N2 to the AMF and N3 to the UPF. The Compose gNodeB is missing from the strip. | 4 |
| 6 | **Contradictory status text:** "gnb-laptop-b: recovered · 0/3 affected · gNodeB container is not running" while the card above says "3/3 UE probes · running". The last reason is kept after recovery. | trust |
| 7 | **No login, no roles.** Anyone who can reach the page can inject faults, remove gNodeBs and approve repairs. Fine on loopback today; not for an expo or partners. | expo, §13.9 |
| 8 | **Approval is a button inside the incident flow**, not an approval view. No queue, no named approver, no evidence summary, no "what will change", no decline reason, no audit. | L3, §13.9 |
| 9 | **TM Forum level is a display toggle.** "Live / ANL3 / ANL4" buttons on the topology change labels only. "ANL4" is also the project's name, so "ANL3/ANL4" reads as product versions. The loop is shown as Sense/Analyze/Decide and act/Verify; TM Forum's AN loop uses Intent, Awareness, Analysis, Decision, Execution. | 3, TM Forum |
| 10 | **No harness selection.** The investigation model (Ollama · qwen3.5:9b) is shown, but not which harness runs, and it can't be changed here. | 2, 6 |
| 11 | **Fault list is the four Compose scenarios only.** Managed elements have their own "Simulate gNodeB down" buttons elsewhere. No fault targeting by element, site or region; no seeded chaos. | 5 |
| 12 | **Editing is a free-text gNodeB ID and a UE count.** No location, no cell site, no C-RAN, no UPF choice, no host, no preview of what will be created, no progress per element. | 4, 7, 1 |
| 13 | **No TM Forum API view** (orders, alarms, problems), no data platform status, no deployment hosts/pods. | 3, 1, AIDP |

### Expo page (`expo.html`) specifically

- **Layout is a web page, not a wall display.** At 1920×1080 the hero headline "Follow the 5G incident." and the scenario picker take the top quarter; the live topology, the actual show, starts below the fold, and the agent panel and scorecard need scrolling. A wall display must never scroll.
- **Operator controls are on the audience screen** (scenario dropdown, Simulate fault, Reset lab, Operator console link). Move them to a director page on a tablet (plan §12.3).
- **Small type.** Card captions (`Awaiting simulation`, `3/3 UE probes · running`) are about 11–12 px at 1080p; unreadable from 3–5 m on a wall. Minimum about 24 px for secondary text at 4K wall distance.
- **One incident at a time, one subscriber path.** The expo story needs national scale: many sites, several incidents, several harnesses.
- **No attract loop.** With no scenario running, the page is static; an unattended stand needs motion and live counters.
- **No offline/replay safeguard.** If the lab or Ollama stalls mid-demo, the page shows "Awaiting…" indefinitely.
- **Agent dock is single-agent** (Deep Agents). The harness race needs 2–4 lanes with partner names.

### Operator console (`/`) specifically

- **It's the expo page in a light theme** with editing controls added: same hero header, same subscriber strip, same RAN expansion strip, same topology, same timeline, same TM Forum card. An operator console should be dense, navigable and task-oriented, not a vertical story page.
- **No navigation.** Everything is one long scroll; there are no areas for inventory, deployment, incidents, approvals, autonomy, harnesses, data, TM Forum, audit (plan §12.2).
- **Incident view is single-incident.** "Incident timeline" and "Incident flow" assume one active incident; there's no incident list with severity, scope, state and owner.
- **Destructive actions have no confirmation** ("Remove" on a gNodeB card, "Simulate gNodeB down").
- **"Settings"** mixes model settings with what will become harness settings; harness choice should be its own area.

### Target design

Plan §12 is the target: React + TypeScript, one shared map engine, two apps. The detail below adds what this review found missing: login, the operator and approver views, and how TM Forum level selection should look.

#### Login and roles (both apps)

- **Login page** before anything else. Local accounts with passwords for the laptop; OIDC (Keycloak) for on-prem and the expo (plan §13.9). No anonymous access when the console is not on loopback.
- **Roles and what they see:**

| Role | Lands on | Can do |
| --- | --- | --- |
| Viewer | Map | See everything, change nothing |
| Operator | Map + incidents | Place network orders (add/remove elements), acknowledge alarms, run diagnostics, propose actions |
| Approver | Approvals | Release or reject held orders; cannot approve their own proposals (two-person rule) |
| Admin | Autonomy | Set L3/L4 per scope, kill switch, chaos, harness registry, users |
| Partner | Partner portal | Their own harness, credentials, conformance runs, scores |
| Presenter | Director (expo) | Run scenes and storylines; no network edits outside storylines |

- **Header on every page:** signed-in user and role, current **autonomy level badge** (L3 amber / L4 purple, per scope if mixed), **active harness**, profile and host count (e.g. "laptop · 1 host" or "onprem · 2 hosts"), live/replay indicator, kill switch (admin only, always visible when any scope is at L4).

#### Operator view

Three-pane layout, no page scroll:

- **Left rail:** navigation (Map, Topology, Inventory & orders, Deployment, Incidents, Approvals, Autonomy, Chaos, Harnesses, Data platform, TM Forum, Audit). Counters on Incidents and Approvals.
- **Centre: US map** (plan §12.1) as the home view: national → metro → site zoom; click any element to select; map toolbar for placing elements by click or lat/lon; layer toggles (health, host, intent, flows, faults, agent activity).
- **Right: context panel** for the selection: element details, live KPIs, related alarms (TMF642), open problems (TMF656), orders (TMF652), the logical topology drill-down for a UE or gNodeB (today's topology view), and actions allowed for the role.
- **Bottom drawer:** incident list (severity, scope, state, assigned harness, age, autonomy level) and the live event feed; expands to full incident detail with evidence, harness findings, proposed action and timeline.
- **Editing as orders:** "Add gNodeB" opens a form: cell site (or new cell site at map point), gNodeB ID (suggested), UE count, C-RAN, UPF, host (from placement, read-only unless pinned). The form shows a preview of what will be created (containers, IPs, host) and places a TMF652 order; the map shows the order's progress per element.

#### Approval view

A dedicated page and a right-side drawer available from anywhere:

- **Queue** of held orders (TMF652 `held`) with incident, scope, proposing harness, risk, age, and the time an SLA/intent will be breached if not acted on.
- **Approval card** for each:
  - what is wrong: incident summary, symptoms, affected UEs/sites (mini map)
  - what the harness found: root cause, confidence, evidence links
  - **what will change**: the exact action, target elements, preconditions the executor will re-check, expected result, rollback
  - guardrail results that would apply at L4 (so approvers learn what L4 would have done)
  - **Approve** / **Reject with reason** / **Escalate**; approval requires re-authentication for high-risk actions; the proposer cannot approve their own proposal.
- After approval: live execution and verification status, then the outcome recorded in the audit log and on the TMF656 problem.

#### Autonomy and TM Forum selection

Replace the "Live / ANL3 / ANL4" toggle with a real control in the Autonomy area (admin only):

- **Level per scope:** a table of scopes (global, region, C-RAN, intent) with the level for each: **L3 Conditional** (default, human approves every change) or **L4 High** (automatic within guardrails). Lower levels (L0–L2) shown for reference, greyed.
- **Changing to L4** opens a confirmation listing the guardrails (plan §9.3), the certified actions that become automatic, the intents in scope, and maintenance windows; requires a reason and, with the two-person rule, a second admin.
- **Kill switch:** one click returns every scope to L3, visible in the header whenever any scope is at L4.
- **Loop view:** the TM Forum autonomous loop (Intent → Awareness → Analysis → Decision → Execution) per incident, showing which stage the system or a human performed (the AN "P/S" distinction), so L3 vs L4 is visible, not just labelled.
- **Reference:** the TM Forum level table with the version of the AN framework used; the self-assessment report (plan §13.3) one click away.
- Rename all "ANL3/ANL4" labels to "AN Level 3 / AN Level 4" (or L3/L4) to avoid confusion with the project name.

#### TM Forum area

- API status per TMF API (version, CTK result, last run), an API explorer, the ODA component manifests, and live order / alarm / problem lists as TMF sees them. Partners use this to check what their integration will see.

#### Harness selection

- Harness registry with each harness's name, vendor, contract version, mode (MCP / TMF / both), conformance result, and status.
- **Active harness** per scope (or "arena: harness A vs B"), selectable by admin; settings form generated from the harness's schema (plan §10.5).
- The incident detail shows which harness investigated, its tool calls, cost and trace link.

#### Expo show app

As plan §12.3, plus fixes for the findings above:

- Full-bleed 4K map with no page scroll; overlays at the edges: live counters (top), TM Forum loop ribbon and level badge (bottom), harness lanes (right), captions (lower third).
- No operator controls on the wall; everything driven from `/show/director` on a tablet, which requires the Presenter role.
- Attract loop when idle; storylines with replay fallback; harness race with 2–4 lanes reusing today's agent checklist and scorecard per lane.
- Type sizes set for viewing distance (secondary text ≥ 24 px at 4K); the Pause motion control stays.

### Instructions for the UI rebuild (for Codex, Milestone 6–7)

Do this after Milestone 2 (managed multi-host) and Milestone 3 (TMF tier 1) exist; the UI depends on their APIs.

1. Create the `web/` workspace (React + TypeScript + Vite; packages `map`, `theme`, `api`; apps `console` and `show`). FastAPI serves the built files. Keep `expo.html` and `index.html` working at `/legacy/` until the new apps pass their exit tests.
2. Port, don't rewrite from scratch: the expo theme to `packages/theme`; `topology.js` and its animation to a React component used as the site-level drill-down; the incident progression strip, scorecard and agent checklist to components reused by the console, the approval card and the harness race.
3. Build login first (local accounts + OIDC), roles as in the table above, and a route guard per area. Every write sends the user identity; the backend enforces roles, not only the UI.
4. Build the operator view (map home, left rail, context panel, bottom drawer). The map reads inventory and coordinates via TMF639/674; edits place TMF652 orders and show their progress.
5. Build the approval view on TMF652 `held` orders, with the approval card content listed above, two-person rule and re-authentication for high-risk actions.
6. Build the autonomy area: level per scope, L4 confirmation with guardrails, kill switch in the header, TM Forum loop view, reference table and self-assessment link. Remove the old "Live/ANL3/ANL4" toggle.
7. Build the harness area and the TM Forum area as described.
8. Build the show app and director page (plan §12.3) with the fixes listed for the expo page.
9. Fix the current pages now (small, independent of the rebuild): draw gNodeBs in parallel with their own N2/N3, include the Compose gNodeB, show all UEs in one subscriber view, clear stale fault reasons on recovery, add confirmation to "Remove" and "Simulate gNodeB down".

Exit tests (in addition to plan §14 Milestones 6–7):

- Unauthenticated requests to any page or write API are refused; each role sees only its areas.
- An operator adds a gNodeB at a map point; the order goes `acknowledged → inProgress → completed` and the element appears and attaches UEs on the map.
- At L3 a harness proposal appears in the approval queue; the proposer can't approve it; a second user approves; execution and verification are shown and audited.
- Switching a C-RAN to L4 requires confirmation and a second admin; the next certified incident there runs automatically with a purple marker; the kill switch returns it to L3 at once.
- The wall view at 3840×2160 has no scrollbars, all text meets the size minimum, and the national map runs at 60 fps on the expo hardware.

## Instructions for Codex · Milestone 2 rework (multi-host orchestrator + managed core)

**Read first:** `plan-v2.md` §6 (whole section), §5 (data model), §14 Milestone 2 and the open checks in §15. This section turns the review of commit `4b24d72` (below) into work items. Where this section and the plan disagree, the plan wins; report the conflict instead of choosing silently.

### 0. Goal and ground rules

**Goal:** one orchestrator code path that deploys any scenario (what network) on any deployment profile (which hosts). The laptop is a one-host profile. Nothing in `anl4/orchestrator`, `anl4/collectors`, `anl4/telemetry` or `anl4/assurance` may assume Docker Compose, a single Docker Engine, fixed addresses, or the `*-live` entities.

**Ground rules:**

1. **Do not edit `plan-v2.md` scope or goals.** If something in the plan can't be built as written, add a note under "Questions for the plan" in your final report.
2. **Do not delete the legacy Compose lab** (`compose.yaml`, `lab/core.sh`, `anl4/network/lab.py`, the console's four existing fault scenarios). It keeps working, untouched, until Milestone 4 ports its faults. The managed stack must run **beside it without conflict**: different address space (`10.64.0.0/10`), different network and container names (`anl4-` prefix, no Compose labels).
3. **Every element is a real container.** No simulators, no fake metrics. A unit test may use a fake `HostDriver`; a running deployment may not.
4. **No laptop-only branches.** Code may branch on profile fields (`multi_host_driver`, host count), never on scenario names, host names or operating system, except where a Docker endpoint string differs (Windows named pipe).
5. Work in small commits, one per work item below, each with passing tests. Do not push.
6. Keep shell scripts copied into containers LF-only: add `lab/** text eol=lf` and `agent/** text eol=lf` to `.gitattributes`.

### 1. Remove or replace (from the review)

| Remove / replace | Where | Replace with |
| --- | --- | --- |
| `docker.from_env()` single client, `PROJECT`, `CORE_NETWORK` | `orchestrator/docker_driver.py` | `HostDriver` per host from the profile (§3) |
| `shared_core_ready()` and Compose label lookups (`com.docker.compose.*`) | `docker_driver.py`, `collectors/live.py`, `collectors/extended.py` | Label lookups on `anl4.*` labels via the host's driver / node agent |
| `if document.scenario != "us-dev-small"` guard; "Managed AMF, SMF and UPF deployment is not implemented" error; `edge-live` requirement | `orchestrator/reconcile.py` | Generic reconcile for every entity kind (§5) |
| 60 gNodeB / 2,000 UE cap | `reconcile.py` | Placement budget check against the profile (§4) |
| `free_core_ip()` offsets 160–239, `fronthaul_ip()` offset arithmetic | `docker_driver.py` | Addresses from the inventory address plan only |
| `generate_dev_small()` with `region-live`, `core-live`, `cran-live`, `nf-*-live`, `edge-live`, Compose addresses | `domain/scenario.py` | `dev-small` built by the same `generate()` as national (§2) |
| `expansion.py` (Dallas `*-live` entities, subscribers from `100001`) | `orchestrator/expansion.py` | Change service (§6) |
| Subscriber template cloning the baseline (`globalThis.ANL4_IMSIS`, default `999700000000001..3`) | `lab/subscriber.js`, `render.py` | Subscribers rendered from `Subscriber` entities (§5.4) |
| Bind mounts of `./lab` and `.anl4-runtime/` into managed containers | `docker_driver.py`, `render.py` | Copy configs and scripts into containers before start (`put_archive`) (§5.3) |
| `ANL4_FRONTHAUL_POOL` / `ANL4_FRONTHAUL_PREFIX` read at import time | `domain/addressing.py` | Pools from the profile, passed in explicitly |
| Hard-coded `core-live` / `cran-live` site ids | `telemetry/bus.py` | Look up `site_id` from the inventory by entity id |
| Hard-coded `10.203.30.0/24`, `eth0`, `anl4-5g` | `collectors/extended.py` | Values from the inventory and interface lookup by address |
| "1 Compose gNodeB + 3 Compose UEs" assumptions | `deploy/acceptance.py` | Expected counts derived from the inventory |
| `deploy/NETWORKING.md`, `deploy/vm.env.example`, `deploy/docker-daemon-17217.json.example`, `deploy/check_host.py`, `deploy/laptop_demo.py` | `deploy/` | `anl4 host check/prepare` (§8) and profile files; delete the old files in the same commit |
| `scenarios/server-national.yaml` | `scenarios/` | Rename to `scenarios/national.yaml`, remove any host fields |

Keep (refactor only as needed): inventory store with revisions and If-Match, `DeploymentRecord` table, managed-edit guards in `api/inventory.py`, NCI encoding in `render.py`, per-element failure records, `TelemetryEvent` schema and sinks, probe fleet script, UE block concept, `ManagedIncidentTracker` logic.

### 2. Scenarios and profiles

**2.1 Scenario files** (`scenarios/*.yaml`) describe the network only. Remove `profile:` and `rollout:` from scenarios.

`scenarios/dev-small.yaml` must generate, through the same `generate()` used for national:

- 1 region, 1 regional core (AMF, SMF, NRF, SCP, AUSF, UDM, UDR, PCF, NSSF, BSF)
- 2 C-RAN sites (Dallas metro), each with 1 UPF (`distributed-per-cran`), 1 N6 router, 1 edge app
- 3 cell sites, 1 gNodeB each (2 on C-RAN 1, 1 on C-RAN 2)
- `ues.count: 8` (must work for any value 6–10), split across gNodeBs, blocks of ≤ 100
- PLMN 999-70, DNN `internet`, SST 1

Add `ues.per_gnb` or a deterministic split so that 8 UEs gives 3/3/2. Seeded; same seed gives the same inventory and addresses.

**2.2 Deployment profiles** (`profiles/*.yaml`), new pydantic model `DeploymentProfile` in `anl4/domain/profile.py`, fields as in plan §6.2 table. Validation:

- host names unique; at least one host with each role `control`, `core`, `ran`
- `multi_host_driver: none` only allowed with one host
- `ipvlan-l2` / `macvlan` require `lab_nic` on every host and a VLAN for `mgmt` and for every region's core network
- pools must not overlap each other

Ship four profiles:

| File | Contents |
| --- | --- |
| `profiles/laptop.yaml` | One host `local`, `docker: default` (= `docker.from_env()`, which is the named pipe on Windows), `multi_host_driver: none`, pool `10.64.0.0/10`, `placement: pack`, `rollout.batch_size: 10`, `ue_attach_per_second: 5`, `registry: none` |
| `profiles/laptop-overlay.yaml` | Same host, `multi_host_driver: overlay`, `force_multi_host_networks: true` (so spanning networks use overlay even on one host), MTU 1450 |
| `profiles/laptop-2vm.yaml` | Hosts `hv1` (control, core) and `hv2` (ran), `ssh://` endpoints, `lab_nic: eth1`, `ipvlan-l2`, VLANs as in plan §6.2 |
| `profiles/onprem.yaml.example` | Two-host example with placeholder addresses; the real file is not committed (add `profiles/onprem.yaml` to `.gitignore`) |

### 3. Data model changes (`anl4/domain/models.py`)

| Change | Detail |
| --- | --- |
| `Host` entity | `name`, `docker_endpoint`, `lab_nic`, `cpu`, `memory_gb`, `roles[]`. Created from the profile at plan time, not from the scenario |
| `placement` on every deployable entity | `{host: str, pod: str}`; set by placement (§4), stored in desired state |
| `UeBlock` entity | `gnb_id`, `first_imsi`, `count` (1–100), `probe_sample`. UEs reference their block. Replaces the orchestrator-internal block calculation |
| SMF → UPF control | `NetworkFunction` (SMF) gets `controls_upf_ids[]`; validation: every UPF controlled by exactly one SMF in the same region |
| TAC per C-RAN | Each C-RAN gets its own TAC; gNodeBs inherit it. Used by SMF UPF selection and the AMF TAI list |
| `Subscriber` | `imsi`, `k`, `opc`, `amf`, `dnn`, `sst`. Test keys come from the scenario (`subscriber_defaults`), never from code |
| Address plan | Networks: `mgmt`, `core-<region>`, `n3-<cran>`, `n6-<cran>`, `fh-<cran>`, (`n3-<region>` for shared-regional), UE pool per UPF. Each entry records `driver` (`bridge` or the multi-host driver), `vlan` (if any) and, for spanning networks, an `ip_range` per host |
| Deployment state | Stays in `DeploymentRecord`; add `host`, `blocked_by`, statuses `pending/starting/ready/failed/blocked/unreachable` |

Update `InventoryDocument.valid_graph` for the new relations. Migration: on load, an inventory without placement is valid but cannot be applied until planned.

### 4. Placement (`anl4/orchestrator/placement.py`)

- Input: inventory + profile. Output: inventory with `placement` set on every deployable entity, plus a placement report.
- Pods per plan §6.3: `control`, `core-<region>`, `cran-<cran>`, `upf-<region>` (shared-regional only).
- Policies: `pack`, `spread-cran-pods`, `pinned` (profile maps pod → host).
- Footprint table in `anl4/orchestrator/footprint.py` (estimates now, CPU and memory per element type). Reject the plan if any host's budget is exceeded; report the shortfall per host.
- Pure function, fully unit-tested, no Docker.

### 5. Orchestrator

**5.1 Interfaces** (`anl4/orchestrator/drivers/`):

```python
class HostDriver(Protocol):
    name: str
    def list_managed(self, stack: str) -> list[ActualContainer]: ...
    def ensure_network(self, spec: NetworkSpec) -> None: ...
    def remove_network(self, name: str) -> None: ...
    def create_container(self, spec: ContainerSpec) -> str: ...   # created, not started
    def copy_files(self, container_id: str, files: dict[str, bytes]) -> None: ...
    def start(self, container_id: str) -> None: ...
    def remove(self, container_id: str) -> None: ...
    def exec(self, container_id: str, argv: list[str], timeout: float) -> ExecResult: ...
    def ensure_image(self, ref: str) -> None: ...

class NetworkDriver(Protocol):
    def spec_for(self, network: AddressPlanEntry, host: Host) -> NetworkSpec: ...
```

Implementations: `DockerHostDriver` (endpoint `default`, `unix://`, `npipe://`, `ssh://`, `tcp+tls://`); `BridgeNetwork`, `IpvlanL2Network`, `MacvlanNetwork`, `OverlayNetwork`. `FakeHostDriver` for tests.

Network rules:

- A network whose members are all on one host → `bridge` on that host, `internal: true` except `mgmt`.
- Members on several hosts (or `force_multi_host_networks`) → the profile's multi-host driver, created on every member host.
- `ipvlan-l2`: `driver=ipvlan`, `parent=<lab_nic>.<vlan>`, `ipvlan_mode=l2`, subnet and gateway from the address plan, `ip_range` = that host's range.
- `overlay`: requires `docker swarm init` on the control host and `swarm join` on the others (done by `anl4 host prepare`, not by the reconciler); network `attachable: true`; created once on a manager.
- Every container IP is static. Create the container with its first network and `ipv4_address`, connect the remaining networks with `ipv4_address` **before** starting it.

**5.2 Labels on every managed object:** `anl4.managed=true`, `anl4.stack=<scenario>@<profile>`, `anl4.entity`, `anl4.kind`, `anl4.host`, `anl4.pod`, `anl4.revision`, `anl4.config_hash`. Container names: `anl4-<entity-id>`; network names `anl4-<network-id>`.

**5.3 Rendering and file delivery** (`anl4/orchestrator/render.py`, templates in `lab/templates/`):

- Templates for: `amf`, `smf`, `upf`, `nrf`, `scp`, `ausf`, `udm`, `udr`, `pcf`, `nssf`, `bsf` (Open5GS 2.7.5 YAML), `gnb`, `ue`, `n6-router` script, `edge`, `probe-fleet`, `subscriber` batch.
- Open5GS details to render:
  - SBI addresses and NRF/SCP client config per region; `db_uri` pointing at MongoDB's `mgmt` address.
  - AMF: NGAP on `core-<region>`, GUAMI, TAI list = TACs of the region's C-RANs, PLMN 999-70, NSSAI SST 1.
  - SMF: PFCP on `core-<region>`; `pfcp.client.upf` lists only the UPFs in `controls_upf_ids`, each with `tac:` = its C-RAN's TAC and `dnn: internet`; session pools per UPF; no freeDiameter.
  - UPF: PFCP on `core-<region>`, GTP-U on `n3-<cran>`, its own UE pool on `ogstun`, N6 route via the N6 router on `n6-<cran>`.
  - Metrics server enabled (`metrics.server`, port 9090) for AMF, SMF, UPF, PCF.
- No bind mounts. Create the container, `copy_files()` its rendered config and the scripts it needs (`core.sh` equivalent, `n6-route.sh`, `probe-fleet.py`, `ue-start.sh`), then start. Write a new, generic `lab/managed/nf-start.sh` for managed NFs; do not change the legacy `lab/core.sh`.
- `config_hash` = hash of rendered files + image digest + network attachments. Changed hash → replace the container.

**5.4 Subscribers:** batch upsert from `Subscriber` entities (1,000 per batch) via `exec` of `mongosh` in the MongoDB container, before the UE blocks that need them start. Create an index on `imsi`. Removing a UE block removes its subscribers.

**5.5 Reconcile** (`anl4/orchestrator/reconcile.py`):

1. Plan: desired (inventory with placement) vs actual (each host's `list_managed`) → create / replace / remove per host. Expose as `plan()` returning a diff without changing anything.
2. Apply in global stages: networks (all hosts) → control pod (MongoDB, node agents) → regional cores (NRF → SCP → AUSF/UDM/UDR/PCF/NSSF/BSF → AMF/SMF) → C-RAN pods (UPF, N6 router, edge → gNodeBs → subscribers → UE blocks → probe fleets). Removals in reverse order.
3. Hosts run in parallel within a stage (`asyncio` + thread pool per host); within a host, batches of `rollout.batch_size`.
4. UE blocks start at ≤ `rollout.ue_attach_per_second` per AMF.
5. Readiness per layer (plan §6.5 item 5): NF registered at NRF; AMF NGAP listening; SMF–UPF PFCP associated (log line or metric); gNodeB NG Setup (log/`nr-cli`); UE registered with PDU session (`nr-cli ... ps-list`); probe HTTP 200. Timeouts per layer, configurable.
6. Failure: element `failed` with reason; dependents `blocked` with `blocked_by`; other hosts continue.
7. Host unreachable: its elements `unreachable`, no moves.
8. Idempotent: running apply twice changes nothing the second time.

**5.6 Node agent** (`agent/`, image `anl4-agent`, built per host via the host's Docker API from the `agent/` context, or pulled from the profile registry):

- Runs on `mgmt` on every host, with that host's Docker socket mounted and `NET_ADMIN`.
- Collects for its host only: Docker events and stats for `anl4.managed` containers, `nr-cli` gNodeB status and UE counts, probe fleet output, NF metrics on :9090, `ip route`, `tc -s qdisc`, interface counters, NF log events (NG Setup, registration, PDU session reject causes, PFCP association).
- Executes fault primitives on instruction: `tc` netem delay/loss, `iptables` drop, container stop/start, route delete/restore, network disconnect/connect. Only the existing managed gNodeB fault needs to be wired in this milestone; the rest are implemented and unit-tested, wired in Milestone 4.
- Publishes `TelemetryEvent`s to the platform. Use Redpanda per plan §6.8 if it fits; on the laptop profile an HTTP ingest transport (`POST /api/telemetry/ingest`, per-host token) is acceptable behind the same `Transport` interface. Say which you used.
- Accepts commands only from the platform, authenticated with the per-host token.

Central `exec` from the platform remains only for orchestration steps (copy, readiness checks), not for periodic collection.

### 6. Change service and API

- New `anl4/network/changes.py`: `plan_change(request)` and `apply_change(request)` for: add/remove gNodeB on a cell site, add/remove cell site, add/remove UPF on a C-RAN (updates SMF control), add/remove UE block (N UEs on a gNodeB), add/remove C-RAN. Each produces a new inventory revision, re-runs placement for affected pods and schedules reconcile. Milestone 3's TMF652 orders will call this same service, so keep it API-agnostic and return per-item status.
- API (`anl4/api/deployments.py`): `POST /api/network/changes` (preview with `?dry_run=true`), `GET /api/deployments` (per host, per pod, per element status), `POST /api/deployments/plan`, `POST /api/deployments/apply`, `GET /api/hosts`. Remove `/api/deployments/expansions*`. Keep If-Match on every write and the "deployment running → 409" guard.
- `ue_count` limit comes from the placement budget, not a fixed `le=100`.
- Web: update `web/deployments.js` to the new endpoints (add gNodeB / UPF / UE block, host and pod status). Minimal UI only; the React console is Milestone 6.

### 7. Collectors, telemetry, assurance

- `collectors/live.py` and `collectors/extended.py`: the platform side reads node agent events; delete Compose lookups and fixed addresses from these modules. The legacy Compose snapshot stays in `anl4/network/lab.py` only.
- `telemetry/bus.py`: `site_id`, `entity_kind`, `host` come from the inventory; add `host` to `TelemetryEvent`.
- `assurance/managed.py`: track every UE block in the inventory (not only expansions), keyed by gNodeB entity id. Integration with the main incident store is Milestone 4.

### 8. CLI and host preparation

`python -m anl4` (entry point `anl4` in `pyproject`/requirements as appropriate):

| Command | Does |
| --- | --- |
| `anl4 plan --scenario S --profile P` | Generate inventory, place, print placement report and reconcile diff |
| `anl4 up --scenario S --profile P` | Plan + apply; prints progress per host |
| `anl4 status --profile P` | Per host / pod / element status |
| `anl4 down --profile P [--stack S]` | Remove managed containers and networks of the stack, in reverse order |
| `anl4 host check --profile P` | Every check in plan §6.9, per host, non-zero exit on failure |
| `anl4 host prepare --profile P` | Sysctls, `sctp` module, VLAN sub-interfaces, Swarm init/join for overlay; prints what it will change and asks for confirmation unless `--yes` |
| `anl4 cleanup-legacy-expansions` | Removes the containers and networks created by commit `4b24d72` (`anl4-gnb-laptop-*`, `anl4-ue-block-*`, `anl4-probe-*`, `anl4-fh-*` with the old labels) |

Also add `deploy/hyperv/`: a PowerShell script and runbook that create the two Ubuntu VMs for `laptop-2vm` (about 3 vCPU / 6 GB each, NIC 1 on the default switch, NIC 2 on an internal switch in trunk mode with `Set-VMNetworkAdapterVlan -Trunk`), and a cloud-init file that installs Docker Engine, chrony and the SSH key. The user runs these; do not run them.

### 9. Spikes to run first (write results to `docs/spikes/m2-multihost.md`)

1. Static IPs on `ipvlan` L2 with `ip_range` per host, on the pinned Docker version.
2. One ipvlan/macvlan L2 network per parent interface → VLAN sub-interface per spanning network.
3. Static IPs on an attachable overlay; container connect before start.
4. Swarm services still lack device support (confirm the reason for plain containers).
5. Open5GS 2.7.5 SMF with two UPFs: does `pfcp.client.upf[].tac` select the UPF per C-RAN, and can each UPF get its own UE pool? If pools can't be bound per UPF, use source NAT on each UPF's N6 egress so return traffic always reaches the right UPF, and document it.
6. SCTP (N2) and GTP-U (N3) across hosts on ipvlan and on overlay (MTU 1450, UE MTU 1400).

Report each as confirmed / not confirmed, with the command output. Stop and report if 1, 3 or 5 fail; they change the design.

### 10. Tests

Unit (no Docker, run in CI):

- Profile validation (each rule in §2.2).
- `dev-small` generation: counts (1 region, 2 C-RAN, 2 UPF, 3 gNodeB, 6–10 UEs), deterministic with seed; `national` still generates 100 C-RAN / ~10k UEs.
- Address plan: no overlaps across all networks and pools; per-host `ip_range`s disjoint; every container IP inside its network and its host's range.
- Placement: each policy; budget rejection; pod members on one host.
- Network driver choice: single-host → bridge; spanning → multi-host driver; `force_multi_host_networks`.
- Render golden files for every template (`tests/golden/`), including SMF UPF list with TACs and NCI encoding.
- Reconcile with `FakeHostDriver`: create order; idempotent second apply; one failed gNodeB → dependants `blocked`, other hosts continue; host unreachable → `unreachable`; config change → replace only that element.
- Change service: each change type, revision bump, If-Match conflict.
- Guard tests that fail on regressions: no `com.docker.compose`, `anl4-5g`, `10.203.`, `-live"`, `from_env()` outside `drivers/docker.py`, or `us-dev-small` in `anl4/orchestrator`, `anl4/collectors`, `anl4/telemetry`, `anl4/assurance`.

Integration (marked `@pytest.mark.lab`, run manually):

- Test ladder step 0 on `laptop` (below).

### 11. Exit criteria (Milestone 2 done)

Run and report the evidence for each (commands, output excerpts, timings):

**Step 0 · `laptop` profile, `dev-small` with 8 UEs:**

1. `anl4 host check --profile laptop` passes.
2. `anl4 up --scenario dev-small --profile laptop` from nothing: all core NFs registered, 2 UPFs PFCP-associated, 3 gNodeBs NG Setup, 8 UEs registered with PDU sessions, 8/8 UE HTTP probes OK. Record total time.
3. Each UE's traffic leaves through its own C-RAN's UPF (show UE IP pools / N6 counters per UPF).
4. Live changes via `POST /api/network/changes`: add a gNodeB with 2 UEs; add a UE block to an existing gNodeB; remove them; add a second UPF to C-RAN 1 and remove it. Each converges without touching unrelated containers (show container IDs unchanged).
5. Run with `ues.count` 6 and 10 as well.
6. Restart Docker Desktop → `anl4 up` again converges with no duplicates.
7. The managed gNodeB fault opens a managed incident and recovers.
8. The legacy Compose lab and its four fault scenarios still work while the managed stack runs.
9. `anl4 down` leaves no `anl4.managed` containers or networks.

**Step 1 · `laptop-overlay`:** the same `dev-small` passes items 2–3 with spanning networks on overlay.

**Step 2 · `laptop-2vm`** (after the user creates the VMs): core pod on `hv1`, both C-RAN pods on `hv2`; items 2–4 pass; N2, N4 and UDR→MongoDB cross hosts on ipvlan; stopping `hv2`'s Docker marks its elements `unreachable` and recovery reconverges.

If step 2 can't be run because the VMs don't exist yet, finish steps 0–1, deliver the Hyper-V scripts, and say so; do not mark Milestone 2 done.

### 12. Final report expected from Codex

- What was built, per section above, with file paths.
- Spike results (§9).
- Exit criteria evidence (§11), including what was not run and why.
- Measured footprints per element type (CPU, memory) from step 0.
- Deviations from `plan-v2.md` and questions for the plan.

## Commit `4b24d72` · Inventory, managed RAN, deployment profiles

**Summary:** most bugs from the Milestone 2 review below are fixed, but the design is still single-host and laptop-only. The core is still Compose, only the RAN is managed, and multi-VM support is documented and deferred rather than built. This does not meet the goal of one configurable code path from a laptop (6–10 UEs) to one or more VMs (10,000 UEs).

### Fixed from the Milestone 2 review

| Item | Status |
| --- | --- |
| gNodeB ID collision | **Fixed**: NCI is `gnb_id << (36 - idLength)`, `idLength` is in the model (rendered `0x000003e90`, `0x000003ea0`) |
| Observed state overwriting desired state | **Fixed**: separate `DeploymentRecord` table with locking; no longer in export/import |
| Plain inventory API bypassing the orchestrator | **Fixed**: managed elements refused (409); edits blocked during a deployment |
| One failure stopping the wave | **Fixed**: per-gNodeB `failed` + reason; wave continues |
| One Docker network per cell site | **Fixed**: one fronthaul network per C-RAN; SRLGs now groups of 3 cell sites |
| No telemetry bus | **Partly fixed**: event schema, memory and Parquet sinks; Docker events, NF logs, container stats and link state collected |
| Expanded UEs not watched for faults | **Partly fixed**: separate per-gNodeB incident tracker, not connected to the main incident flow or the agent |
| `dev-small` vs today's lab | **Fixed for the laptop**: `dev-small` now describes the Compose lab with real addresses |
| UI | Small deployments panel: add/remove expansion, gNodeB fault, managed incidents |

### Why it is still laptop-only

1. **The reconciler refuses anything but the laptop scenario.** It raises unless the scenario is `us-dev-small`, and raises "Managed AMF, SMF and UPF deployment is not implemented" if any NF is managed. `server-national` can be generated but never deployed.
2. **The core is still Compose.** AMF, SMF, UPF, NRF, MongoDB and the edge are found by Compose labels. UPFs and SMFs can't be added, so "C-RAN with its own UPF" doesn't exist in running form.
3. **One Docker host, one network type.** A single `docker.from_env()` client, local `bridge` networks only, and every gNodeB joined to the Compose `core` network. No host entity, no placement, no overlay or macvlan driver.
4. **Hard-coded to today's lab:** gNodeB core addresses from offset 160–239 of the live core subnet; built-in IDs `core-region-live`, `edge-live`, `nf-*-live`; subscribers cloned from `999700000000001`; acceptance assumes "1 Compose gNodeB + 3 Compose UEs"; fixed 60 gNodeB / 2,000 UE limit.
5. **Configuration is split.** Sizes come from scenario YAML; the fronthaul pool comes from environment variables read once at import time; host preparation is a separate script. There is no single profile that switches from "laptop, 8 UEs" to "2 VMs, 10,000 UEs".
6. **Multi-VM is documented, not built.** `deploy/NETWORKING.md` and the `plan-v2.md` edit say a second VM needs "a driver change". The commit also changed goal 3 of the plan to "start on one VM; add a second only when measured", which narrows the requirement.
7. **Server pool choice.** The VM profile reserves `172.17.0.0/16` for fronthaul, which means moving Docker's default bridge on every host. A dedicated range Docker never touches avoids reconfiguring each new VM.

### Still open from earlier reviews

- Second SMF/AMF never used; single global UPF selection policy (moot while UPFs aren't deployed).
- Every single edit re-validates the full inventory (~2.2 s at national scale).
- Rollout is serial: up to 45 s NG Setup + 90 s probe wait per gNodeB.
- The managed incident tracker has a different shape from the main incident flow; the agent never sees these incidents.

### Keep vs rebuild

**Keep:** inventory and revisions, separate deployment-state table, telemetry event schema and sinks, probe fleet, UE blocks, NCI fix, per-element failure handling, managed-edit guards.

**Rebuild the orchestrator around:** a single deployment profile (hosts, network driver, address pools, sizes); hosts as first-class entities with one Docker endpoint each and per-element placement; a pluggable network driver (bridge for one host; attachable overlay or macvlan/ipvlan across hosts); and a fully managed core, so the laptop runs the same path with smaller numbers.

## Plan review · `plan-v2.md` against the goals

Goals as stated on 2026-12-09:

1. Configurable: a small number on the laptop, the same code on one or more VMs.
2. Agent framework separated from the lab.
3. TM Forum standard APIs; the system should be fully TM Forum compliant.
4. Data model: cell sites with gNodeBs, C-RAN sites with one or more UPFs (or distributed/shared), and the full environment running.
5. 100 C-RAN sites with 10,000 UEs.
6. Plug and play any agent harness; outside companies will connect their harnesses for a demonstration.
7. A detailed US map with geolocated or coordinate-placed gNodeBs, UPFs, SMFs.
8. The current animation shown on the US map.

Plus: a showpiece GUI for a major expo, and a pluggable data management layer (Dell AIDP and others).

**Summary:** the plan covers goals 2, 4, 7 and 8 well and goal 6 technically. It falls short on goal 1 (multi-host was narrowed to "one VM first" and has no design), on goal 3 (TM Forum APIs are a late add-on rather than the main interface, and "compliant" isn't defined), and on the expo (no partner programme, show mode or critical path). It is also too long to deliver as written before an expo date: 15 milestones with no cut line.

### Goal-by-goal

| # | Goal | Plan coverage | Verdict |
| --- | --- | --- | --- |
| 1 | Laptop → one or more VMs, same code | Two scenario profiles (§5); single-host orchestrator (§6); host prep for one server (§6.5); goal 3 now says "add a second VM only when measured" | **Gap** — no deployment profile, host model, placement or network-driver design |
| 2 | Agent separated from lab | §3 rules, §10 contract, import boundary; Milestone 0 done | **Covered** |
| 3 | TM Forum APIs, fully compliant | §13.2 facade with 8 APIs, mostly read-only, Milestone 9 | **Gap** — late, partial, no conformance target |
| 4 | Data model incl. C-RAN/UPF options | §5 entities, UPF modes, address plan | **Mostly covered** — not aligned with 3GPP NRM / TMF resource model; SMF↔UPF control not modelled |
| 5 | 100 C-RAN / 10,000 UEs | §6.6 measured ramp, Milestone 5 on one 512 GB host | **Partly** — scale assumed on one host; no multi-host capacity plan |
| 6 | Plug-and-play harness, outside companies | §10 contract, MCP tools, remote push/pull, conformance kit, A/B replay | **Technically covered, operationally not** — no partner onboarding, isolation, remote access or contest flow |
| 7 | US map with coordinates | §12.1–12.2 MapLibre + deck.gl, placement by click or lat/lon | **Covered** |
| 8 | Animation on the US map | §12.1 TripsLayer packets, evidence pulses | **Covered** |
| — | Expo GUI | §12 functional console | **Gap** — no show mode, storylines, wall display, offline/fallback plan |
| — | Data management layer | §11 Databricks + Dell AIDP adapters, optional | **Covered**, but should be a generic adapter interface with Dell AIDP as the reference |

### 1. Multi-host design is missing

What the plan needs (one design, not "later"):

- **Deployment profile file** (separate from the scenario): `hosts[]` (name, Docker endpoint `unix://`, `ssh://` or `tcp+tls://`, CPU/RAM budget, labels), `network.driver` (`bridge` | `overlay` | `macvlan` | `ipvlan`), MTU, address pools, placement policy, and the scenario size knobs (C-RAN count, gNodeBs per C-RAN, UPFs per C-RAN, UEs). The laptop profile is one host + `bridge` + 6–10 UEs; the VM profile lists 1..N hosts + `overlay`. Same code, same scenario generator.
- **Host as an inventory entity** and a `placement.host_id` on every deployable element, set by a placement policy (keep a C-RAN's gNodeBs, UE blocks and UPF together on one host; core per region on a core host).
- **One Docker client per host** in the orchestrator, reconciling each host separately.
- **Network driver interface:** networks whose members are all on one host stay local bridges; networks spanning hosts use the configured multi-host driver. Overlay MTU must allow VXLAN (50 B) plus GTP-U (≈36 B) overhead.
- **Use plain containers on attachable overlay networks, not Swarm services.** Swarm services have historically not supported `--device` (needed for `/dev/net/tun` on UEs and UPFs) or `--privileged`. Swarm is then only the overlay control plane; the orchestrator still places containers itself. Verify static IPs on attachable overlays on the pinned Docker version.
- **Per-host node agent** (container) that runs collectors (Docker events, `nr-cli`, probe output, `tc`/routes) and fault injectors locally and publishes to the telemetry bus. Central `exec` over SSH to hundreds of containers won't scale.
- **Laptop rehearsal of multi-host:** a 2-node test on the laptop (two small Hyper-V/WSL VMs, or a single-node Swarm to at least exercise the overlay path) so the multi-host code is tested before the big VMs exist.
- **Fully managed core:** AMF, SMF, UPF, NRF, SCP, AUSF, UDM, UDR, PCF, NSSF, BSF, MongoDB, N6 router and edge rendered from inventory; Compose retired. Required for goals 1, 4 and 5.
- **Host checks per host** (`anl4 host check --profile ...`): kernel modules (SCTP), TUN, sysctls, Docker version, overlay ports (2377, 7946, 4789), clock sync.
- Fix the plan text: goal 3 and §6.5/§14 currently assume one host; Milestone 2's exit test is laptop-only; Milestone 5 is "512 GB host".

### 2. TM Forum: define "compliant" and make the APIs the main interface

"Fully TM Forum compliant" needs a concrete, checkable meaning. Recommended definition for the plan:

1. **Open API conformance:** every exposed TMF API passes its TM Forum Conformance Test Kit (CTK) at a pinned major version (v4 or v5, decide per API), following TMF630 REST design guidelines. Aim for TM Forum Open API conformance certification of that set.
2. **ODA alignment:** package the platform as ODA Components with a component specification listing exposed and dependent APIs, so it fits the ODA reference architecture.
3. **Autonomous Networks alignment:** levels and loop stages per the AN framework (IG1218 series), intents per the intent ontology and TMF921, and the self-assessment report (§13.3) as evidence.

API coverage to add (current §13.2 has 639, 674, 642, 656, 628, 621, 921, 688):

| Area | Add | Why |
| --- | --- | --- |
| Catalogs | TMF634 Resource Catalog, TMF633 Service Catalog | Specifications for gNodeB/UPF/SMF and the edge service |
| Inventory | TMF638 Service Inventory (with 639) | Services built on resources; impact analysis |
| Ordering | TMF652 Resource Ordering, TMF641 Service Ordering | **Adding gNodeBs, UPFs, UEs through standard orders** instead of only the custom API |
| Activation | TMF702 Resource Activation and Configuration | Standard path for executing approved repair actions |
| Location | TMF673 Geographic Address, TMF675 Geographic Location (with 674) | Coordinates for the map |
| Quality | TMF657 Service Quality Management, TMF649 Performance Thresholding | SLA/intent-adjacent thresholds |
| Identity | TMF632 Party, TMF669 Party Role, TMF672 User Roles and Permissions | Partner companies, operators, approvers (§13.9) |

Design implications:

- **Writes through TMF APIs:** §13.2 currently keeps inventory edits and actions off the TMF APIs. For compliance and partner interoperability, adds/moves should be TMF652/641 orders, and harness proposals should become TMF702 activation requests (or orders) whose states carry L3 approval (`acknowledged → awaitingApproval → inProgress → completed/failed`). Fault injection stays on the platform's own admin API.
- **Harnesses can use TMF APIs as well as MCP:** many vendors' AIOps products already speak TMF642/656/639. Offer both: MCP for agent frameworks, TMF APIs for OSS-style products.
- **Data model alignment:** map entities to 3GPP NR NRM classes (TS 28.541: `GNBDUFunction`, `GNBCUCPFunction`, `NRCellDU`, `AMFFunction`, `SMFFunction`, `UPFFunction`) and represent them as TMF639 resources with `resourceCharacteristic`, `resourceRelationship` and `place`.
- **Move the TMF layer much earlier** (it is Milestone 9 now): partners will integrate through it, so it belongs right after the managed core and before the expo GUI.

Confirm current API numbers, names and versions against the TM Forum Open API table when this is built; a few (e.g. AI/ML-related APIs) are evolving.

### 3. Data model gaps

- SMF↔UPF control and per-region UPF selection (open since Milestone 1).
- Host/placement entity (above).
- `ServiceSpecification`/`ResourceSpecification` entities to back the catalogs.
- UE block as an explicit deployable entity (it exists only in orchestrator code).
- Keep the internal model, but generate TMF639/3GPP NRM views from it rather than inventing a second model.

### 4. Scale (goal 5) across hosts

- Estimate per-element footprint now (gNodeB, UE block of 100, UPF, SMF, AMF, MongoDB) and size hosts from it; confirm by the measured ramp. At national scale expect roughly 1,000 gNodeB containers, ~100–200 UE-block containers, 100–200 UPFs, plus regional cores: about 1,500 containers.
- Plan the core per region (AMF/SMF/NRF/SCP per region; one MongoDB/UDR or one per region) so a second VM can take a region or a set of C-RANs.
- Parallel rollout: the current serial reconcile would take hours; plan per-host parallel waves with registration pacing.

### 5. Outside companies and plug-and-play (goal 6)

The contract and conformance kit are good; the plan needs a **partner programme**:

- **Partner onboarding:** self-service registration, sandbox credentials, documentation portal, sample harness in Python and TypeScript, the conformance kit runnable against recorded fixtures before they touch the live lab.
- **Isolation:** per-partner tenants, tokens, rate limits, and data separation; one partner cannot see another's incidents, findings or scores.
- **Remote access:** partners' harnesses will run in their own clouds. The console is loopback-only today; plan a TLS gateway with per-partner credentials, and an outbound-only option (partner pulls incidents) for venue networks.
- **Arena mode:** scheduled rounds where several harnesses face the same seeded fault schedule on identical network state (sequentially or on cloned C-RAN groups), a live leaderboard, and post-round reports. Define scoring rules and publish them to partners in advance.
- **Fairness and safety:** fixed budgets, the prompt-injection suite (§13.7), and L4 only for actions certified on the platform, never on a partner's say-so.
- **Legal/commercial:** participation terms, data handling, logo use. Not engineering, but on the critical path for an expo.

### 6. Expo GUI

The plan's console is functional, not a showpiece. Add a **show mode** section:

- Wall-display layout (4K, dark theme), large type, no small controls; separate operator console on a second screen.
- 3D map: extruded load hexagons, arcs for N3/N6, animated packets, fault "shockwaves", camera fly-to on incidents, smooth zoom national → metro → site.
- **Storylines / autopilot:** scripted demo sequences (fiber cut in Dallas, UPF failure in Chicago, slow-burn degradation, energy saving at night) that run unattended in an attract loop and can be triggered from a presenter remote.
- **Harness race view:** two or more harnesses side by side on the same incident, with live evidence pulses, findings and time-to-fix.
- TM Forum overlay: L3 vs L4 loop stages lighting up as the incident moves through awareness → analysis → decision → execution → intent.
- **Resilience:** runs fully offline at the venue (vendored map tiles, local models), a hot standby, and a recorded replay fallback that looks identical if the live lab fails.
- Performance budget on the actual expo hardware.

### 7. Data management layer

Generalise §11 into a **DataPlatform adapter interface** (ingest, prepare/transform, query, catalog, freshness) with a local default (DuckDB/Parquet), **Dell AIDP as the reference adapter for the expo**, and Databricks as the second. Keep transforms in engine-neutral SQL on open table formats (Iceberg/Delta). Make the data layer visible in the GUI (data flowing from the network into the platform, then into agent evidence) since it is a partner story.

### 8. Structure and sequencing

- 15 milestones with no expo cut line. Define the **expo critical path** and move everything else after it.
- Suggested critical path: (a) multi-host orchestrator with managed core, laptop + 2-node rehearsal; (b) TMF API layer incl. ordering/activation and CTK runs; (c) partner harness gateway, conformance kit, arena mode; (d) faults/chaos/assurance with L3/L4; (e) US map show mode with storylines; (f) Dell AIDP adapter; (g) server ramp to 100 C-RAN / 10,000 UEs. Slicing, energy saving, ITSM approvals and similar can follow the expo.
- The plan has been edited by different contributors (e.g. goal 3 narrowed in `4b24d72`); keep a change log at the top so scope changes are explicit.
- Several open checks (TMF versions, Swarm/overlay limits, UERANSIM multi-UE behaviour, Dell AIDP components) should be short spikes at the start, not discoveries mid-build.

## Milestone 2 · Orchestrator and dynamic elements

**Summary:** the core of Milestone 2 works: gNodeBs and UEs can be added to the running lab from the API, and one expansion (`anl4-gnb-expo-1`, its UE block and probe) is up. It covers less than §6 of the plan, and one Milestone 1 issue is now a live bug.

### What works

- **Reconciler:** desired-vs-actual by Docker labels, removes unwanted resources, rolls out in waves, and waits for real readiness: NG Setup on the gNodeB, then every UE passing its probe.
- **UE blocks:** up to 100 consecutive IMSIs per `nr-ue -n` process. Subscribers are written to Open5GS before UEs start and deleted when a block is removed.
- **Probe fleet:** one process per UE block probes every `uesimtunN` tunnel, replacing the per-UE `docker compose exec`.
- **Recovery:** reconcile runs again after console restart; containers use `unless-stopped`. Deployment status is stored without bumping the desired-state revision.

### Bug to fix first

**gNodeB IDs collide.** Milestone 1 item 3 was not fixed. The rendered config uses `nci: 0x0000003e9` with `idLength: 32`. UERANSIM derives the gNodeB ID from the top `idLength` bits of the 36-bit NCI (`nci >> 4`), so ID 1001 becomes 62. Expansion IDs 1001–1015 all map to 62, so a second expansion would present the same Global RAN Node ID to the AMF as the first.

- **Fix:** `nci = (gnb_id << (36 - idLength)) | cell_index` in `anl4/orchestrator/render.py`, `anl4/orchestrator/expansion.py` and `anl4/domain/scenario.py`, and add `idLength` to the `GNodeB` model.
- **Confirm:** add a second expansion and check both gNodeBs stay connected at the AMF.

### Missing compared with the plan

1. **Only the RAN is orchestrated.** gNodeBs, UE blocks and probes are managed. AMF, SMF, UPF, N6 router and edge app remain fixed Compose services. The reconciler ignores UPF and SMF entities in the inventory, so UPFs or SMFs can't be added yet. This is the biggest gap before per-C-RAN UPFs are real.
2. **Today's lab is not `dev-small.yaml`.** `dev-small` still generates a New York C-RAN with 2 gNodeBs that are never deployed, while expansions create a separate Dallas "live" region (`region-live`, `cran-live`). Loading `dev-small` and expanding leaves two networks in the inventory, one of them fictional.
3. **The address plan doesn't match what's deployed.** N2 and N3 run on the flat Compose core network using a hard-coded range `10.203.10.160–239` (`docker_driver.free_core_ip`). UE addresses come from the UPF's `10.45.0.0/16`, not the inventory's `10.80.0.0/12` pool. Only fronthaul uses the inventory's address plan. Real addresses are recorded per entity, but the address plan describes a different network.
4. **No telemetry bus.** Telemetry is an in-memory deque of 120 samples (`runtime.deployment_telemetry`), with no event schema, bus or sinks. The plan puts the bus in Milestone 2 so Milestone 7 (Databricks / Dell AIDP) can build on it. Logs, Docker events and link state (`ip route`, `tc`) aren't collected.
5. **Expanded UEs aren't watched for faults.** `console.monitor()` still uses `lab.snapshot()` for the three Compose UEs only, so a fault behind an expanded gNodeB never opens an incident. Strictly Milestone 3, but it's where Milestones 2 and 3 meet.
6. **Failures aren't recorded on the element.** Any exception fails the whole job, and affected elements stay `starting`. The plan calls for `deployment.status = failed` with a reason. One bad gNodeB also stops the rest of the wave.
7. **Rollout is serial.** Waves group the work, but inside a wave each gNodeB waits up to 45 s for NG Setup and 90 s for probes, one after another. Fine within the 60-gNodeB / 2,000-UE cap; hours at national scale.
8. **NF metrics may never load.** `collectors/live.py` reads `http://<core-ip>:9090/metrics`, but `lab/core.sh` doesn't enable the Open5GS metrics server. If the image's stock config listens on a loopback address, these readings will always be `unavailable`. Check one telemetry sample.

### New design issues

- **Observed state can overwrite desired state.** `InventoryStore.set_deployment` reads an entity's payload, sets `deployment`, and writes the whole payload back without a lock or revision check. A concurrent `PUT /api/inventory/{id}` can be silently undone. Deployment status also travels in export/import, so an imported file can restore stale `ready` statuses. Keep observed deployment state in its own table or column.
- **The plain inventory API bypasses the orchestrator.** `PUT` and `DELETE /api/inventory/{id}` can change managed gNodeBs and UEs without triggering a reconcile, and edits aren't blocked while one is running.
- **Status checks are heavy.** Every `GET /api/deployments` and every 10-second telemetry sample inspects all managed containers and runs `nr-cli` inside each gNodeB. Fine now; heavy at hundreds of gNodeBs.
- **Expansions depend on the original lab.** Provisioning copies subscriber `999700000000001` as a template, and the probe fleet relies on the hard-coded edge address `10.203.30.10` in `lab/probe.py`.
- **No UI.** Expansion is API-only. That matches the plan (UI is Milestone 6), but worth noting for demos.

### Suggested order before Milestone 3

1. Fix the NCI encoding; add a second expansion to confirm.
2. Move observed deployment state out of the desired record; refuse plain-API edits to managed entities during a reconcile.
3. Record failures per element and continue the rest of the wave.
4. Make `dev-small` describe the real Compose lab with its real addresses, so there is one source of truth.
5. Bring the UPF (then SMF) under the orchestrator so per-C-RAN UPFs are real.
6. Add the telemetry event schema, bus and a Parquet sink.
7. Commit Milestones 1 and 2.

## Milestone 1 recommendations: status after Milestone 2

| # | Recommendation | Status |
| --- | --- | --- |
| 1 | `/30` fronthaul too small for Docker | **Fixed**: `/24` from `10.96.0.0/11` |
| 2 | One Docker network per cell site (~1,200 at national scale) | Not fixed: still per cell site, now real Docker networks |
| 3 | NCI must encode the gNodeB ID | **Not fixed**: now a live bug (above) |
| 4 | Second SMF and AMF never used | Not fixed: generator links only `-1` |
| 5 | Per-SMF UPF selection | Not fixed: one global policy, ignored by deployment |
| 6 | `dev-small` should describe today's lab | Worked around with "live" expansion entities, not fixed |
| 7 | Each edit re-validates the full inventory (~2.2 s at national scale) | Not fixed |
| 8 | National YAML import ~13 s in one request | Not fixed |
| 9 | `created_at` differs on every generation | Not fixed |
| — | Smaller items below | Unchanged |

## Milestone 1 · Data model and inventory API

**Summary:** meets the exit test. The national scenario generates 100 C-RAN sites, 1,005 gNodeBs, 10,000 UEs and subscribers, and 1,360 non-overlapping subnets, deterministic for seed 42; YAML round-trips; tests passed at review time.

### What's good

- Typed entities with reference validation by kind (a UPF list can't point at an SMF), uniqueness of gNodeB IDs, cell IDs and IMSIs; the §13 entities are already present.
- Safe writes: `If-Match` revisions with 409 on conflict, `BEGIN IMMEDIATE` locking, a change log, and 422 when deleting something still referenced.
- Subnet assignments are kept across edits, so additions don't renumber existing elements.
- Census 2024 metro data, sourced in the README and usable offline.
- Synthetic IMSIs line up with the live lab (`sub-00001` = `999700000000001`).
- Inventory is desired state only; no Docker side effects. `local_write` moved to a shared module.

### Fix before Milestone 2 (as reviewed)

1. `/30` fronthaul subnets leave no room for the Docker gateway plus two containers. Use at least `/29`.
2. One network per cell site means ~1,210 Docker bridge networks nationally. Group fronthaul per C-RAN and model cuts with `iptables`, or prove 1,200 bridges on the server.
3. NCI doesn't encode the gNodeB ID: use `nci = (gnb_id << (36 - idLength)) | cell_index` and model `idLength`.
4. `smf_per_region: 2` creates `smf-*-2` but every N4 link goes to `smf-*-1`; every N2 link goes to `amf-*-1`.
5. A single global UPF selection policy doesn't express `distributed-per-cran`; each SMF needs the UPFs it controls.
6. `dev-small` doesn't describe today's lab (New York, 2 gNodeBs, 10.64–10.80 vs 1 gNodeB, `10.203.x`, `10.45.0.0/16`). Decide whether the lab moves to the new plan or `dev-small` pins existing addresses.

### Performance at national scale (measured at review time)

7. Each single create/update/delete re-parses and re-validates all ~23,000 entities: ~2.2 s per edit with the write lock held. "Add 500 UEs" via the API would take ~18 minutes. Needs a bulk endpoint and validation limited to the changed entity and its references.
8. National YAML import ~13 s plus ~3 s to store, in one request; export is 10.4 MB. Needs progress or a background job in the UI.
9. `created_at` changes on every generation, so same-seed runs aren't byte-identical.

### Smaller points

- One SRLG per metro makes a "fiber cut" take out a whole city; groups of 2–4 cell sites would be more realistic.
- Subnets freed by a delete can be reused immediately; a short hold would avoid clashes with stale containers.
- UE pools are `/24` per UPF/DNN (254 UEs); current max is 140 per UPF, but nothing checks it.
- `update` allows an entity to change kind under the same ID.
- IDs `summary`, `export`, `schema`, `changes` can be created but not fetched by `GET /api/inventory/{id}`; reserve them.
- Import reads the whole body into memory before checking the 40 MB limit.
- `User` and `Role` probably belong in a separate store when Milestone 8 arrives.
- `Intent.expectations` is an untyped `list[dict]` (fine as a placeholder).
- `console.py` still imports the unused `Request`.
