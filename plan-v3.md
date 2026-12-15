> **Superseded by [plan-v4.md](plan-v4.md).** Kept for history only.

# AutoNet Arena — Consolidated Plan, Status and Review

**Status:** working document · 2026-12-11
**Supersedes:** `plan-v2.md` (design) and `review.md` (review log) as the single source of truth for *status and next work*. The two originals remain in the repo for history; do not edit them further except to append historical review entries.
**Audience:** the operator/owner, Codex or Claude agents doing the work, and any partner engineer reading the plan for the first time.

How to use this document: §0–§3 tell you where the project is. §4 is the condensed requirements/architecture. §5 is the detailed, sequenced execution plan with acceptance criteria. §6 lists decisions that block work. §7 is the verification evidence.

---

## 0. Executive summary

AutoNet Arena (repo package `anl4`) is a real 5G assurance lab: Open5GS, UERANSIM, per-UE HTTP probes and real Docker faults, with an agent harness (Deep Agents today) and an operator console. The v2 plan turns it into a configurable, multi-host, TM Forum-aligned platform and expo demonstration.

**Where we are, verified:**

- Milestones **0 and 1 are complete**. Milestone **2's laptop scope is complete**; its multi-host part is deferred by decision D20: a managed Open5GS core, dynamic RAN expansion, lab profiles and a deployments API exist. A scenario plus profile now generates, places and deploys the inventory-derived lab; live add/append/remove changes reconcile it; the laptop acceptance passes 8/8, incident detection and stop/recover reconvergence work. The multi-host reconciler, node agent and 2VM scale-out move to the scale phase.
- Milestone **4 is complete for the single-region managed lab**: the managed fault-scenario runner and **35 scenarios over 22 mechanisms**, the seeded chaos scheduler + answer key over all 22 catalog mechanisms, LCA symptom correlator + multi-incident store, executor with verification/rollback, L3/L4 policy + kill switch, audit, evaluation and the console assurance panel. The exit criteria pass end to end via `deploy/m4_acceptance.py`. Multi-region live correlation is deferred to the scale-out milestone (D20); the TM Forum CTK belongs to M3.
- Milestone **3 (TM Forum) has a live tier-1 facade**: TMF639 resources, TMF642 alarms, TMF656 problems, TMF652 orders and TMF688 hubs, with TMF630 behaviour and minimal TMF634/673/675. TMF652 orders drive the managed change service end to end. The CTK has not been run; milestone 5 is in progress.
- Milestone **5 is complete to its core scope**: harness contract v1, the HTTP + MCP tool gateway, `rules`/`deepagents`/`remote` adapters, registry, A/B replay, run ledger, users/roles and the partner portal. The live investigation still uses the v0 Deep Agents path; wiring the picker and push events remain. Milestone **6 is complete**: the React/Vite console at `/app/` has the polished US map, click-to-add through TMF652, incident/deployment/harness/inventory tabs, an embedded Configuration tab, role-gated write sessions and a measured 122.6 fps at national inventory size; the optional basemap is configurable through `VITE_BASEMAP_TILES`, `VITE_BASEMAP_STYLE_URL` or `VITE_PMTILES_URL` (no tile archive bundled). Milestone **7 (expo show app) is complete**: a `/show` wall and `/show/director` with four storylines (golden path, L3-vs-L4, harness race, storm), real fault injection and approvals, per-step recording and Docker-free replay, an attract loop, a hot-standby launcher and **165 fps at 4K** measured. Milestones 8–13 have not started.
- **Unit tests: 164 pass, 1 Docker integration test skipped.** The fault scenarios run against a live managed lab.
- All 15 new protocol/capacity faults now have **recorded passing runs** (2026-12-10 and 2026-12-11). `n3-packet-reordering` was the last gap and passed on 2026-12-11 with out-of-order evidence `[1, 4, 2, 5, 3, 6]`; `subscriber-key-mismatch` was re-run to completion with 8/8 recovery. The 15 have not yet been run as one single suite pass, but each passes individually and the lab is 8/8 healthy.

**Verdict on `plan-v2.md`:** the design is strong, especially the harness seam, the multi-host §6 design and the answer-key/evaluation principle. But it is a specification, a status tracker and a work order all in one; it had drifted from the tree; and its 13-milestone, no-cut-line scope is not deliverable before an expo without a cut decision. This document fixes the drift and adds the missing execution plan.

**Do next, in order:** (1) finish and record the 15-scenario verification and commit the slice; (2) close the four Phase A must-fixes; (3) finish Milestone 2 end to end (profiles → placement → drivers → reconciler → managed core → change service → node agent → laptop/overlay/2VM acceptance); (4) then pick TM Forum tier 1 versus assurance as the next value slice — see §5.9.

---

## 1. Assessment of `plan-v2.md`

### 1.1 What the plan does well

1. **The agent seam is right.** The harness contract, the read-only tool gateway, "the harness can only propose", and "the answer key never leaves the platform" are the correct architecture. It is the one decision that survives every later milestone.
2. **Real elements at every size.** No simulators, one code path, scenario (what) separated from deployment profile (where). The §6 redesign is now concrete: hosts, pods, placement, drivers, staged reconcile, readiness per layer, node agent.
3. **The data model is rich and useful.** Entities cover regions → core/C-RAN/cell sites → gNodeBs/cells/NFs/UPFs/data networks/edge/links/subscribers/UEs/blocks, with a deterministic address plan. It maps cleanly onto TM Forum resource models later.
4. **Faults are real and scoreable.** The catalog is one source of truth; injections have a reset path; the answer key makes harnesses comparable and makes "was the agent right?" measurable.
5. **TM Forum is treated as a first-class external interface**, not a cosmetic façade, including order-based writes and `held` for L3 approvals.
6. **Productization rules are explicit** (naming, theme, configuration through the UI, packaging, versioning, documentation, licences).
7. **The expo is treated as a product**, not just a demo: storylines, director mode, recording/replay, offline packaging, hot standby.

### 1.2 Where the plan falls short

| # | Weakness | Consequence |
| --- | --- | --- |
| 1 | **It is too long and mixes genres.** 1,252 lines containing architecture, milestone tracker, review instructions and status. | Readers cannot tell what is decided, what is built and what is next. Status drifts silently (it did). Fix: this document. |
| 2 | **15 milestones with no cut line.** | No honest answer to "what ships if the expo is in 8 weeks?". Every milestone is "must". Fix: §5.10 gives explicit cut lines. |
| 3 | **Capacity is assumed, not measured.** 100 C-RAN / 10,000 UEs on one 512 GB host is a target, not a result. | The design may pass on the laptop and fail at scale. Fix: M2 spikes and M8 ramp with measured footprints, and a go/no-go before M6/M7. |
| 4 | **TM Forum "fully compliant" is undefined.** No pinned API versions, no CTK target, no statement of which pillars count. | Goal 3 cannot be declared done or scheduled. Fix: pin versions and a CTK exit test at the start of M3. |
| 5 | **Security and access arrive late (M10).** | The server cannot be shared with partners until M10, but partners are needed for M5 and the expo. Fix: move a minimal auth/roles slice into M5, keep two-person approval for M4. |
| 6 | **Multi-host was narrowed in one edit** ("start on one VM; add a second only when measured"), then §6 was rewritten to restore it. | The tree and the plan disagreed. Fix: §4.5 is now the single multi-host design; M2 exit criteria include the 2-VM step. |
| 7 | **Testing strategy is thin.** 18 unit tests for this system; no CI config in the repo; integration is a manually gated suite. | Regressions and flaky faults are found late, on the demo machine. Fix: Phase 0.4 CI + guard tests; M2 unit test list in §5.2.10. |
| 8 | **Licensing is a footnote.** Open5GS AGPL-3.0, UERANSIM GPL-3.0, MongoDB SSPL. | Commercial distribution or a partner demo can create legal exposure. Fix: a licensing review before any external distribution; separate unmodified images; About page. |
| 9 | **The plan does not say what "demoable" means.** | Work can continue on internals while nothing runs end to end. Fix: every phase below has an observable acceptance test. |
| 10 | **The expo critical path (2→3→4→5→6→7) is aggressive.** TMF tier 1 before a map/console means the most visible work lands last. | Risk of a strong backend and a weak show. Fix: consider the alternate sequence in §5.9. |

### 1.3 Goal-by-goal verdict (from the plan's own goals)

| # | Goal | Plan coverage | Verdict |
| --- | --- | --- | --- |
| 1 | Laptop → one or more VMs, same code | §6 profiles/hosts/placement/drivers (rewritten 2026-12-10) | **Design now covered; not built.** M2 gate. |
| 2 | Agent framework separated from the lab | §3 rules, §10 contract, import boundary; M0 done | **Covered.** Guard test exists. |
| 3 | TM Forum APIs, "fully compliant" | §13.2, 8 APIs, mostly read-only, M3 | **Gap:** late, partial, no conformance target. |
| 4 | Data model incl. C-RAN/UPF options | §5, UPF modes, address plan | **Mostly covered;** not 3GPP NRM-shaped; SMF↔UPF control now modelled. |
| 5 | 100 C-RAN / 10,000 UEs | §6.11 ramp, M8 | **Partly:** assumed, not measured; no multi-host capacity plan yet. |
| 6 | Plug-and-play harness, outside partners | §10, MCP, remote, conformance kit, A/B | **Technically covered; operationally not** (onboarding, isolation, contest flow). |
| 7 | US map with coordinates | §12.1–12.2 | **Covered.** |
| 8 | Animation on the US map | §12.1 | **Covered.** |
| — | Expo showpiece | §12.3 | **Gap:** no director page, partner programme or offline fallback built. |
| — | Data management layer | §11 | **Covered as design;** Dell AIDP is the reference, Databricks optional. |

### 1.4 What we keep, and what changes

**Keep:** the harness contract and import boundary; real containers; the inventory/revision model; the answer key and evaluation; the fault catalog as one source of truth; scenario/profile separation; TM Forum as the external write path; the productization rules; the theme/branding.

**Change:** single source of truth for status (this document); explicit cut lines; measured capacity gates; CI and guard tests; a minimal auth slice earlier; licensing review before external distribution; and a re-check of milestone order against the expo date.

---

## 2. Consolidated review findings

Status legend: **Fixed** = verified in the tree · **Open** = still true · **Verify** = believed fixed but not re-checked in this pass · **Deferred** = accepted for a later milestone.

### 2.1 Product Phase A (rename, theme, live UE fleet, deployments)

| # | Finding | Status |
| --- | --- | --- |
| A1 | WebSocket recomputes the full fleet snapshot per client per tick (0.5 s): full SQLite read, deep copy, diff. Two browsers double the work; not viable at scale. | **Open** — needs one producer task + cached inventory by revision + delta broadcast. |
| A2 | Probe results are zipped to UE IMSIs positionally; a missing tunnel shifts the mapping and blames the wrong UEs during a fault. | **Open** — join on IMSI or tunnel IP via `nr-cli`/PDU session. Add a missing-tunnel test. |
| A3 | The live-edit API re-adds the laptop-only gates (`us-dev-small`, 60 gNodeBs / 2,000 UEs). | **Open** — must be replaced by the M2 change service and placement budget, not wrapped. |
| A4 | The UE view is one full-width row per UE, not a grouped tile grid; ~4 UEs visible at 1080p. | **Confirmed open** (`web/ues.js`, `web/ues.css`). |
| A5 | UE naming is inconsistent ("UE-00001" vs "Dynamic UE 100001"). | **Open** (cosmetic). |
| A6 | Every C-RAN shows `cran-live`; UE host shows "Unknown". | **Open** until placement/hosts exist; hide empty fields meanwhile. |
| A7 | Appending UEs creates many containers; block IDs are positional. | **Open** — allocate per-gNodeB IMSI ranges; key blocks by first IMSI. |
| A8 | gNodeB stack is a small scroll box; expo must never scroll. | **Open.** |
| A9 | `versioned_document()` leaves a bare `BEGIN` transaction. | **Verify** — use explicit commit/rollback. |
| A10 | WebSocket has no authentication (Origin check only). | **Open** — bind to the login session once auth exists. |
| A11 | Native `window.confirm` dialogs. | **Deferred** to the React console. |
| A12 | Text 0.65–0.78 rem is too small for the expo wall. | **Deferred** to the show app. |

### 2.2 Milestone 1 (inventory/data model)

| # | Finding | Status |
| --- | --- | --- |
| M1.1 | `/30` fronthaul subnets too small for Docker. | **Fixed** (`/24`). |
| M1.2 | One Docker network per cell site (~1,200 nationally). | **Fixed for the laptop:** one fronthaul network per C-RAN; national grouping still to verify. |
| M1.3 | NCI did not encode the gNodeB ID. | **Fixed** (`nci = gnb_id << (36 - id_length)`, validated and migrated). |
| M1.4 | Second SMF/AMF generated but every link points at `-1`. | **Open** (moot until NFs are managed). |
| M1.5 | Single global UPF selection policy; SMF does not list its UPFs. | **Open** — model `controls_upf_ids` in M2. |
| M1.6 | `dev-small` did not describe the running lab. | **Fixed for the laptop** (real Compose addresses). |
| M1.7 | Every edit re-validates ~23k entities (~2.2 s) with the write lock held. | **Open** — bulk endpoint + validation limited to the changed entity/references. |
| M1.8 | National YAML import ~13 s + store in one request (10.4 MB export). | **Open** — background job with progress. |
| M1.9 | `created_at` changes on every generation; same seed not byte-identical. | **Open.** |
| M1.10 | Smaller items: one SRLG per metro, subnet reuse immediately, `/24` UE pools with no capacity check, kind changes on update, reserved IDs, body read before size check, untyped `Intent.expectations`, unused `Request` import. | **Open** unless otherwise noted. |

### 2.3 Milestone 2 (orchestrator and managed core)

**Fixed since the first M2 review:** gNodeB ID collision; observed state overwriting desired state (separate `DeploymentRecord`); plain inventory API bypassing the orchestrator; one failure stopping the wave (per-element `failed` + `blocked_by`); one network per cell site → per C-RAN; `dev-small` for the laptop; telemetry event schema and Parquet sink (partly); managed incident tracker (partly); small deployments panel.

**Still laptop-only / open:**

| # | Finding | Status |
| --- | --- | --- |
| M2.1 | The reconciler refuses anything but the laptop scenario; managed AMF/SMF/UPF deployment is not implemented. The core is still Compose. | **Open** — the central M2 gap. |
| M2.2 | One Docker host, local bridge only; no `Host` entity, placement, overlay/macvlan/ipvlan. | **Open.** |
| M2.3 | Hard-coded lab IDs (`core-region-live`, `edge-live`, `nf-*-live`), core IP offsets 160–239, subscribers cloned from `999700000000001`, fixed 60/2,000 limits. | **Open.** |
| M2.4 | Configuration split across scenario YAML, env vars read at import time, and a separate host-prep script. | **Open** — one `DeploymentProfile` per §4.5. |
| M2.5 | Multi-VM documented, not built. | **Open** — M2 exit step 2. |
| M2.6 | The VM profile reserves `172.17.0.0/16`, forcing every host to move Docker's default bridge. | **Open** — use a dedicated non-Docker range. |
| M2.7 | Rollout is serial (45 s NG Setup + 90 s probe wait per gNodeB). | **Open** — parallel per host, paced per AMF. |
| M2.8 | Managed incidents live in a separate tracker; the main incident flow and the agent never see them. | **Open** — connect in M4. |
| M2.9 | Status checks are heavy (inspect all containers + `nr-cli` on every poll/sample). | **Open** — node-agent cache. |
| M2.10 | Address plan does not match deployed addresses (Compose core vs inventory). | **Partly fixed for the laptop;** full fix comes with the managed core. |
| M2.11 | Expansions depend on the original lab and a hard-coded edge address. | **Open** — removed by the change service/node agent. |
| M2.12 | NF metrics may never load if the metrics server is not enabled. | **Verify** — render `metrics.server` for AMF/SMF/UPF/PCF; check one sample. |

### 2.4 UI review (expo page + operator console, 2026-12-09)

The pages are still built for a single-subscriber Compose story: no US map, no sites/C-RAN/UPF structure, no hosts, no scale, no login/roles, no approval queue, no TM Forum level selection, no harness picker. The RAN expansion strip contradicts the rest of the page and draws gNodeBs in series. The two pages are near-duplicates. Keep the dark expo visual language, the incident progression strip, the logical topology (as the site drill-down), the scorecard, the agent checklist, pause/full-screen, and the subscriber inspector. Rebuild the topology from data, add grouping/search/filtering, and separate the console from the show app.

**Status:** this is M6/M7 work and is correctly deferred; do not spend more time polishing the current pages beyond the Phase A fixes.

### 2.5 Verification gaps

1. The 15 advanced scenarios each pass individually, but have not yet been run in one single clean suite pass; do that once for the record.
2. `n3-packet-reordering` passed on 2026-12-11 after a fresh lab redeploy (evidence `[1, 4, 2, 5, 3, 6]`); keep the result in the record.
3. The integration suite aborts at the first failure and depends on a healthy lab; use per-scenario processes for diagnosis, one suite run for the record.
4. The legacy Compose lab currently has `pcf`/`udr` restarting and `amf` unhealthy (13 h uptime). Verify it independently before demonstrating the four legacy scenarios.
5. The fault suite mutates a shared lab; keep the console scenario runner idle and restore 8/8 between runs.

---

## 3. Current implementation status (evidence)

### 3.1 What exists in the tree

| Area | Built today | Notes |
| --- | --- | --- |
| Domain/inventory | Typed entities, revisions, If-Match, bulk edits, change log, national generator, address plan, lab-profile store | M1 |
| Harness | Contract v0 + v1, runner, Deep Agents adapter, `rules` adapter, conformance kit, HTTP/MCP tool gateway, import-boundary test | M0/M5 |
| Managed lab | `scenarios/deployments/managed-laptop.yaml`; 11 Open5GS NFs + Mongo, 2 sites, 2 UPFs, 3 cells, 8 UEs, probes | single Docker Engine |
| Orchestrator | Reconcile/expansion for managed containers, per-element failures, deployment state, telemetry | single-host, laptop-scoped |
| Faults | Catalog (22 mechanisms), 7 base + 15 advanced injectors, scenario library (35), answer keys, evidence scoring | integration suite gated |
| Assurance | Managed incident tracker, thresholds, telemetry bus (memory + Parquet) | not the full detector/correlator |
| API/console | FastAPI + vanilla JS console, inventory/deployments/lab-profiles/fault-scenarios/live APIs, LAN access | not React yet |
| Web | Console, expo, topology, UEs, deployments, configuration page (`/config.html`: settings, lab profiles, fault library) | no US map |

### 3.2 Tests

`python -m unittest discover -s tests` → **18 tests, 18 OK, 1 skipped** (`ManagedFaultIntegration`, gated by `ANL4_MANAGED_FAULT_TESTS=1`). No CI configuration exists yet.

### 3.3 Fault library and verification

Library: **35 scenarios / 22 mechanisms**.

- `scenarios/faults/managed-laptop.yaml` — 20 impact scenarios over 7 mechanisms (fibre, UPF, gNodeB, edge, N3 blackhole, N6 route, return route). Scoring: `impact-and-recovery`.
- `scenarios/faults/protocol-and-capacity.yaml` — 15 single-mechanism scenarios. Scoring: `evidence-and-recovery`, expected `protocol-or-resource-signal`.

| Scenario | Mechanism | Recorded result |
| --- | --- | --- |
| n2-association-loss | n2-sctp-loss | **Pass** (2026-12-10) |
| n4-association-loss | n4-pfcp-loss | **Pass** (2026-12-10 and 2026-12-11) |
| n3-path-mtu | n3-mtu-mismatch | **Pass after fix** (2026-12-10 recheck; 2026-12-11) |
| nrf-service-outage | nrf-down | **Pass** (both days) |
| udr-service-outage | udr-down | **Pass** (both days) |
| ausf-service-outage | ausf-down | **Pass** (both days) |
| pcf-service-outage | pcf-down | **Pass** (both days) |
| subscriber-missing | subscriber-deprovisioned | **Pass after fix** (recheck; 2026-12-11) |
| subscriber-key-mismatch | wrong-subscriber-key | **Pass after fix** (2026-12-10 recheck); **re-confirmed** 2026-12-11 with 8/8 recovery |
| unserved-tac | tac-not-served | **Pass after fix** (2026-12-10 recheck) |
| upf-throttle | upf-cpu-starved | **Pass** (2026-12-10) |
| ue-address-capacity | ue-pool-exhausted | **Pass** (2026-12-10 recheck, detect ~35 s) |
| n3-duplicate | n3-reorder-duplicate | **Pass** (2026-12-10) |
| n3-packet-reordering | n3-reorder | **Pass** (2026-12-11; replies `[1, 4, 2, 5, 3, 6]`) |
| regional-registration-storm | registration-storm | **Pass** (2026-12-10) |

Evidence files (gitignored): `.anl4-runtime/advanced-checks.jsonl`, `.anl4-runtime/advanced-rechecks.jsonl`, `.anl4-runtime/logs/*.log`.

### 3.4 Milestone status

| Milestone | Status |
| --- | --- |
| 0 Reorder/contract | ✅ done |
| 1 Inventory/data model | ✅ done (performance items open) |
| 2 Multi-host orchestrator + managed core | ✅ **laptop scope complete** (inventory → design → deploy → change → recover → down; 8/8). Multi-host reconciler, node agent and 2VM scale-out deferred to the scale phase (D20). |
| 3 TM Forum tier 1 | 🚧 partial: live tier-1 facade (639/642/656/652/688 + 634/673/675, TMF630); console managed edits use TMF652; resource and alarm PATCH; **conformance-lite against the published v4 schemas: 28 pass / 2 gap / 0 fail**, with Cell and UPF resources schema-valid and related. CTK still pending; the 2 gaps are resource create/delete. |
| 4 Faults/chaos/assurance/L3-L4 | ✅ **complete for the single-region lab**: all 22 mechanisms, assurance core/API, L3/L4, scorecards, persistence, production rollback, probe correlation; `deploy/m4_acceptance.py` passes. Multi-region live is deferred to scale (D20); CTK is M3. |
| 5 Harness + partner portal | ✅ core complete: contract v1, HTTP+MCP gateway, `rules`/`deepagents`/`remote` adapters, registry, A/B replay, partner portal + users/roles. Remaining: wire the live investigation to the registry picker; push event streaming. |
| 6 React console + US map | ✅ complete: React/Vite console at `/app` with the polished US map, TMF652 add, incident/deployment/harness/inventory tabs, embedded Configuration, role-gated writes (operator/admin vs viewer/partner) and **122.6 fps** at national size. Optional tile basemap via env; no archive bundled. |
| 7 Expo show app | ✅ complete: `/show` wall + `/show/director`, four storylines (golden path, L3-vs-L4, harness race, storm), real injection/approval/replay actions, recording and replay without Docker, attract loop, hot-standby launcher, **165 fps at 4K** measured. 8-hour soak not run. |
| 8 On-prem scale-out | not started |
| 9 Data platform | not started |
| 10 Access and operations | 🚧 partial: users/roles and the partner portal (M5), kill switch and **two-person approval** are live. Slack/Teams/ServiceNow change records and maintenance windows remain. |
| 11 TMF tiers 2–3 + intents | not started |
| 12 Agent extensions | 🚧 partial: post-incident reports (signed SHA-256 digest) and runbook memory (curated + learned) are live and end the show scenes. Multidomain harness, prompt-injection faults and OTel tracing/cost remain. |
| 13 Service realism/use cases | not started |

---

## 4. Consolidated architecture and requirements

This section condenses the durable design in `plan-v2.md`; it is not a copy. Where it says **[built]** the tree has it; **[partial]** or **[planned]** means it does not fully.

### 4.1 Goals

1. Configurable: a small number on the laptop; the same code on one or more VMs.
2. Agent framework separated from the lab: one versioned contract; any harness plugs in.
3. TM Forum-compliant external APIs, with writes through orders.
4. A real data model: regions, core/C-RAN/cell sites, gNodeBs, cells, NFs, UPFs, data networks, edge apps, links, subscribers, UEs; every element really running.
5. 100 C-RAN / ~10,000 UEs, measured.
6. Plug-and-play harnesses, including partner harnesses.
7. A detailed US map with placing by coordinates, and the existing animation on it.
8. A showpiece GUI for a major expo.
9. (Productization) AutoNet Arena as a product with UI-first configuration, packaging, docs and licensing.

### 4.2 Architecture (condensed)

```
Browser (console / show app)
   │ REST + WebSocket deltas
Platform API (FastAPI): inventory · deployments · faults · incidents · approvals · autonomy · harness registry · evaluation
   ├── Network domain: inventory · orchestrator (per host) · fault engine · collectors
   ├── Assurance: detector · correlator · incident store · autonomy policy · executor · answer key
   ├── Tool gateway: read-only tools (HTTP + MCP), propose-action only
   └── Harness runner: contract v1, adapters (deepagents, rules, remote, …)
Telemetry bus: memory ring (default) · Parquet/DuckDB · Kafka/Redpanda · Databricks · Dell AIDP
Node agent per host: collectors + fault injectors
Real containers on hosts 1..N: Open5GS NFs · UERANSIM gNB/UE · probes · N6 routers · edge apps
```

Invariants: the harness sees only the gateway and the incident contract; it can only propose; the executor re-checks preconditions and verifies; the answer key never leaves the platform; one code path at every size.

### 4.3 Package layout and import rules

`anl4/{domain, orchestrator, agent, faults, collectors, telemetry, assurance, tools, intent, tmf, assessment, knowledge, auth, integrations, care, usecases, harness/{contract,runner,adapters}, api}`; `web/` becomes a React/TypeScript workspace in M6; `lab/templates/`; `scenarios/` (what); `profiles/` (where); `deploy/`; `knowledge/runbooks/`.

Rules: `harness.adapters.*` imports only `harness.contract`; `domain` imports nothing above it; `api` wires everything; guard tests fail on Compose lookups, fixed lab IDs/addresses, `from_env()` outside the Docker driver, or scenario-name branches in orchestrator/collectors/telemetry/assurance.

### 4.4 Data model (condensed)

Shared fields: `id`, `name`, `kind`, `labels`, `admin_state`, `created_at`, `placement {host, pod}`, and observed `deployment` state in a separate table. Geo entities carry `location {lat, lon}`.

Entities: `Host`, `Region`, `CoreSite`, `CranSite`, `CellSite`, `GNodeB`, `Cell`, `NetworkFunction` (with `controls_upf_ids` for SMF), `UpfSelectionPolicy`, `DataNetwork`, `EdgeApp`, `Link` (with `srlg`), `Subscriber`, `UE`, `UeBlock`; later `Intent`, `Slice`, `MaintenanceWindow`, `CustomerTicket`, `Runbook`, `User`/`Role`.

Runtime state is streamed, not stored: NF/site/link oper state and metrics; UE RM/PDU/probe state.

Storage: SQLite/SQLModel for inventory, incidents, approvals, autonomy, audit and answer keys; Postgres for the server when needed. Address plan: deterministic per-network subnets, per-host `ip_range` on spanning networks.

### 4.5 Network domain

- **Scenario** = what: regions, core, C-RAN count, cell sites per C-RAN, UPF mode, UE count/placement. No host fields.
- **Profile** = where/how: `hosts[]` (name, Docker endpoint, `lab_nic`, CPU/RAM budget, roles), `network.driver` (`bridge|overlay|macvlan|ipvlan`), MTU, pools, placement policy, rollout batch size, UE attach rate.
- **Placement** assigns every deployable entity to a host/pod (`control`, `core-<region>`, `cran-<cran>`, `upf-<region>`) with policies `pack`, `spread-cran-pods`, `pinned`.
- **Drivers**: `HostDriver` (list/ensure/create/copy/start/remove/exec/image) and `NetworkDriver`. Single-host members → local bridge; spanning or forced → the profile's multi-host driver. Static IPs on every container, connect networks before start.
- **Reconcile**: plan diff → apply in staged order (networks → control → cores → C-RAN pods → gNodeBs → subscribers → UE blocks → probes), hosts in parallel, batches within a host, readiness per layer, `failed`/`blocked`/`unreachable`, idempotent, reverse-order removal.
- **No bind mounts**: render configs and copy them into the container; `config_hash = rendered files + image digest + attachments`.

### 4.6 Faults and chaos

22 real mechanisms (7 impact + 15 protocol/capacity), one catalog, target by element/site/C-RAN/region/random, reset via reconcile. Scenarios compose one or more faults with timing and scoring. Chaos scheduler: seeded, Poisson arrivals, weights, `max_concurrent`, blast-radius cap, protected entities, auto-clear, storm mode. Answer-key ledger hidden from tools. Host isolation is the multi-host fault.

### 4.7 Assurance core

Detector (per-UE probe streaks, NF metric rules, container/link state) → symptoms; correlator groups by lowest common dependency in the inventory graph; incident store with scope/impact/timeline/evidence/findings/proposals/autonomy/scorecard; executor with typed actions, preconditions, apply, verify, rollback, idempotency and per-target serialization; evaluation (`detect_s`, `diagnose_s`, `rca_correct`, `action_correct`, `mttr_s`, false positives, human touches).

### 4.8 Autonomy levels (TM Forum)

L0 manual → L5 full; L3 = system detects/analyses, **human approves every change**; L4 = system decides and acts within intent/policy, verifies, rolls back on failed verification and escalates. Levels are set per scenario/fault class/region with a global default. Re-check against the current IG1218 series and cite the version in the About panel.

### 4.9 Harness contract

Three surfaces only: incident handoff (`IncidentEnvelope`), MCP tool server (HTTP fallback), event channel. Per-incident, read-only, expiring token; scope and tool-call/wall-clock budgets; one result envelope with `ok|not_found|unavailable|timeout|out_of_scope|budget_exhausted`; no IMSIs, fault names or answer keys. Contract versioned; JSON Schemas served; conformance kit for partner harnesses.

### 4.10 Data platform

Optional adapters behind one sink interface: Redpanda/Kafka, Parquet/DuckDB, Databricks, Dell AIDP (reference). The same harness diagnoses from live sources or gold tables; `lakehouse` evidence carries `lag_seconds`.

### 4.11 UIs

- **Operator console**: overview, inventory, deployments (hosts/pods), incidents, approvals, autonomy, harness picker/settings, fault scenarios, lab profiles, data-platform status, settings. Every action has an API; every write audited with a user.
- **US map**: MapLibre + deck.gl, PMTiles basemap, layers/levels of detail, animated flows, evidence pulses, drill-down, host layer.
- **Expo show app**: `/show` audience view and `/show/director`, scenes/storylines, harness race, L3-vs-L4 scene, recording and seamless replay, offline packaging, hot standby.
- Theme tokens exactly as §12.0; brand green #76B900 family; user plane teal; status never colour-only; no third-party logos.

### 4.12 Additional capabilities

Indexed in the plan and scheduled in M11–M13: intents (TMF921), TM Forum tiers 2–3, autonomy self-assessment, proactive/slow-burn faults, domain agents, runbooks/incident memory/post-incident reports, prompt-injection faults, OpenTelemetry tracing/cost, login/roles/two-person rule, Slack/Teams/ServiceNow approvals, maintenance windows, customer complaints, slicing, energy saving/UPF load balancing.

### 4.13 Productization rules

AutoNet Arena naming and API titles; image names `autonet-arena/platform` and `autonet-arena/agent`; `arena` alias for `anl4`; everything configurable in the UI; one platform image + one node-agent image; first-run wizard; semantic versions for product, contract and profile format; automatic DB migrations; lab survives upgrades; user/partner/admin docs; third-party licence page; no hard-coded topology/addresses/names; all UI text localisable.

---

## 5. Detailed execution plan

### 5.0 Assumptions and rhythm

- Unknown: the expo date and hardware (Decision D1). Estimates below are working-day ranges for one senior engineer plus agent assistance.
- One work item per commit; each commit has passing unit tests; no push until the owner asks.
- Integration (Docker lab) runs are manual and recorded in `.anl4-runtime/`; unit tests run in CI.
- The review log stays append-only; new findings get an entry and a line in §2.

### 5.1 Phase 0 — Stabilize (target: 1–2 days)

| ID | Task | Acceptance |
| --- | --- | --- |
| P0.1 | Restore the managed lab to 8/8 and run `n3-packet-reordering`; then run all 15 advanced scenarios in one clean suite. **Individual verification done 2026-12-11; one suite pass still to record.** | Per-scenario table, all 15 pass (or a documented unsupported mechanism), lab healthy at the end. |
| P0.2 | Commit the current slice in small commits: (a) advanced faults + YAML + tests + web evidence display; (b) README; (c) this document + review-log header. Branch first; no push. | `git log` shows 3 focused commits; `git status` clean except the unrelated `.docx`. |
| P0.3 | Close Phase A must-fixes A1–A4: one WebSocket producer with revision-cached inventory; probe→UE join by IMSI/IP with a missing-tunnel test; remove or explicitly gate the laptop-only edit API against the M2 change service; grouped UE tile grid. | Ws fan-out does one snapshot per tick; a missing tunnel does not shift results; the gate is gone or returns a clear "not supported until M2"; the grid shows dozens of UEs with group headers. |
| P0.4 | Add CI: unit tests, the import-boundary test, and guard tests (no `com.docker.compose` in orchestrator/collectors/telemetry/assurance, no fixed lab IDs/addresses, no `from_env()` outside the driver). | CI green on a clean checkout; guard test fails if a violation is introduced. |
| P0.5 | Record D1 (expo date) and D2 (expo hardware) and choose the sequence in §5.9. | A dated decision in §6. |

### 5.2 Phase 1 — Finish Milestone 2 (target: 2–3 weeks)

The gate is one orchestrator path: `dev-small` on `laptop`, `laptop-overlay` and `laptop-2vm`. Work items are ordered so each is independently testable.

**Status 2026-12-11 — 1A, 1B and the single-host part of 1D are implemented:**
`anl4/domain/profile.py` (validation), `profiles/{laptop,laptop-overlay,laptop-2vm,onprem.yaml.example}`, `Host`/`Placement`/`UeBlock`/SMF `controls_upf_ids`/C-RAN TAC in the model, `anl4/orchestrator/placement.py` (pack, spread-cran-pods, pinned, budget rejection), `anl4/orchestrator/drivers/` (`BridgeNetwork`, `MultiHostNetwork`, `DockerHostDriver`, `FakeHostDriver`), `scenarios/dev-managed.yaml` (1 region / 2 C-RAN / 3 gNodeB / 8 UE), `anl4/orchestrator/design.py`, and `anl4 plan|up|status|down`.

**Acceptance evidence:** `anl4 up --scenario dev-managed --profile laptop` deployed the inventory-derived lab into the `anl4-inventory` stack and reported **8/8 probes** (`gnb-east-1` 2/2, `gnb-west-1` 3/3, `gnb-west-2` 3/3), with traffic leaving each C-RAN through its own UPF/edge path. The legacy `anl4-managed-core` lab stayed 8/8 alongside it. 51 unit tests pass.

**Laptop scope is complete (2026-12-11).** Added after the first 8/8 deploy: managed-container labels and probe attribution so the live collector and incident tracker see the inventory lab; `anl4 check`; `--ues 6..10`; a pure change service (`anl4/network/changes.py`) with `add-gnb`, `add-ues`, `remove-gnb`; subscriber cleanup on removal; saved inventory + design in `.anl4-runtime/deployments/`.

**Acceptance evidence (live, `anl4-inventory`):**
- fresh `up` → 8/8; `down` removed 26 containers and 9 networks; `up` again → 8/8.
- `add-gnb demo-1 --ues 2` → 10/10; `add-ues gnb-demo-1 --count 1` → 11/11; `remove-gnb gnb-demo-1` → 8/8.
- stopping `gnb-west-1-gnb` then `up` → 8/8 (reconvergence).
- stopping `gnb-east-1-gnb` opened a managed incident after three failed samples ("gNodeB container is not running") and `up` recovered to 8/8.
- `plan --ues 6` and `--ues 10` fit the laptop budget; `check` reports the engine at 32 CPU / 31.2 GB against a 16/16 budget.

**Deferred to the scale phase (D20):** 1C (driver-based multi-host reconciler), 1F (node agent), 1H spikes, and the 2VM/on-prem acceptance. `laptop-overlay`/`laptop-2vm` plan correctly but `up` refuses them by design until 1C.

**1A. Profiles and domain model (3–4 days)**

- `anl4/domain/profile.py`: `DeploymentProfile` + validation (unique hosts; roles `control/core/ran`; `multi_host_driver: none` only with one host; ipvlan/macvlan require `lab_nic`; pools non-overlapping).
- Ship `profiles/laptop.yaml`, `profiles/laptop-overlay.yaml`, `profiles/laptop-2vm.yaml`, `profiles/onprem.yaml.example` (gitignore the real onprem file).
- `Host` entity; `placement {host, pod}` on every deployable; `UeBlock` entity; SMF `controls_upf_ids`; TAC per C-RAN; subscribers from scenario defaults.
- Address plan records driver/VLAN/per-host `ip_range`.
- `dev-small` generated by the same `generate()` as national: 1 region, 2 C-RAN, 2 UPF, 3 cells, 8 UEs (3/3/2), deterministic for a seed; national still 100 C-RAN / ~10k UEs.

**1B. Host and network drivers (3–4 days)**

- `HostDriver`/`NetworkDriver` protocols; `DockerHostDriver` for `default`, `unix://`, `npipe://`, `ssh://`, `tcp+tls://`; `Bridge`, `IpvlanL2`, `Macvlan`, `Overlay`; `FakeHostDriver` for tests.
- Labels on every object (`anl4.managed`, `anl4.stack`, `anl4.entity`, `anl4.kind`, `anl4.host`, `anl4.pod`, `anl4.revision`, `anl4.config_hash`); names `anl4-<entity>`.
- No bind mounts; copy rendered configs/scripts before start; changed `config_hash` replaces only that element.

**1C. Reconciler (4–5 days)**

- Plan diff vs actual per host; staged apply; hosts in parallel; `rollout.batch_size`; UE attach rate per AMF; readiness per layer with configurable timeouts; failure `failed`/dependents `blocked`; host `unreachable`; idempotent; `down` removes only managed objects.
- Unit tests with `FakeHostDriver`: create order, idempotency, one failure does not stop other hosts, host unreachable, config change replaces one element.

**1D. Fully managed core (4–5 days)**

- Render all 11 NFs + Mongo + per-C-RAN UPF/router/edge; per-region core; SMF lists its UPFs with TAC/DNN; separate UE pools per UPF; N6 route per site; metrics server enabled; subscriber batch upsert; generic `nf-start.sh`.
- Golden-file tests for every template, including SMF UPF list and NCI.
- No Compose lookups in the managed path; the legacy Compose lab keeps running untouched.

**1E. Change service and API (3 days)**

- `anl4/network/changes.py` `plan_change`/`apply_change` for add/remove gNodeB, cell site, UPF, UE block, C-RAN; one revision per change; placement re-run; API-agnostic for TMF652 later.
- `POST /api/network/changes` (dry-run preview), `GET /api/deployments`, `POST /api/deployments/plan|apply`, `GET /api/hosts`; remove `/api/deployments/expansions*`; If-Match and deployment-lock behaviour retained.
- Update `web/deployments.js`.

**1F. Node agent and telemetry (3–4 days)**

- `agent/` image; per-host collectors (Docker events/stats, `nr-cli`, probe output, NF metrics, routes/qdisc); fault primitives; `TelemetryEvent` with `host`; transport abstraction (HTTP ingest first; Redpanda optional); per-host token.
- Central exec only for orchestration, not periodic collection.

**1G. CLI and host preparation (2 days)**

- `anl4 plan/up/status/down/host check/host prepare/cleanup-legacy-expansions`.
- `deploy/hyperv/` PowerShell + runbook + cloud-init for the two VMs; the owner runs it, not the agent.

**1H. Spikes (run first, 1–2 days; write `docs/spikes/m2-multihost.md`)**

1. Static IPs on ipvlan L2 with per-host `ip_range`.
2. One ipvlan/macvlan network per parent; VLAN sub-interface per spanning network.
3. Static IPs on attachable overlay; connect before start.
4. Swarm services still lack device support (plain containers).
5. Open5GS 2.7.5 SMF with two UPFs: TAC selection per C-RAN; per-UPF UE pools (else NAT on N6 egress, documented).
6. SCTP N2 and GTP-U N3 across hosts on ipvlan and overlay (MTU 1450 / UE 1400).

Stop and report if 1, 3 or 5 fail — they change the design.

**1I. Acceptance (2 days, on the live lab)**

| Step | Evidence |
| --- | --- |
| 0 `laptop`, `dev-small`, 8 UEs | `host check` passes; `anl4 up` from nothing → all NFs registered, 2 UPFs PFCP-associated, 3 gNodeBs NG Setup, 8/8 probes; each UE exits via its C-RAN UPF; add/remove gNodeB + UE block + second UPF converge without touching unrelated containers; 6 and 10 UEs pass; Docker Desktop restart reconverges; managed gNodeB fault opens/recover; legacy Compose scenarios still work; `anl4 down` leaves nothing. Record timings and footprints. |
| 1 `laptop-overlay` | same items 2–3 with spanning networks on overlay. |
| 2 `laptop-2vm` | core on `hv1`, both C-RAN pods on `hv2`; items 2–4 pass; N2/N4/UDR-Mongo cross hosts; stopping `hv2` Docker marks elements `unreachable` and recovery reconverges. |

If the VMs cannot be created, finish steps 0–1, deliver the Hyper-V scripts, and **do not mark M2 done**.

### 5.3 Phase 2 — Milestone 3, TM Forum tier 1 (target: 2–3 weeks)

1. Pin API versions and states (start spike) and record them; confirm CTK availability and the certification path.
2. Generate models from the pinned OpenAPI specs into `anl4/tmf/`; implement TMF630 behaviour.
3. Tier-1 APIs: TMF639, 634 (NRM-named), 674/673/675, 642, 656, 652 (including `held` for L3 approval), 688 hub/listener.
4. Route console edits through TMF652 orders to the M2 change service; alarms/problems through 642/656.
5. Run the CTK for every tier-1 API in CI at the pinned versions.

**Exit:** an external client adds a gNodeB and a UE block via TMF652 and watches the order reach `completed` via TMF688; alarms/problems are readable; CTK passes for every tier-1 API.

**Status 2026-12-11 — tier-1 facade live:**
`anl4/tmf/` implements pinned v4.0.0 models, TMF630 pagination/filter/fields/sort, the tier-1 routes, and a service that maps the saved managed inventory to TMF639 resources, the managed incident tracker to TMF642/TMF656, and TMF652 orders to the same change service as the CLI.

**Live exit-test evidence:** registered a TMF688 hub; `POST` a TMF652 add order for `GNodeB tmf-1` (2 UEs, `cran-west`) → `inProgress` → `completed`, and `GET /resource?filter=id=gnb-tmf-1` returned the new resource; a delete order → `completed` and the resource disappeared. The hub received `resourceOrderStateChange` (inProgress, completed), `resourceCreationNotification` and `resourceDeletionNotification`. The lab returned to 8/8.

**Console edits now use TMF652 (2026-12-11):** the managed RAN panel reads `/api/managed/status` and submits orders to `/api/managed/orders`; the TMF652 path now also supports appending a `UeBlock`. Live run through the console API: add `web-1` → 10/10, append one UE → 11/11, delete → 8/8, each order `acknowledged` → `inProgress` → `completed`. Orders are serialised by a lock.

**Persistence and live alarms (2026-12-11):** orders and hub registrations persist under `.anl4-runtime/tmf/<stack>.json`; an order interrupted by a console restart is marked `failed` on load. Live TMF642/TMF656 reads were verified by stopping `gnb-east-1`: an alarm was raised (`state: raised`, `major`, "gNodeB container is not running") and a problem opened (`acknowledged`); restoring the gNodeB cleared the alarm and resolved the problem. The tracker now observes the managed lab independently of the legacy Compose deployment job.

**Still open:** CTK (D7 — unavailable offline; models are hand-written, not generated), TMF652 coverage for resources beyond GNodeB/UeBlock, and any tier-1 APIs the CTK requires that are not yet exposed.

**Status 2026-12-11 — assurance core and live L3/L4:**
- `anl4/assurance/chaos.py` — seeded Poisson scheduler with fault weights, concurrency cap, blast-radius cap, protected entities, TTL auto-clear, storm mode and the hidden answer-key ledger.
- `anl4/assurance/incidents.py` — inventory dependency graph, lowest-common-ancestor symptom correlation and a multi-incident store with merge/close.
- `anl4/assurance/executor.py` — action catalog with preconditions, apply/verify/rollback, idempotency, per-target locks, L3 approval, L4 certified auto-execution, kill switch and audit.
- `anl4/assurance/evaluation.py` — answer-key scoring (`detect_s`, `diagnose_s`, `rca_correct`, `action_correct`, `mttr_s`).
- `/api/assurance` — symptoms, incidents, proposals, approve/decline, autonomy, kill switch and audit.
- Live evidence: two symptoms correlated to one `cran-west` incident; L3 proposal `awaiting_approval` → alice approval → `restart_gnb` **verified**, lab 8/8; L4 auto-executed and **verified**, lab 8/8; kill switch returned to `awaiting_approval`; declined; 8 audit entries. Unit suite 103 pass.

**Live chaos and console (2026-12-11):** the scheduler drives real `gnb-down` injections on the managed lab. With `mean_interval_s=2`, `max_concurrent=2`, `ttl_s=60`, two distinct gNodeBs were stopped (lab 6/8), two incidents opened, and `stop` cleared both, closed them and scored them (`rca_correct: true`, detect 0.4–0.8 s, MTTR 4–6 s) with the lab back at 8/8. The console has an assurance panel with scorecards, proposal approve/decline, autonomy level, kill switch and chaos start/stop. Incidents, proposals and audit persist under `.anl4-runtime/assurance/<stack>.json`.

**Live injector coverage and rollback (2026-12-11):** `gnb-down`, `upf-down`, `edge-down`, `n3-blackhole` and `n6-route-lost` are implemented with per-fault-class target mapping (mixed classes are rejected). Live runs: `upf-down` opened `cran-east-upf` and recovered to 8/8 on stop (MTTR 21 s); `n6-route-lost` opened `cran-west`, dropped the lab to 5/8, then recovered to 8/8 (MTTR 2.2 s). A test-only `fail_verification` action (enabled by `ANL4_TEST_ACTIONS=1`) ran at L4 and rolled back, writing the rollback marker. With `ANL4_ASSURANCE_SYMPTOMS=1`, stopping two gNBs produced a correlated `cran-west` probe incident (2 symptoms) alongside a per-gNB incident; both closed automatically after probes recovered.

**Full catalog and scoring (2026-12-11):** all 22 catalog mechanisms are wired — base injectors for gNodeB/UPF/edge outages, fronthaul and route cuts and N3/N6 faults, plus the advanced `exercise` engine (with its rollback stack) for the 15 protocol/subscriber/capacity mechanisms. `chaos_targets` derives cell/site/region targets from the catalog. Live-verified: `gnb-down`, `upf-down`, `edge-down`, `n2-sctp-loss` (advanced) and `n6-route-lost`; each opened a scored incident and recovered. Expected-action scoring: an L4 `restart_gnb` on a `gnb-down` incident produced `action_correct: true`. Multi-region correlation is unit-tested (two regions → two incidents).

**Production rollback (2026-12-11):** `restore_route` is a certified action that re-adds the N6 edge route and verifies both the route and edge reachability. With the edge stopped and the route lost, the action applied the route, failed verification, rolled back and escalated (`rolled_back`); after the edge returned it verified. The incident scored `action_correct: true` and the lab recovered to 8/8.

**Closure (2026-12-11):** `deploy/m4_acceptance.py` ran the exit criteria end to end against the managed lab and passed every check: two concurrent gNB faults produced two distinct incidents (`gnb-east-1`, `gnb-west-1`) with probes at 3/8; at L3 the proposal waited for a named approval and then verified; at L4 a certified `restart_gnb` auto-executed and verified; `restore_route` with the edge down rolled back and then verified once the edge returned; the kill switch forced approval; all three incidents scored `action_correct: true`; the lab returned to 8/8. **M4 is closed for the single-region lab.** Deferred: multi-region live correlation (scale-out, D20) and the TM Forum CTK (M3).

### 5.4 Phase 3 — Milestone 4, faults/assurance/L3-L4 (target: 2–3 weeks)

1. Chaos scheduler (seeded, Poisson, weights, concurrency, blast radius, protected entities, auto-clear, storm) and the answer-key ledger; wire all 22 mechanisms through the orchestrator.
2. Detector + correlator + multi-incident store; connect managed incidents to the main flow.
3. Executor actions with preconditions/apply/verify/rollback, idempotency and serialization; approvals bound to the inventory revision.
4. Autonomy policy with L3 approval and L4 guardrails, kill switch, audit, evaluation and scorecards.
5. Add the multi-fault/cascading and slow-burn scenarios; keep the single-fault advanced set.

**Exit:** two concurrent faults open two incidents; at L3 nothing changes without approval; at L4 a certified action runs automatically, verifies, and a forced verification failure rolls back and escalates.

**Status 2026-12-11 — contract v1 and tool gateway:**
`anl4/harness/contract/v1.py` defines the incident handoff, findings, proposals, events, tool results and tool specs. `anl4/harness/gateway.py` enforces per-incident scope, tool-call budget and token expiry and returns one `ToolResult` envelope per call. `anl4/harness/adapters/rules/` is the deterministic baseline; `anl4/harness/conformance.py` validates status, findings, allowed proposals, target scope, evidence references, event types and budget.

Live smoke: contract version 1.0 served with five schemas; the `rules` adapter passed all three cases; a token issued for a real incident; `get_resource` returned the managed entity; `get_incident` returned the incident; MCP `initialize`, `tools/list` and `tools/call` succeeded over the same token. 130 unit tests pass.

**Completion (2026-12-11):** the registry ships `rules` and `deepagents` (the latter uses the model when configured and the rules baseline otherwise); a `remote` adapter posts the incident envelope to an out-of-repo harness; the registry persists remote entries with their endpoint and API-key env name. `POST /api/harness/replay` runs several harnesses on one incident and compares statuses/actions/latency, recording each run. `POST /api/auth/users` issues one-time bearer tokens for admins, operators and partners; `/api/partner/*` restricts partners to their own harnesses and runs. The console has a harness registry/replay panel and `/partner.html` is the portal.

**Live evidence:** the console listed `deepagents` and `rules`, both passed the conformance kit; a replay on a `probe_failure` incident returned `diagnosed` for both with `restart_gnb` and agreement true; a partner token saw only its own runs (`acme-2`) after a partner replay. The remote adapter passes the conformance kit against a fixture server in the test suite. 137 unit tests pass.

**Remaining:** wire the primary live incident investigation to the registry picker (the v1 path is exposed through replay and per-incident tokens); push event streaming to remote harnesses.

### 5.5 Phase 4 — Milestone 5, pluggable harness + partner portal (target: 2 weeks)

Contract v1 schemas; tool gateway (MCP + HTTP) with per-incident tokens/budgets; `rules` and `remote` adapters; harness registration and schema-driven settings; conformance kit; picker and A/B replay; partner portal with registration, credentials, own-runs-only view; a minimal auth/roles slice (move part of M10 here so partners can connect safely).

**Exit:** swap harness in the UI without restart; `deepagents` and `rules` pass the kit; an out-of-repo harness registers, passes and completes an investigation; two harnesses compared on one seed; a partner sees only their runs.

### 5.6 Phase 5 — Milestone 6, React console + US map (target: 3 weeks)

React/TS/Vite workspace with shared map/theme/API packages; PMTiles basemap; map layers, levels of detail, animation, host layer, drill-down; console areas; WebSocket deltas; port the topology view; roles.

**Exit:** click to add a gNodeB → TMF652 order → it comes up and attaches UEs on the map; every area works with roles; 60 fps at national inventory size on target hardware.

**Status 2026-12-11 — React console + US map (partial):**
`frontend/` is a Vite + React + TypeScript workspace. `frontend/dist` is served at `/app/`; `GET /api/map` merges the managed inventory and the desired inventory with live probe health. MapLibre draws `us-atlas` state outlines, clustered gNodeBs, C-RANs with status and a drill-down panel. Clicking the map and choosing **Add gNodeB here** submits a TMF652 order; the map refreshes while it runs. Tabs cover Map, Incidents (with approvals/autonomy/kill switch/chaos), Deployments, Harnesses (registry/conformance/A-B replay) and Inventory; the header follows `/ws/live` counts.

**Live evidence:** `/app/` and its JS asset returned 200; a map-style add order for `map-demo-1` completed and appeared on the map at the C-RAN location (`32.849, -96.970`, source managed); a delete order removed it. 138 unit tests pass.

**Map polish (2026-12-11):** state outlines plus a graticule and state labels; deck.gl `ArcLayer` for inventory links and a pulsing `ScatterplotLayer` on faulted gNodeBs; layer toggles for C-RANs/gNodeBs/NFs/links; search/locate, a C-RAN list with health, a selected-C-RAN ring, cell fit and reset. `/api/map` returns link geometry and per-C-RAN children; the national inventory feed (5 regions, 100 C-RANs, 1,005 gNodeBs, 3,415 links) is 820 KB and 0.18 s at the API.

**M6 completion (2026-12-11):**
- **Performance:** links are MapLibre lines (3,430 at national size); deck.gl draws arcs only for the selected C-RAN and a pulsing layer for faulted gNodeBs. Headless Edge at 1920×1080 measured **122.6 fps** with 100 C-RANs, 1,008 gNodeBs and 3,430 links under software WebGL; no browser errors.
- **Roles:** `operator_write` accepts the local console or an operator/admin bearer token; `admin_write` guards user creation. Viewer/partner tokens are read-only. Headless Edge verified: viewer `Add gNodeB here` disabled and a write returned 403; operator enabled and the same write returned 200. The header shows the role.
- **Panel parity:** the Configuration tab embeds `/config.html`; the iframe exposes `#settings-form`, `#lab-profiles` and `#fault-library`.
- **Basemap:** optional raster XYZ, full MapLibre style or PMTiles via `VITE_BASEMAP_TILES` / `VITE_BASEMAP_STYLE_URL` / `VITE_PMTILES_URL`; the default remains the offline state outline.
- **Integration fix:** the legacy expansion reconciler now scopes to unlabelled legacy containers/networks, so editing the legacy inventory can no longer stop the stack-labelled managed lab.

**Remaining:** the Configuration panels are embedded rather than ported natively; a tile archive is not bundled.

### 5.7 Phase 6 — Milestone 7, expo show app (target: 2–3 weeks)

`/show` + `/show/director`; scenes; storyline engine and first four storylines; harness race; L3-vs-L4 scene; recording and seamless replay; offline packaging; hot standby.

**Exit:** each storyline runs live and from recording with no visible difference; the director's replay switch works mid-scene; 4K/60 on the actual display; 8-hour unattended attract loop.

**Status (2026-12-11): implemented and live-verified on the managed lab.**
- `anl4/show/storylines.py` defines four storylines (golden path, L3-vs-L4, harness race, storm); `anl4/show/service.py` runs them, records every step and replays it; `anl4/api/show.py` is the director/audience API.
- **Live runs:** golden path (lab 8/8 → 5/8 → 8/8; incident at `gnb-west-1`; `restart_gnb` approved by `nadia.ops`; scorecard detect 0.36 s, RCA ✓, action ✓, MTTR ~18–26 s); L3-vs-L4 (east approved with one human touch, west auto-executed with zero); harness race (`rules` and `deepagents` both proposed `restart_gnb`, agreement true, then approved); storm (three gNodeBs → one `core-lab` incident with three symptoms, three approved actions, one scorecard).
- **Replay:** golden path replayed from the recording at 1× and 6× with the same incidents, proposals and scorecard; no Docker needed.
- **Replay switch mid-scene:** starting a replay stops the live scene, clears its fault and loads the recording; verified in the service tests.
- **4K:** 165 fps at 3840×2160 in headless Edge with no console errors; the rail widens and step details wrap at that size.
- **Remaining:** the 8-hour loop is implemented but not soak-tested; hot standby is a documented second console (`deploy/show.ps1`), not an automatic failover.

### 5.8 Milestones 8–13 (after the expo unless time allows)

- **M8 On-prem scale-out:** VLAN trunk + address block; `host prepare/check`; ramp 10→25→50→100 C-RAN; capacity report per step; 10k UEs across ≥2 VMs; 1-hour chaos with stable memory; host-isolation fault.
- **M9 Data platform:** Redpanda profile; Databricks sink/pipeline/gold tables; Dell AIDP sink (Iceberg on S3) + transforms; `lakehouse` evidence; data story scene.
- **M10 Access/operations:** login/roles/two-person rule; Slack/Teams/ServiceNow approvals/change records; maintenance windows. (A minimal slice moves to M5.)
- **M11 TMF tiers 2–3 + intents:** TMF638/633/641, TMF921, TMF628/649/657, TMF621, TMF632/669/672, TMF702 if adopted; ODA manifests; self-assessment; slow-burn/predicted incidents.
- **M12 Agent extensions:** multidomain harness, runbooks/incident memory/post-incident reports, prompt-injection faults, OpenTelemetry tracing/cost.
- **M13 Service realism/use cases:** customer complaints/care view, slicing, energy saving and UPF load balancing.

### 5.9 Sequence, dependencies and critical path

Default sequence: **M2 → M3 → M4**, with **M5 in parallel after M3**, then **M6 → M7**. M8 joins after M2 (needs VMs) and ideally after M4; M9 only needs the M2 telemetry bus.

Recommended alternative if the expo date is firm and TMF tier 1 is not contractually required before the event: **M2 → M4 → M6 → M7 → M3 → M5**. Rationale: M4 makes the demo real (many concurrent incidents, L3/L4), M6/M7 make it visible; TMF tier 1 can be demonstrated on a slice of APIs immediately after, or shown as a read-only facade during the expo. The trade-off is goal 3 (TMF as the main interface) landing later. Record the choice as D3.

Critical path to a demoable expo: M2 (gate) → M4 → M6 → M7. M3 and M5 are parallelizable but compete for the same engineer; do not start them before M2 is green.

### 5.10 Cut lines

If time is short, cut in this order (last first):
1. M11–M13.
2. M9 data platform (keep the sink interface and a recorded-data story).
3. M8 multi-VM scale (keep the laptop + overlay acceptance).
4. TMF tiers 2–3; keep tier 1 read-only + TMF652/TMF688 writes for the demoed resources.
5. M5 partner portal; keep the harness picker and the conformance kit internally.
6. M7 advanced storylines; keep one main storyline and recording/replay.
Never cut: M2 (one code path), the harness seam, the answer key, verification-before-recovery, and the licensing review.

### 5.11 Definition of done (applies to every work item)

- Unit tests added/updated; CI green; no guard-test violations.
- The relevant acceptance evidence recorded (commands, output, timings) in `.anl4-runtime/` or `docs/`.
- Docs updated in this file (status/§2/§3) and the user-facing README where the operator is affected.
- No hard-coded topology, addresses, names or laptop-only branches.
- The lab is left in a known state (healthy or cleanly down).

### 5.12 Risks and mitigations

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Multi-host spikes fail (ipvlan/overlay/SMF multi-UPF) | Medium | High | Run §5.2.1H before building 1B–1D; stop and redesign if 1/3/5 fail. |
| 10k-UE scale is not reached | Medium | High | Measured ramp in M8; footprint table; go/no-go before M6/M7; keep the national goal explicit. |
| Expo date arrives before M6/M7 | Medium | High | Choose §5.9 alternative; cut lines; rehearse recording/replay early. |
| Fault suite is flaky and erodes trust | High | Medium | Per-scenario processes, retries only for known timing checks, record evidence; never fake a pass. |
| TM Forum CTK unavailable/ambiguous | Medium | Medium | Version spike at M3 start; if CTK is unavailable, define an internal conformance report and say so. |
| Licensing (AGPL/GPL/SSPL) | Medium | High | Legal review before distributing; unmodified separate images; About page; no bundled modifications. |
| Windows/Docker Desktop instability | Medium | Medium | Keep the Linux VM path (`laptop-2vm`) as the rehearsal and the server as the demo target. |
| Security/access late | High | High | Move the minimal auth slice into M5; loopback-only until then; no external sharing before it. |
| Solo bandwidth / agent drift | High | Medium | Small commits, this document as the single status source, review-log entries for every slice. |

### 5.13 How to run the work

1. Read this document and the open decisions (§6).
2. Pick the next work item in §5 with no unmet dependency.
3. Write the unit tests and the acceptance evidence first or with the change.
4. Commit per item; append a review-log entry when a slice is reviewed.
5. Update §3 status and §2 findings in the same commit as the work.

---

## 6. Decisions and open checks

| ID | Decision | Needed by | Owner | State |
| --- | --- | --- | --- | --- |
| D1 | Expo/event date and deadline | Phase 0 | Owner | **Unknown** |
| D2 | Expo display hardware (one 4K wall vs several) | M6/M7 | Owner | **Unknown** |
| D3 | Sequence: TMF-first vs demo-first (§5.9) | After M2 | Owner | **Open** |
| D4 | Partner participation terms, logo permissions, harness contest format | M5 | Owner | **Unknown** |
| D5 | Identity provider (Keycloak in lab vs corporate IdP) and role owners | M5/M10 | Owner | **Open** |
| D6 | ITSM (ServiceNow?) and whether L4 may use pre-approved standard changes | M10 | Owner | **Open** |
| D7 | TM Forum API versions/states and CTK certification path | M3 start | Owner | **Open** |
| D8 | Dell AIDP licensed components and streaming ingest path | Before M9 | Owner | **Open** |
| D9 | Databricks Zerobus availability; else Kafka → Structured Streaming | Before M9 | Owner | **Open** |
| D10 | On-prem hypervisor, VLAN IDs, private address block, VM sizes, SSH access | M8 | Infra team | **Unknown** |
| D11 | Host OS (Ubuntu 24.04 LTS or similar) with SCTP/TUN on every VM | M2/M8 | Owner | **Open** |
| D12 | UERANSIM multi-UE-per-process and registration pacing on the pinned image | M2 | Engineering | **Verify in spike** |
| D13 | First L4-certified actions (`restore_route`, `restart_nf/gnb`; DNN changes stay L3) | M4 | Owner | **Proposed** |
| D14 | Map tile licence for offline redistribution; `us-atlas` fallback | M6 | Owner | **Open** |
| D15 | Licensing review before any external distribution | Before partner/expo | Owner | **Open** |
| D16 | Whether prompts/completions may be stored, and for how long | M4/M12 | Owner | **Open** |
| D17 | TM Forum AN level assessment document/version and minimum evidence to claim L4 | M11 | Owner | **Open** |
| D18 | Slicing support on pinned Open5GS/UERANSIM | M13 | Engineering | **Open** |
| D19 | Energy model: declared power per gNodeB, coverage-overlap groups | M13 | Owner | **Open** |
| D20 | Defer the two-VM build and multi-host scale-out; finish and demo the single-host laptop path first, then add scale | — | Owner | **Decided 2026-12-11** |

---

## 7. Verification evidence (appendix)

### 7.1 Unit tests

```
python -m unittest discover -s tests
Ran 18 tests in ~8.3 s
OK (skipped=1)
```

The skipped test is `ManagedFaultIntegration` (Docker lab, gated by `ANL4_MANAGED_FAULT_TESTS=1`).

### 7.2 Advanced fault runs

- `.anl4-runtime/advanced-checks.jsonl` (2026-12-10): 9 pass, 4 fail (`n3-path-mtu`, `subscriber-missing`, `subscriber-key-mismatch`, `unserved-tac`).
- `.anl4-runtime/advanced-rechecks.jsonl` (2026-12-10): the 4 fixed scenarios pass, plus `ue-address-capacity`.
- `.anl4-runtime/logs/*.log` (2026-12-11): n4, n3-path-mtu, nrf, udr, ausf, pcf, subscriber-missing pass; subscriber-key-mismatch was interrupted after fault clear in the earlier session.
- Direct runs (2026-12-11, after a fresh 8/8 redeploy): `n3-packet-reordering` **pass** (evidence `[1, 4, 2, 5, 3, 6]`, recovered 8/8) and `subscriber-key-mismatch` **pass** (recovered 8/8).

### 7.3 Lab state

- Managed core: 8 UEs across west-1 (3), west-2 (2), east-1 (3); **8/8 healthy after a fresh redeploy on 2026-12-11**. Confirm 8/8 before any fault run.
- Legacy Compose lab: `pcf`/`udr` were restarting and `amf` unhealthy at 13 h uptime; verify independently before demonstrating the four legacy scenarios.

### 7.4 What "verified" means here

A scenario is "verified" only when a recorded run shows `passed: true`, `recovered_ues` equal to the baseline total, and a healthy baseline after the run. Logs that stop after "Fault cleared" are not a pass.

---

## 8. Changelog

| Date | Change |
| --- | --- |
| 2026-12-11 | Consolidated `plan-v2.md` and `review.md` into this document; corrected milestone status; added the detailed Phase 0–6 execution plan, cut lines, risks and decision register. |
| 2026-12-11 | Verification update: fresh 8/8 redeploy; `n3-packet-reordering` and `subscriber-key-mismatch` passed, so all 15 advanced faults now have recorded passing runs. |
| 2026-12-11 | Phase A closed (LiveHub producer, tunnel-owner probe join, edit gate removed, grouped UE grid). M2 1A/1B landed: deployment profiles, `Host`/placement, host and network drivers, `anl4 plan`; 48 unit tests pass. M2 remains open (1C–1I; step 2 blocked by no VMs). |
| 2026-12-11 | M2 1D (single-host path) landed: `dev-managed` scenario, inventory→design adapter, profile-driven addressing, parameterised managed deployer, `anl4 up/status/down`; laptop acceptance deployed **8/8**. Hyper-V VM scripts delivered for 1I. 51 unit tests pass; M2 remains open (1C, 1E–1H, 2VM). |
| 2026-12-11 | M2 **laptop scope complete** (D20 defers multi-host/2VM): managed labels + probe attribution, `anl4 check`, `--ues 6..10`, add/append/remove change service, subscriber cleanup, saved inventory/design. Live acceptance: 8/8 deploy, 10/10 add, 11/11 append, 8/8 remove, stop/recover reconvergence, incident detection. 57 unit tests pass. |
| 2026-12-11 | M3 tier-1 facade landed: TMF639/642/656/652/688 + minimal 634/673/675, TMF630 behaviour, orders driving the managed change service, TMF688 events. Live TMF652 add/delete passed; 66 unit tests pass. CTK and console order migration remain (D7). |
| 2026-12-11 | Console managed edits moved to TMF652: `/api/managed/status` and `/api/managed/orders`, the managed RAN panel reads/submits orders, and the TMF service supports UeBlock appends with a processing lock. Live console run: 8/8 → add 10/10 → append 11/11 → delete 8/8. 75 unit tests pass. CTK and order persistence remain. |
| 2026-12-11 | UI refactor: agent settings, lab profiles and the fault scenario library moved to `/config.html` and `web/settings.js`; the console keeps the live fleet, managed RAN, topology and incident views. Both pages return 200 and the moved IDs are present only on the config page. |
| 2026-12-11 | TMF orders/hubs persist with crash recovery; the incident tracker observes the managed lab independently of the legacy Compose job. Live TMF642/TMF656: alarm raised → cleared, problem acknowledged → resolved. 78 unit tests pass. |
| 2026-12-11 | M4 assurance core landed: chaos scheduler + answer key, LCA correlator + multi-incident store, executor with verification/rollback, L3/L4 policy + kill switch, audit, evaluation, `/api/assurance`. Live L3 approval and L4 auto-execution verified at 8/8; kill switch and decline verified. 103 unit tests pass. Live chaos wiring and two-fault scoring remain. |
| 2026-12-11 | Live chaos wired to the managed lab: two concurrent gNB faults → two incidents, stop → cleared/closed/scored (RCA true, MTTR 4–6 s), lab 8/8. Incidents/proposals/audit persist; console assurance panel added with scorecards, approvals, autonomy, kill switch and chaos start/stop. 106 unit tests pass. |
| 2026-12-11 | Chaos injectors expanded to UPF, edge, N3 blackhole and N6 route loss; probe symptoms feed the correlator (correlated `cran-west` incident, auto-close on recovery); live L4 rollback via the test action; console fault selector. Live UPF/N6 runs recovered to 8/8. 113 unit tests pass. |
| 2026-12-11 | All 22 catalog mechanisms wired into chaos (base injectors + advanced engine); expected-action scoring produced `action_correct: true` on a live L4 restart; multi-region correlation unit test; console lists the full catalog. 120 unit tests pass. |
| 2026-12-11 | Production rollback: certified `restore_route` with route + edge-reachability verification. Live: edge down + route lost -> applied, failed verification, rolled back; edge up -> verified; incident scored `action_correct: true`, lab 8/8. 121 unit tests pass. |
| 2026-12-11 | **M4 closed.** `deploy/m4_acceptance.py` passes the exit criteria end to end: two concurrent incidents, L3 approval, L4 auto, production rollback, kill switch, `action_correct` scorecards, lab 8/8. Added an incident-close endpoint for clean test state. 122 unit tests pass. Multi-region live deferred to scale; CTK is M3. |
| 2026-12-11 | M5 started: contract v1 schemas, read-only HTTP + MCP tool gateway with scope/budget/expiry, deterministic `rules` adapter passing the conformance kit, contract/conformance/token endpoints. Live smoke passed; 130 unit tests pass. |
| 2026-12-11 | M5 core complete: `deepagents` v1 fallback, remote adapter, persistent registry, A/B replay + run ledger, users/roles, partner portal and own-runs-only API, console harness/replay panel. Live replay rules vs deepagents both diagnosed with agreement; partner isolation verified. 137 unit tests pass. |
| 2026-12-11 | M6 started: React/Vite console at `/app/`, `/api/map` feed, MapLibre US map with clustered gNodeBs and C-RAN drill-down, click-to-add via TMF652, incident/deployment/harness/inventory tabs, live probe header. Live add/delete appeared on the map. 138 unit tests pass. PMTiles/flow animation, roles and national-size performance remain. |
| 2026-12-11 | M6 map polish: state labels/graticule, deck.gl link arcs and fault pulses, layer toggles, search/locate, C-RAN list/selection/reset; `/api/map` link geometry and children. National feed 100 C-RAN / 1,005 gNB / 3,415 links in 0.18 s. |
| 2026-12-11 | **M6 closed:** role-gated console (viewer 403 / operator 200 verified in Edge), embedded Configuration panels, optional raster/style/PMTiles basemap, MapLibre link lines + selected-only deck arcs, **122.6 fps** at national size. Fixed the legacy reconciler claiming stack-labelled lab containers. 140 unit tests pass. |
| 2026-12-11 | **M7 complete:** `/show` wall and `/show/director` with four storylines, real inject/propose/approve/replay actions, per-step recording and Docker-free replay, attract loop and `deploy/show.ps1` standby. Live runs for all four scenes; 165 fps at 4K; storm correlates three gNodeBs to one `core-lab` incident. 149 unit tests pass. |
| 2026-12-11 | **Post-incident reports + runbook memory:** signed report with a SHA-256 digest, markdown export, learned/reinforced runbooks, show scenes end on the signed report. **TMF conformance-lite:** published v4 schemas cached and checked (operations, models, live payloads); fixed `resourceType`/`place`/`operationalState`/`resolutionNote` drift and integer alarm ids; live run 26 pass / 4 gap / 0 fail. 159 unit tests. |
| 2026-12-12 | **Partial closures:** two-person approval (L3 policy, 409 on a repeat approver, console toggle and signed-in approver); TMF `PATCH /resource/{id}` (administrativeState) and `PATCH /alarm/{id}` (ackState); prompt-injection conformance test; GitHub Actions CI. TMF conformance-lite now 28 pass / 2 gap / 0 fail. 164 unit tests. |
| 2026-12-12 | **Console refactor:** topology-first React console with UE chips (IMSI + tunnel), per-gNodeB probe health, C-RAN/UPF/edge grouping and live fault colouring; Deployments UE tables; Inventory includes UEs/UE blocks with parents; the map aggregates managed sites; `/` redirects to `/app/`. `/api/ues` and `/api/map` now read the managed deployment; legacy Compose telemetry no longer logs errors. UI review shows no console errors or overflow; fault run rendered red end to end; 165 unit tests. |
| 2026-12-12 | **Real basemaps + street-level entities:** Esri Streets/Dark/Satellite tiles (keyless, attribution) with the offline state outline as fallback; the managed scenario now spreads C-RANs, gNodeBs and UEs over ~3 km around Dallas, and the map draws every gNodeB and UE with labels and popups. 165 unit tests. |
| 2026-12-12 | **Services flow + Dallas names:** a new animated Services tab shows site lanes (UEs → gNodeB → N3 → UPF → N6 → edge → HTTP probe) with moving packets, a red fault lane and the N2/N4 control strip. Managed display names now follow the Dallas coordinates (Farmers Branch, Addison, Irving, Las Colinas); stable IDs are unchanged. 165 unit tests. |
| 2026-12-12 | **Fault injection + naming pass:** the Incidents view injects any of the 22 mechanisms on a compatible gNodeB, C-RAN or region as a one-shot session (`targets`, `once`) that auto-clears, closes and scores the incident. Display names now flow through incidents, the harness picker, show narration, reports and the map; `/expo.html` and `/index.html` redirect to `/show` and `/app/`; the embedded Configuration page hides its duplicate toolbar. 165 unit tests. |
| 2026-12-12 | **On-demand fault injection:** a global Inject fault drawer (header, any tab) applies one fault immediately via `POST /api/assurance/injections`, lists active faults with per-fault Clear and Clear all (`DELETE`), and supports until-cleared or a TTL. Topology/Services gNodeB clicks preselect the target; the map invalidates its health cache so the target turns red on the next refresh. Chaos remains for random runs. 170 unit tests. |
