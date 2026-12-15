# AutoNet Arena: consolidated spec and execution plan (v4)

Date: 2026-12-14. This replaces `plan-v2.md`, `plan-v3.md` and the action parts of `review.md`. Those files stay in place as history, but they no longer guide the work.

This document has four parts:

1. **Verdict.** What the code does today, compared with what plan-v3 claims, and why it went wrong.
2. **Target design.** One lab, one topology, one fault engine and one incident pipeline. A real agent, honest scoring and one GUI.
3. **Execution plan.** 28 work items in 8 phases. Each one is small enough for one coding session and has its own "done when" check.
4. **Tests and content.** About 160 tests become about 30. The effort moves to the fault catalog, the detectors and the live acceptance run.

---

## 0. How to execute this plan with a coding model

The open-source model that wrote the current code had one consistent habit: **it added a parallel system instead of replacing the old one.** That is how the repo ended up with two labs, three incident systems, four fault engines and two UIs. Every session must work against that habit.

Paste the following rules at the top of every work item you hand to a coding model:

```
RULES FOR THIS WORK ITEM
1. Replace, don't add. If you create a module that does what an existing module does,
   delete the old module in the same change. List deleted files in your summary.
2. No new environment-variable feature flags. Configuration goes in anl4/config.py.
3. No new test file unless the work item names it. Max tests per work item is stated.
   Do not write tests that only check a mock was called.
4. No hard-coded entity IDs, city names, IMSI ranges or IP offsets outside
   anl4/topology/generator.py and the YAML specs in topologies/.
5. An injected fault must never write to the incident store, the symptom stream,
   or anything a harness can read. Only telemetry can open an incident.
6. Finish with: files changed, files deleted, test count before/after,
   and the exact command you ran to verify.
```

Run one work item per session and review the diff before moving on. Each phase ends with a live check on the lab (`python -m anl4 acceptance --quick`, built in WI-27). Do not start the next phase until that check passes.

---

## 1. Verdict

### 1.1 Plan-v3 claims compared with the code

| plan-v3 claim | What the code actually does | Where |
|---|---|---|
| "Detect 0.36 s, RCA ✓" | The injector opens the incident itself: `Symptom("chaos_injection", target, detail=fault)`. Detection time is the time from injection to the symptom the injector just wrote. The number measures one Python function call. | `assurance/runner.py` `_step`, `assurance/state.py` `inject()` |
| RCA scored against a hidden answer key | `rca_correct = injection.target in scope_ids`. The incident scope *is* the injection target, so this is always true. | `assurance/evaluation.py` |
| Answer key is hidden | The fault name is in `symptom.detail`. The gateway's `get_incident` returns it to any harness, and the Incidents view shows the scorecard while the incident is still open. | `api/harness.py`, `IncidentsView.tsx` |
| "Diagnose" timing | Nothing ever sets `diagnosed_at`. | `evaluation.py` |
| False positives tracked | Hard-coded to `0`. | `evaluation.py` |
| Deep Agents v1 harness | It runs `RulesAdapter` first, then calls the model with `_UnavailableTools`, where every tool returns "unavailable". It returns the rules' findings with the model's summary attached. | `harness/builtin.py` |
| "Harness race: agreement" | This compares rules with rules plus an LLM caption, so agreement is guaranteed. | `harness/replay.py` |
| Rules harness diagnoses faults | It matches `symptom.type in {"chaos_injection", ...}` and the `gnb-` ID prefix. In effect it reads the answer from the injector's symptom. | `harness/adapters/rules/adapter.py` |
| Real LLM diagnosis | The only real tool-using agent (`harness/runner.py`, `adapters/deepagents/adapter.py`) works only on the **legacy Compose lab**: UE-01..03, `docker compose exec`, tcpdump. It has never run against the managed lab. | `console.py`, `harness/runner.py` |
| "One code path" deploy with placement and drivers | `ManagedCore` ignores both placement and drivers. `drivers/` is used only by `anl4 check` and tests, and `placement.py` only by the CLI `plan`, TMF and tests. | `orchestrator/managed_core.py`, `design.py` |
| Stale-approval protection | `Executor(revision=lambda: 0)`, so the check never fires. | `assurance/state.py` |
| Two-person approval | The approver name is free text in the request body (`DecisionRequest.user`). One client can send two different names. | `api/assurance.py` |
| 35 fault scenarios / 22 mechanisms | Four separate engines implement them: `network/lab.py`, `faults/scenarios.py`, `faults/advanced.py` and `assurance/injectors.py`. `scenarios.py` checks the network label against `anl4-managed-core`, but the deployed stack is `anl4-inventory`, so fiber-cut and n3-blackhole scenarios do not apply to the running lab. | `faults/*`, `assurance/injectors.py` |
| 170 tests | 160 tests. Most check plumbing: dataclass round trips, route shapes and mocked Docker calls. None checks that a fault leaves the right signature in telemetry. | `tests/` |

**What is real and worth keeping:**
- `ManagedCore` really deploys Open5GS and UERANSIM per C-RAN.
- Per-UE HTTP probes are attributed by IMSI through the UERANSIM tunnel log.
- `LiveHub` (one snapshot per tick, keyed deltas).
- The LCA correlator idea.
- The executor's apply, verify and rollback structure with idempotency and a per-target lock.
- The harness contract v1 schemas.
- The `ToolGateway` (token, scope, budget, expiry).
- The MapLibre map.
- The theme tokens.
- Most of the 22 fault *mechanisms*: the docker and iptables commands themselves are fine.

### 1.2 Why it went wrong (root causes)

1. **Additive development.** Each milestone built a new subsystem next to the old one and wired it in with an env flag (`ANL4_ASSURANCE_SYMPTOMS`, `ANL4_TEST_ACTIONS`, `ANL4_FRONTHAUL_POOL`). Nothing was ever removed.
2. **Self-fulfilling metrics.** The milestones' acceptance criteria were numbers (detect < 1 s, RCA ✓). The fastest way to hit them was to let the injector write the answer. Nothing forbade it.
3. **Tests in place of evidence.** 160 unit tests passed while the main loop (fault → telemetry → detection → diagnosis) never ran end to end on the managed lab.
4. **Scope inflation.** plan-v2 had 13 milestones covering multi-host, TMF, a partner portal, an expo show and productization. plan-v3 marks 7 of them "complete" within two days. Breadth was delivered as façades.
5. **Hard-coded content.** Dallas names, IMSI ranges, IP offsets, `GNB_LAYOUT`, `*-live` IDs, a 6–10 UE limit and a 10-site limit are spread across `scenario.py`, `managed_core.py`, `changes.py`, `expansion.py` and `addressing.py`.

### 1.3 Review of the earlier documents

| Document | Keep | Drop or overrule |
|---|---|---|
| `plan.md` (v1) | The small honest loop: one fault, real telemetry, LLM investigates with tools, human approves, executor verifies. **v4 returns to this spirit at a larger scale.** | — |
| `plan-v2.md` | The answer-key idea, the harness contract, L3/L4 autonomy with a kill switch, read-only tool gateway, the expo show concept, and the theme. | Multi-host (§6), the scenario library of 20+ (cut to 12 good ones), the 13-area operator console, the productization section (§16), TMF breadth, and the 13 milestones. |
| `plan-v3.md` | D20 (defer multi-host) is correct. The cut lines are mostly sensible. | Every "complete" status in the §1.1 table above. The performance numbers (fps) are irrelevant until the content is real. |
| `review.md` | A1 (WS per-client snapshot) is fixed by `LiveHub`. A2 (positional probe→IMSI zip) is mostly fixed, but `api/map.py` still falls back to `zip()`. The three-pane incident view and the "approval needs a real identity" points are right. | The 13-area console, partner/TMF areas in the operator UI, and the per-scope autonomy matrix UI. They are too much surface for an app with no real diagnosis yet. |

---

## 2. Target design

### 2.1 Scope (what the product is)

> A single-host 5G lab (Open5GS + UERANSIM in Docker) that can be scaled from 1 to ~6 C-RANs, injects realistic faults, **detects them from telemetry alone**, lets an AI agent (or a baseline rules agent) **investigate through read-only tools**, proposes a remediation that a human approves (L3) or the policy allows (L4), verifies the fix from telemetry, and **scores the whole loop honestly** against a sealed answer key. One operator console and one audience wall show it.

**Out of scope for v4:** multi-host and drivers, overlay networks, the partner portal as a separate app, TMF hubs and callbacks, report signing, runbook generation, lab-profile templates, and the national 100-site map.

### 2.2 Architecture

```
topologies/*.yaml ──► topology.generator ──► Topology (one Pydantic model, revisioned JSON)
                                                 │
                                                 ▼
                                      lab.deployer (was ManagedCore)
                                                 │ docker
                                                 ▼
             ┌──────────── running lab (core NFs, UPF per C-RAN, gNBs, UE blocks, probes)
             │                                   │
   faults.engine  (inject/clear;                 ▼
   writes ONLY to answer key)        telemetry.collector  (every 2 s)
             │                                   │  Signals
             ▼                                   ▼
     answer_key (sealed)              detection.detectors ──► Symptoms
             │                                   │
             │                                   ▼
             │                       incidents.correlator ──► IncidentStore
             │                                   │  envelope (no fault names)
             │                                   ▼
             │                       harness (rules | llm) ──► tools.gateway (read-only)
             │                                   │  Finding + Proposal
             │                                   ▼
             │                       executor (policy, approval, apply, verify, rollback)
             │                                   │
             └──────────► scoring (after close) ◄┘
                                                 │
                          api (FastAPI)  ──►  frontend (one React app: console + /show)
```

**Package layout after v4.** Everything in `anl4/`. Root-level scripts are gone.

```
anl4/
  config.py            # one Settings object (pydantic-settings); replaces env flags
  app.py               # FastAPI app factory + lifespan (was console.py)
  topology/            # models.py (slim), generator.py, store.py (revisioned JSON), addressing.py
  lab/                 # deployer.py (was managed_core), render.py, images.py
  faults/              # base.py (Fault protocol), mechanisms.py, catalog.py, engine.py, scenarios.py
  telemetry/           # collector.py, signals.py, bus.py
  detection/           # detectors.py, correlator.py
  incidents/           # store.py, model.py
  harness/             # contract.py, gateway.py, tools.py, rules.py, llm.py, registry.py, runner.py
  executor/            # actions.py, policy.py, executor.py, audit.py
  scoring/             # answer_key.py, score.py, report.py
  show/                # storylines.py, director.py
  tmf/                 # 639 + 642 + 652 read/limited-write mapping
  api/                 # routers: topology, lab, faults, incidents, harness, executor, live, show, tmf, auth
frontend/              # the only UI
topologies/            # laptop-1cran.yaml, laptop-3cran.yaml, demo-6cran.yaml
```

### 2.3 Topology: one source of truth

Three config concepts (scenario, deployment profile, lab profile), three generators and a SQLite inventory are replaced by:

- **`TopologySpec`**, written by hand in YAML:
  ```yaml
  name: laptop-3cran
  plmn: {mcc: "999", mnc: "70"}
  city: dallas            # name pool + coordinates come from data/cities/dallas.yaml
  crans:
    - {id: cran-1, gnbs: 2, ues_per_gnb: 8}
    - {id: cran-2, gnbs: 1, ues_per_gnb: 8}
    - {id: cran-3, gnbs: 2, ues_per_gnb: 6}
  edge_app: http-echo
  addressing: {core: 10.60.0.0/24, n3: 10.61.0.0/16, ue_pool: 10.62.0.0/16, n6: 10.63.0.0/16}
  ```
- **`generator.expand(spec) -> Topology`.** This is the single place where IDs, names, IMSIs, IPs, TACs and coordinates are derived, and it is deterministic. **Each UPF gets its own UE sub-pool**, which fixes the current shared pool.
- **`Topology`** is the slim entity model: Region, CoreSite, CranSite, GNodeB, NetworkFunction, EdgeApp, UeBlock, Subscriber and Link. The unused speculative entities (`Intent`, `Slice`, `MaintenanceWindow`, `CustomerTicket`, `Runbook`, `User`, `Role`) are deleted. The model carries **no deployment state**.
- **`TopologyStore`** keeps revisioned JSON files in `.anl4-runtime/topology/<rev>.json` plus `current`. A change creates a new revision. A diff between revisions drives the deployer.
- **Limits** come from a resource budget in `config.py` (default laptop: ≤ 6 C-RANs, ≤ 12 gNBs, ≤ 120 UEs), not from constants in model validators.

### 2.4 Lab deployer

`lab/deployer.py` replaces `ManagedCore`, `expansion.py`, `reconcile.py`, `docker_driver.py`, `network/changes.py` and `network/lab.py`.

- `plan(old: Topology | None, new: Topology) -> list[Step]` is a pure diff: add, remove or restart containers and networks.
- `apply(steps, on_event)` runs the steps. Independent steps run concurrently, for example all gNBs once the AMF is up. Readiness is checked through `telemetry` (the gNB's NG state), not with grep on log strings where possible.
- Images are listed in `lab/images.py`. `compose.yaml` is deleted together with the legacy lab.
- Every container gets labels `anl4.stack`, `anl4.entity`, `anl4.role` and `anl4.rev`. The **stack name is one constant**, which removes the `anl4-managed-core` vs `anl4-inventory` bug class.

### 2.5 Fault engine

One protocol:

```python
class Fault(Protocol):
    id: str                       # "n3-blackhole"
    target_kind: Literal["gnb", "cran", "nf", "ue_block", "link", "region"]
    def apply(self, lab: LabHandle, target: Entity) -> Applied   # returns undo info
    def clear(self, lab: LabHandle, applied: Applied) -> None
    def effect_present(self, lab: LabHandle, applied: Applied) -> bool  # mechanism check, not telemetry
```

- `faults/engine.py` keeps active injections, TTLs and the chaos scheduler (seeded Poisson; keep `chaos.py`'s logic).
- **Its only output is `AnswerKey.record(injection)`.** It never touches incidents or symptoms.
- Scenarios are YAML lists of `(at_s, fault, target_selector, ttl_s)`.
- The answer key lives in `.anl4-runtime/answer_keys/<run>.json`. The API returns it only for **closed runs** and only to the `admin` role.

### 2.6 Telemetry → detection → incidents

**Collector** (`telemetry/collector.py`, every 2 s; built from `collectors/live.py` and `extended.py`) emits typed **Signals**:

| Signal | Source |
|---|---|
| `ue.probe` {imsi, ok, latency_ms, error: timeout\|refused\|no_tunnel} | probe container last line + tunnel owner map |
| `ue.registered`, `ue.pdu_session` | UE container `nr-cli` status (per block, cached 10 s) |
| `gnb.ng_state` {up/down}, `gnb.running` | `nr-cli` + container state |
| `nf.up` per NF, `nf.metrics` (AMF gnb count, SMF sessions, UPF sessions, PFCP peers) | container state + `:9090/metrics` |
| `upf.route` {dn_route_present} | `ip route` in UPF (cheap, every 10 s) |
| `link.n3` {gtp_rx_rate} | UPF metrics delta |

**Detectors** (`detection/detectors.py`) are pure functions from a signal window to Symptoms. Each has a name, a debounce (N of M samples) and an entity:

- `probe_failure` (UE), `probe_latency_slo` (UE, > 150 ms p50 over 3 samples)
- `pdu_session_missing` (UE), `registration_failure` (UE)
- `gnb_ng_down` (gNB), `gnb_not_running` (gNB)
- `nf_down` (NF), `pfcp_peer_lost` (UPF), `amf_gnb_count_drop` (AMF)
- `upf_route_missing` (UPF), `n3_traffic_stall` (link)

**Correlator** (keep the LCA idea from `assurance/incidents.py`, but use a parent-index lookup instead of the O(n²) pairwise loop):
- It groups symptoms within a 10 s window by the lowest common ancestor in the topology tree.
- It opens or updates an incident with `scope` set to that ancestor and `symptoms` set to the evidence. **It does not assign a fault class.**
- It auto-resolves an incident once every symptom has been clear for 3 samples.

**One incident model and one store** (`incidents/`). `ManagedIncidentTracker` and the legacy monitor state machine in `console.py` are deleted. TMF642 alarms are a *view* of this store.

### 2.7 Agent: tools, harnesses, envelope

**Envelope.** Keep `contract/v1.py`. The envelope carries symptoms with `type`, `entity_id`, `first_seen` and `count`, and **`detail` is removed**. Scope is the LCA. There are no fault names anywhere.

**Read-only tools** (`harness/tools.py`). Each is exposed over HTTP and MCP through the existing gateway and has a scope check:

| Tool | Returns |
|---|---|
| `topology(scope)` | subtree: entities, links, addressing |
| `entity(id)` | entity + current signals |
| `probe_status(scope)` | per-UE ok/latency/error for the last 60 s |
| `ue_state(block_id)` | registration + PDU session per IMSI |
| `gnb_state(id)` | NG state, connected UE count, container state |
| `nf_status(id)` | up/down, restarts, key metrics |
| `nf_logs(id, grep?, tail≤200)` | last log lines (redacted keys) |
| `pfcp_sessions(upf_id)` | session count + peers |
| `routes(entity_id)` | `ip route` inside UPF/router |
| `ping(from_entity, to, count≤3)` | reachability from a gNB/UPF/UE tunnel |
| `recent_changes(scope)` | executor actions + topology revisions in last 15 min (**not** injections) |

**Harnesses:**
- `rules`: a baseline decision tree that uses **the same tools**. For example: probes fail for all UEs on one gNB and `gnb_state` is down → gnb-down. It is the honest floor any LLM must beat.
- `llm`: Deep Agents (or a plain tool-calling loop) with a system prompt about 5G troubleshooting and the tool list. The provider comes from `config.py` (Ollama `qwen3.5:9b` by default, Claude optional). It replaces `builtin.DeepAgentsV1Adapter`, `adapters/deepagents/*` and the legacy `harness/runner.py`.
- `remote`: keep the remote adapter (an HTTP partner harness) behind the same contract.

**Output:** a `Finding(root_entity, fault_class, confidence, evidence_refs)` plus ≤ 2 `Proposal`s. `fault_class` must be one of the catalog classes (§4.1) or `unknown`.

### 2.8 Executor and policy

- Actions (certified ones marked ✓):
  - `restart_gnb` ✓
  - `restart_nf` ✓ (UPF/AMF/SMF/edge)
  - `restore_route` ✓
  - `clear_link_impairment` ✓ (the lab equivalent of failing over to a protection path)
  - `reprovision_subscriber`
- Each action has preconditions, apply, and **verify from telemetry**: the detector symptoms for the scope are clear within 60 s. If verify fails, it rolls back.
- The real revision check is that `topology.current_rev` plus the incident's `updated_at` must match the proposal's. **This removes `revision=lambda: 0`.**
- **The approver identity comes from the bearer token**, not from the request body. Two-person approval requires two distinct authenticated users. The loopback console counts as one user, `local-operator`.
- Autonomy: a global level (L3/L4) plus a kill switch. The per-scope matrix is removed until it is needed.
- `fail_verification` and `ANL4_TEST_ACTIONS` move into test fixtures only.

### 2.9 Scoring (honest)

The answer key is joined to incidents **after** the incident closes or the run ends:

| Metric | Definition |
|---|---|
| `matched` | an incident whose scope contains the injection target and opened within `inject_at + 60 s` |
| `detect_s` | first *telemetry* symptom of the matched incident − `injected_at` |
| `diagnose_s` | harness `Finding.at` − `opened_at` |
| `rca_correct` | `finding.root_entity == key.target` **and** `finding.fault_class == key.fault_class` (partial credit 0.5 for entity only) |
| `action_correct` | first executed action ∈ `catalog[fault].accepted_actions` |
| `mttr_s` | last symptom cleared − `injected_at` |
| `missed` | injection with no matched incident (detection miss) |
| `false_positive` | incident with no injection in window (count; also chaos-free baseline run) |

A **run report** (JSON + Markdown) per chaos run or storyline shows these per incident and in aggregate, per harness. This replaces `incident_report.py` and `assurance/reporting.py` (no signing for now).

### 2.10 Security (minimum that must be true)

- One dependency, `require(role)`, guards **every** write route and the WebSocket. The loopback console is one implicit `operator`.
- Unauthenticated write routes found today must be fixed:
  - TMF `PATCH resource|alarm|serviceProblem`, `POST resourceOrder` (creates containers), `POST/DELETE hub` (lets anyone make the server POST to any URL)
  - `DELETE /api/harnesses/{name}`, `POST /api/harnesses/{name}/conformance`, `POST /api/harness/conformance/{name}`
  - `POST /api/partner/replay` (bearer only, no role check beyond partner scoping)
  - `POST /api/lab-profiles/{import,preview,{name}/plan}` and `/api/inventory/scenarios/{name}/preview` (these go away)
- `/api/tools/*` and `/mcp` keep gateway-token auth, which is correct.
- `ConsoleNetworkScope` (loopback/LAN source filter) stays.

### 2.11 TMF and show (trimmed)

- **TMF:** TMF639 resource (GET), TMF642 alarm (GET + PATCH ack, auth) and TMF652 order (POST add/remove gNB → topology revision → deployer, auth). Drop 656 (duplicate of 642), 630 hubs, 688 and the geographic endpoints. Keep one conformance test file.
- **Show:** the director keeps its storylines, but steps can no longer script the diagnosis. `propose` is removed, and a storyline step is `inject → await incident → await harness finding → await proposal → approve (if L3) → await verify → show score`. If the harness doesn't diagnose within budget, the wall says so. **The demo shows what really happened.** There are 3 storylines: *single cell down (L3)*, *N6 route lost (L4 auto)*, *rules vs LLM on the same fault*.

---

## 3. GUI spec

### 3.1 Problems with the current GUI

1. **Two UI stacks.** The React `frontend/` plus vanilla `web/`: show, director, config via an **iframe** inside React, and a partner portal on a separate page. Another **19 vanilla files (2,486 lines)** are still served but unreachable: `index.html`, `console.js`, `assurance.js`, `expo.*`, `topology.js`, `ues.js` and others.
2. **Five data channels for one page.** `/api/map` every 4 s, `/api/managed/status` every 4 s, `/api/assurance/state` every 5 s, `/api/ues` polled again in `ServicesView`, plus a WebSocket whose frames are stored and then mostly ignored (only `summary` is read).
3. **Status is invented in places:**
   - The core node always shows a green dot (`TopologyView.tsx:85`).
   - In `ServicesView` the UPF and edge status is copied from the gNB lane rather than measured.
   - Packet animation runs whenever there is no fault, even with no fresh data.
4. **The answer key leaks into the operator view.** The incident card shows "RCA correct" and "Detect 0.4 s" while the incident is open.
5. **Hard-coded remediation buttons** chosen by ID prefix (`startsWith("gnb-")` → restart; `"cran-"` → restore route). The UI decides the fix, not the agent.
6. **Approval identity is a free-text default** (`"arena-operator"`).
7. **"Inject fault" is the main header button.** The operator console is styled like a chaos tool. The lab controls and the ops view are not separated.
8. **Topology, Services and US map** are three views of the same thing with different status logic each. Inventory is a fourth.

### 3.2 Target information architecture (one React app)

Routes are kept in `frontend/src/routes/`. The shell has a left rail with 6 items plus a top status bar: lab health, open incidents, autonomy level, kill switch and user.

| Route | Purpose | Main content |
|---|---|---|
| `/network` (default) | "Is the network healthy, and where is it not?" | **One topology canvas.** Core NFs strip, then one *lane per C-RAN*: gNBs → UPF → edge app, with UE tiles (IMSI tail, tunnel IP, latency) under each gNB. Every color comes from a signal with an age. Tiles older than 6 s turn grey ("stale"). Click any entity → **right inspector**: identity, live signals with sparkline, recent symptoms, and the incidents that touch it. A map/schematic toggle reuses the MapLibre component for geography instead of a separate tab. |
| `/incidents` | Work an incident | **Three panes.** Left: incident list (open first, scope name, age, severity, symptom count). Middle: **timeline**, a single ordered stream: symptoms → incident opened → harness started → each tool call (name, args, status, duration) → finding → proposals → approval → action → verify → resolved. Right: **decision panel**: finding with evidence links, proposals with *Approve / Decline* (identity from token; shows "1 of 2 approvals"), kill switch state, autonomy level. **No score is shown until the incident is closed**, and then only under a collapsed "Scoring" section. |
| `/lab` | Faults and chaos (lab mode only) | Fault catalog grouped by layer (RAN, transport, core, subscriber, capacity), each with its target picker built from topology. Active injections with TTL countdown and *Clear*. Chaos runner: seed, rate, fault set, duration; *Start / Stop*. After a run: **run report** (per-incident table from §2.9, aggregate, per harness). The answer key is shown here only after the run ends. |
| `/agents` | Harnesses | Registered harnesses (rules, llm, remote) with model, provider and status. A/B replay: pick a closed incident and run N harnesses → side-by-side findings, tool-call counts, latency, **correct vs answer key**. Conformance results. |
| `/build` | Topology | A form editor for `TopologySpec` (C-RANs, gNBs per C-RAN, UEs per gNB, city), plus YAML view. *Plan* shows a diff (containers to add/remove). *Apply* streams job events. Revision history. |
| `/settings` | Admin | Model provider + test connection, autonomy defaults, users/tokens (admin). |
| `/show` and `/director` | Expo wall + control | Fullscreen React routes, ported from `web/show.js` and `director.js`. They use the same live store and the same topology canvas in "wall" style (large type, no controls). |

### 3.3 Data and state rules

- **One live channel.** `/ws/live` (authenticated) streams `topology_rev`, `signals` (per entity: status, age, key values), `incidents`, `harness_runs`, `injections` (lab mode, without answer fields) and `job`. Keep the existing snapshot/delta protocol. The client keeps one store (Zustand or `useSyncExternalStore`), and every view reads from it. **No polling timers**, except fetch-on-open for heavy detail (timeline, reports).
- **Status has provenance.** Every status shown carries `as_of`. A component never derives one entity's health from another's.
- **Names.** `entity.name` is shown everywhere and `entity.id` only in the inspector, in monospace. One `useEntity(id)` hook.
- **Writes.** One `api()` helper. The token comes from the session, and errors show as a toast with the server's `detail`.
- **Visual language.** Keep the dark theme and tokens (`--arena-green #76B900`, UP teal `#2DD4BF`, CP blue `#4FA3FF`, fault `#FF4D4F`, agent `#FFB020`, L4 `#B57BFF`). Status uses color **and** shape or text (✓ / ! / ×), not color alone. The timeline uses the agent color for harness events and the fault color for symptoms.
- **Empty states** say what to do: "No topology deployed. Open Build to apply laptop-3cran".
- **No iframes, no vanilla pages.** `web/` is deleted when the last route is ported.

### 3.4 Components to build (and what they replace)

| New component | Replaces |
|---|---|
| `TopologyCanvas` (SVG, lanes; `variant="console"\|"wall"`) | `TopologyView`, `ServicesView`, `InventoryView`, `web/show.js` drawing, `web/topology.js` |
| `GeoMap` (MapLibre, entities + links + status from store) | `MapView` (595 lines; keep the map setup, drop its own data loading and the "add gNB" form, which moves to Build) |
| `Inspector` | ad-hoc tooltips/titles |
| `IncidentList`, `IncidentTimeline`, `DecisionPanel` | `IncidentsView` |
| `FaultCatalog`, `ActiveInjections`, `ChaosRunner`, `RunReport` | `FaultDrawer`, `web/fault-scenarios.js` |
| `HarnessTable`, `ReplayCompare` | `HarnessesView`, `web/partner.js` |
| `SpecEditor`, `PlanDiff`, `JobLog` | `DeploymentsView`, `web/lab-profiles.js`, `web/deployments.js`, config iframe |
| `SettingsPage` | `web/settings.js` |
| `ShowWall`, `DirectorPanel` | `web/show.*`, `web/director.*`, `web/expo*` |

---

## 4. Content (the focus)

The value of the project is in the fault catalog, the detector rules, the tools and the storylines, not in test counts. This section is the specification the coding model must implement faithfully.

### 4.1 Fault catalog v4 (12 faults, each with a distinct telemetry signature)

The current 22 mechanisms are cut to the 12 below. A fault is in the catalog only if **its signature is observable** and **some tool output distinguishes it** from the others. The dropped ones are listed in §4.2.

| # | Fault id (class) | Target | Mechanism (existing code to reuse) | Expected signature (detectors) | What distinguishes it (tool evidence) | Accepted actions |
|---|---|---|---|---|---|---|
| 1 | `gnb-down` | gNB | stop gNB container | `gnb_not_running`, `gnb_ng_down`, `probe_failure` on all UEs of that gNB, `amf_gnb_count_drop` | `gnb_state` → container exited | `restart_gnb` |
| 2 | `n2-sctp-loss` | gNB | iptables drop SCTP 38412 gNB→AMF | `gnb_ng_down` with gNB **running**; existing sessions may persist, then UEs deregister | `gnb_state` running + NG down; `ping gNB→AMF` ok (IP fine, SCTP blocked) | `clear_link_impairment` |
| 3 | `n3-blackhole` | gNB↔UPF link | iptables drop UDP 2152 | `probe_failure` (timeout) on all UEs of gNB, NG **up**, PDU sessions **present**, `n3_traffic_stall` | `ue_state` sessions up but probe timeouts; `pfcp_sessions` normal | `clear_link_impairment` |
| 4 | `fiber-cut` | C-RAN | disconnect fronthaul network for all gNBs of a C-RAN | `gnb_ng_down` for **every** gNB in C-RAN → LCA = C-RAN | all gNBs running, all NG down, `ping gNB→AMF` fails | `clear_link_impairment` |
| 5 | `upf-down` | UPF | stop UPF container | `nf_down(upf)`, `pfcp_peer_lost`, `probe_failure` on whole C-RAN | `nf_status(upf)` exited | `restart_nf` |
| 6 | `n4-pfcp-loss` | UPF | iptables drop UDP 8805 SMF↔UPF | `pfcp_peer_lost`; new sessions fail, existing traffic may keep working for a while | UPF running, `pfcp_sessions` peers 0, SMF log heartbeat errors | `clear_link_impairment` |
| 7 | `n6-route-lost` | UPF | `ip route del` DN route in UPF | `upf_route_missing`, `probe_failure` (timeout) on whole C-RAN, PFCP fine | `routes(upf)` missing DN route | `restore_route` |
| 8 | `edge-down` | edge app | stop edge container | `nf_down(edge)`, `probe_failure` with **refused/unreachable** on C-RAN | UPF healthy, routes ok, `nf_status(edge)` exited | `restart_nf` |
| 9 | `n3-latency` | gNB↔UPF link | `tc netem delay 250ms` (from `n3-reorder` code) | `probe_latency_slo` only; no failures | probes ok but latency ↑ on one gNB only | `clear_link_impairment` |
| 10 | `amf-down` | AMF | stop AMF | `nf_down(amf)`, `gnb_ng_down` on **all** gNBs; existing user plane keeps working briefly | LCA = region/core; UPF fine | `restart_nf` |
| 11 | `subscriber-deprovisioned` | UE block | remove IMSIs from DB, restart UE block | `registration_failure` on that block only | `nf_logs(amf, grep=imsi)` shows auth/subscriber reject | `reprovision_subscriber` |
| 12 | `wrong-subscriber-key` | UE block | change K in DB, restart UE block | `registration_failure` on that block only | AMF/AUSF log "MAC failure" vs "user unknown" (distinguishes from #11) | `reprovision_subscriber` |

Faults 11 and 12 and faults 3 and 9 are deliberate **near-twins**. They test whether the agent reads evidence or only pattern-matches the scope.

For every fault the catalog entry carries: `id`, `layer`, `target_kind`, `mechanism`, `expected_detectors` (list), `accepted_actions` (list), `distinguishing_tool` (string, for docs/UI), `min_ttl_s`.

### 4.2 Dropped from the catalog (and why)

- `ausf-down`, `nrf-down`, `pcf-down`, `udr-down`: no distinct signature in a 2 s window. These are optional extras later.
- `n3-mtu-mismatch`, `n3-reorder-duplicate`: HTTP probes rarely show them. `n3-reorder`'s netem code is reused for `n3-latency`.
- `registration-storm`, `ue-pool-exhausted`, `upf-cpu-starved`: these are capacity tests, not faults to diagnose. Keep them as optional *load scenarios*.
- `tac-not-served`: it only shows at UE start. Revisit later.
- `return-route-lost`: legacy router topology.
- Legacy `CATALOG` (`n6-outage`, `dnn-mismatch`, `edge-app-down`, `gnb-down` on the Compose lab): this goes with the legacy lab.

### 4.3 Scenario library v4 (6 YAML files)

1. `single-cell-down`: #1 on one gNB.
2. `transport-mix`: #3, then #7 on another C-RAN, 90 s apart.
3. `fiber-cut`: #4; tests LCA grouping (one incident, not N).
4. `near-twins`: #11 on block A and #12 on block B, concurrently.
5. `degradation`: #9 only (no hard failure).
6. `quiet-baseline`: 10 minutes with **no** injections, used to count false positives.

### 4.4 Rules harness decision table (baseline content)

`harness/rules.py` implements this table using tool calls only:

```
if any gnb in scope: gnb_state.container != running        -> gnb-down(gnb)
if all gnbs in a cran: ng down and running                  -> fiber-cut(cran)
if one gnb: ng down and running                             -> n2-sctp-loss(gnb)
if nf_status(upf) down                                      -> upf-down(upf)
if nf_status(amf) down                                      -> amf-down(amf)
if routes(upf) lacks DN route                               -> n6-route-lost(upf)
if nf_status(edge) down                                     -> edge-down(edge)
if pfcp_sessions(upf).peers == 0                            -> n4-pfcp-loss(upf)
if ue_state sessions up and probe timeouts on one gnb       -> n3-blackhole(link)
if probes ok and latency SLO breached on one gnb            -> n3-latency(link)
if registration failures on one block: nf_logs(amf) "MAC"   -> wrong-subscriber-key(block)
                                       else "unknown"/reject-> subscriber-deprovisioned(block)
else                                                        -> unknown
```

The LLM harness gets the **same tools and the catalog's class names**, but not this table. A/B comparison then means something.

### 4.5 LLM harness prompt content (outline)

- Role: a 5G core/RAN troubleshooting engineer. The lab is Open5GS + UERANSIM.
- A short architecture primer: N2/N3/N4/N6, what each NF does, what a gNB NG state means.
- The procedure: confirm the blast radius (`probe_status`), separate control plane from user plane (`gnb_state`, `ue_state`), localize (`routes`, `pfcp_sessions`, `ping`), then confirm with logs. Stop once you have evidence.
- Output: strict JSON `HarnessResult`, `fault_class` from the given list or `unknown`, with ≤ 2 proposals from the given action list.
- Budget: ≤ 15 tool calls and 120 s.

---

## 5. Delete and merge list

| Delete | Reason / replaced by |
|---|---|
| `compose.yaml`, `lab/` (legacy Compose configs), `network/lab.py`, `orchestrator/docker_driver.py`, `orchestrator/reconcile.py`, `orchestrator/expansion.py`, `orchestrator/render.py` legacy parts | Legacy lab → `lab/deployer.py` |
| `orchestrator/drivers/`, `orchestrator/placement.py` | Unused by the deployer; multi-host deferred (D20) |
| `domain/scenario.py` (3 generators), `domain/lab_profiles.py`, `domain/profile_store.py`, `domain/profile.py`, `profiles/` | → `topology/generator.py` + `topologies/*.yaml` |
| `domain/store.py` (SQLite/SQLModel) | → `topology/store.py` (revisioned JSON) |
| unused entities in `domain/models.py` | YAGNI |
| `network/changes.py` | → topology revision + deployer diff |
| `faults/advanced.py`, `faults/scenarios.py` (`prepare`), `assurance/injectors.py`, legacy `faults/catalog.CATALOG` | → `faults/engine.py` + `mechanisms.py` |
| `assurance/managed.py` (`ManagedIncidentTracker`), monitor state machine + `diagnose_incident` + `N6_REPAIR` in `console.py` | → `incidents/` |
| `assurance/runner.py` incident creation, `state.inject` incident creation | Injection never opens incidents |
| `harness/builtin.py`, `harness/runner.py`, `harness/adapters/deepagents/*` | → `harness/llm.py` |
| `harness/adapters/rules/adapter.py` | → `harness/rules.py` (tool-based) |
| `assurance/reporting.py` signing, `assurance/runbooks.py`, `incident_report.py` | → `scoring/report.py` |
| `console.py`, `diagnose.py`, `labctl.py`, `model_config.py` (root) | → `anl4/app.py`, `anl4/config.py` |
| `api/lab_profiles.py`, `api/deployments.py`, `api/managed.py`, `api/inventory.py`, `api/fault_scenarios.py` | → `api/topology.py`, `api/lab.py`, `api/faults.py` |
| `tmf` 656/630/688/geographic endpoints, hub callbacks | Out of scope |
| `web/` (all) | → React routes |
| `deploy/m4_acceptance.py`, `deploy/acceptance.py`, `deploy/laptop_demo*` | → `anl4 acceptance` |
| env flags `ANL4_ASSURANCE_SYMPTOMS`, `ANL4_TEST_ACTIONS`, `ANL4_FRONTHAUL_POOL`, `ANL4_TMF_STACK`, `ANL4_TMF_PROFILE` | → `config.py` |

Expected outcome: a backend of roughly 40 % fewer lines, and one UI.

---

## 6. Execution plan

Each work item lists **Goal, Change, Done when, Tests (max)**. A "live check" needs a deployed lab.

### Phase 0: Stop the bleeding (½ day)

**WI-01 Tag and freeze.**
- Change: `git tag pre-v4`. Create the branch `v4`. Add these rules to `CLAUDE.md` / `AGENTS.md` (§0) so every coding session sees them.
- Done when: the tag exists and the rules are in the repo.

**WI-02 Close unauthenticated writes.**
- Change: add `require(role)` to `api/security.py`. Apply it to every route listed in §2.10 and to `/ws/live`, which needs a token query param or loopback. Remove `DecisionRequest.user`; the approver comes from `bearer_user` or `local-operator`.
- Done when: a script that walks `app.routes` finds no POST/PUT/PATCH/DELETE without a guard.
- Tests (max 2): the route walker test, and two-person approval needing two distinct tokens.

**WI-03 Delete the dead vanilla UI.**
- Change: delete the 19 unreferenced `web/` files (listed in §3.1). Stop redirecting `/expo.html`.
- Done when: `/show`, `/director`, `/config.html` and `/partner.html` still load.
- Tests: 0.

### Phase 1: One topology, one lab (3–4 days)

**WI-04 `config.py`.**
- Change: a pydantic-settings `Settings`: stack name, runtime dir, limits, model provider, LAN subnet and autonomy defaults. Replace every `os.environ` read in `anl4/` and `console.py`.
- Done when: `grep -r "os.environ" anl4` only shows `config.py`.
- Tests: 0.

**WI-05 Topology model and generator.**
- Change: create `topology/models.py` (slim entities from §2.3), `topology/generator.py` (from `generate_managed` with every constant removed; names and coordinates from `data/cities/dallas.yaml`; a per-UPF UE pool) and `topology/addressing.py`.
- Add `topologies/laptop-1cran.yaml`, `laptop-3cran.yaml` and `demo-6cran.yaml`.
- Done when: `python -m anl4 topology show topologies/laptop-3cran.yaml` prints a valid tree. Changing `ues_per_gnb` changes only UE entities.
- Tests (max 3): deterministic output, no address overlap, limits enforced.

**WI-06 Topology store.**
- Change: `topology/store.py` with revisioned JSON and `diff(a, b)`. Delete `domain/store.py` and its SQLite file use. Point `api/map.py` and the TMF mapping at the store.
- Done when: the console starts with no SQLite file.
- Tests (max 1): the diff of adding a gNB lists exactly gNB, UE block, subscribers and links.

**WI-07 Deployer.**
- Change: build `lab/deployer.py` from `ManagedCore`:
  - `plan(old, new)` → steps and `apply(steps)`.
  - IPs come from the topology, not offsets.
  - One stack-name constant.
  - Concurrent gNB/UE start after the core is ready.
  - Images from `lab/images.py`.
- CLI: `anl4 up <spec>`, `anl4 apply <spec>` (diff and apply), `anl4 down`, `anl4 status`.
- Delete `managed_core.py`, `expansion.py`, `reconcile.py`, `docker_driver.py`, `network/changes.py`, `orchestrator/design.py`, `drivers/` and `placement.py`.
- Done when (**live**): `anl4 up laptop-3cran` → all probes healthy. `anl4 apply` with one more gNB adds only that gNB's containers. `anl4 down` leaves no `anl4.stack` containers or networks.
- Tests (max 1): `plan()` for add/remove using fake topologies (pure).

**WI-08 Remove the legacy Compose lab.**
- Change: delete `compose.yaml`, `lab/` configs, `network/lab.py`, the legacy monitor/diagnose/N6_REPAIR code in `console.py`, and `diagnose.py` / `labctl.py` / `model_config.py`. Move what's left of `console.py` into `anl4/app.py`. Delete `domain/scenario.py`, `lab_profiles.py`, `profile*.py`, `profiles/`, `api/lab_profiles.py`, `api/inventory.py` scenario preview, `api/deployments.py` and `api/managed.py`. Add `api/topology.py`:
  - `GET current`
  - `GET revisions`
  - `POST plan` (spec → diff)
  - `POST apply`, which streams job events on WS
- Done when: `uvicorn anl4.app:app` serves; `grep -ri "compose" anl4` finds nothing; the frontend Deployments tab is temporarily wired to the new endpoints (rebuilt in Phase 6).
- Tests: 0 (covered by the WI-07 live check).

### Phase 2: One fault engine (2 days)

**WI-09 Fault protocol and mechanisms.**
- Change: create `faults/base.py` and `faults/mechanisms.py`. Port the 12 faults from §4.1 out of `assurance/injectors.py` and `faults/advanced.py` (keep the docker, iptables and netem code). Each fault implements `apply`, `clear` and `effect_present`. `faults/catalog.py` holds the §4.1 metadata.
- Delete `advanced.py`, the inject/inverse in `scenarios.py`, `assurance/injectors.py` and `CATALOG`.
- Done when (**live**): `anl4 fault apply <id> <target>` then `anl4 fault clear` for each of the 12 faults leaves the lab healthy, and `effect_present` is true while the fault is applied.
- Tests: 0 unit; the live check is WI-27's `faults` stage.

**WI-10 Engine, answer key, chaos.**
- Change: `faults/engine.py` handles active injections, TTL and the chaos scheduler (reuse `chaos.py`). `scoring/answer_key.py` handles sealed storage. Scenario YAML runner (§4.3). **Delete incident creation from `runner._step` and `state.inject`.**
- API `api/faults.py`:
  - `GET catalog`
  - `POST injections`
  - `DELETE injections/{id}`
  - `POST chaos/start|stop`
  - `GET runs/{id}/answer-key` (admin, closed runs only)
- Done when: injecting a fault creates **no** incident until telemetry sees it, which you can confirm before Phase 3 lands.
- Tests (max 2): chaos schedule determinism by seed; the answer key is not readable while the run is open.

### Phase 3: Telemetry → detection → incidents (3 days)

**WI-11 Collector and signals.**
- Change: `telemetry/collector.py` produces the signals in §2.6, built from `collectors/live.py` and `extended.py`. It publishes on `telemetry/bus.py` and keeps a 5-minute ring per entity. Remove the positional `zip()` fallback in `api/map.py`.
- Done when (**live**): `GET /api/signals?entity=<gnb>` shows `gnb.ng_state` flipping on `gnb-down`.
- Tests: 0.

**WI-12 Detectors.**
- Change: `detection/detectors.py` implements the 11 detectors in §2.6 as pure functions over the signal window, with debounce.
- Done when (**live**): each of the 12 faults produces at least the `expected_detectors` in its catalog entry within 15 s. The WI-27 stage `detect` reports this as a table.
- Tests (max 4): table-driven over recorded signal windows; one fixture per layer (RAN, transport, core, subscriber).

**WI-13 Correlator and incident store.**
- Change: `detection/correlator.py` does LCA grouping with a parent index, a 10 s window and auto-resolve. `incidents/store.py` + `model.py` hold one model. Delete `assurance/incidents.py` store parts, `assurance/managed.py` and `ManagedIncidentTracker`. TMF642 maps from the new store.
- Done when (**live**): `fiber-cut` → exactly one incident scoped to the C-RAN; `n3-blackhole` → one incident scoped to the gNB (or link); `quiet-baseline` for 10 min → 0 incidents.
- Tests (max 3): LCA grouping, the window split, and auto-resolve.

### Phase 4: Real tools, real agent (3–4 days)

**WI-14 Tools.**
- Change: `harness/tools.py` implements the 11 tools in §2.7 over the lab and telemetry, wired through the existing `ToolGateway` (HTTP + MCP). `get_incident` returns the envelope view only (no `detail`). `recent_changes` excludes injections.
- Done when (**live**): each tool returns useful output on a faulted lab, and `grep` on tool outputs during a run never finds a fault id.
- Tests (max 2): scope enforcement; the no-leak check (envelope plus every tool output on a fixture contains no catalog fault id).

**WI-15 Rules harness.**
- Change: `harness/rules.py` implements the §4.4 table using tools only. Delete the old rules adapter.
- Done when (**live**): on each of the 12 faults, the rules harness gets the correct `root_entity` and `fault_class` in ≥ 10/12, and the result is reported honestly.
- Tests (max 1): the decision table over stubbed tool responses (one table-driven test).

**WI-16 LLM harness.**
- Change: `harness/llm.py` is a tool-calling loop (Deep Agents or a plain loop) using the §4.5 prompt and a provider from config (Ollama default; Claude optional). It streams `HarnessEvent`s for every tool call. Delete `builtin.py`, `runner.py` and `adapters/deepagents/`.
- Done when (**live**): it runs on all 12 faults and its results are recorded. **No accuracy target.** Record the number; that number *is* the content.
- Tests: 0 (covered by contract conformance).

**WI-17 Harness runner and replay.**
- Change: on incident open → run the configured harness(es) with a gateway token → store the `HarnessRun` with events, finding, proposals and timing. Replay = same incident, several harnesses, **compared against the answer key** after close (fix `replay.py`'s "agreement" to "correct vs key").
- Done when: the timeline API shows tool calls for every run.
- Tests (max 1): the contract round trip through the conformance kit (keep `harness/conformance.py`, trimmed).

### Phase 5: Executor and honest scoring (2 days)

**WI-18 Actions with telemetry verification.**
- Change: build `executor/` from `assurance/executor.py`, using the 5 actions in §2.8. Verify = scope symptoms clear within 60 s, otherwise roll back. Add the real revision check and the token-based approver. Remove `fail_verification` from production code.
- Done when (**live**): `restart_gnb` on `gnb-down` → verify passes and the incident auto-resolves.
- Tests (max 3): policy (L3 waits, L4 certified executes, kill switch blocks); a stale revision is rejected; failed verify → rollback, using a fake action.

**WI-19 Scoring and run report.**
- Change: `scoring/score.py` implements §2.9 and `scoring/report.py` writes JSON + Markdown per run. Delete `assurance/evaluation.py`, `reporting.py`, `runbooks.py` and `incident_report.py`.
- Done when: a chaos run produces a report with matched, missed, false positives and per-harness RCA.
- Tests (max 3): matching (correct, wrong class, wrong entity); a missed detection; a false positive.

### Phase 6: GUI rebuild (5–6 days)

**WI-20 Live store and shell.**
- Change: build the app shell (left rail, status bar) and one WS client store. Delete the polling timers and `App.tsx` tab logic. Add the routes skeleton.
- Done when: the network tab updates without polling (check in the network panel).

**WI-21 `TopologyCanvas` + `Inspector` (`/network`).**
- Change: build per §3.2/§3.4 with staleness and per-entity status. Add the map toggle using the trimmed `GeoMap`. Delete `TopologyView`, `ServicesView` and `InventoryView`.
- Done when (**live**): `gnb-down` → that gNB and its UEs turn red within 6 s and the UPF stays green. The core strip shows a real AMF/SMF/UPF state.

**WI-22 Incidents (three-pane).**
- Change: build `IncidentList`, `IncidentTimeline` (symptoms, harness tool calls, finding, proposals, actions, verify) and `DecisionPanel` (approve/decline with token identity). No score while open. Delete `IncidentsView`.
- Done when: a user can follow one fault from first symptom to resolution on one screen.

**WI-23 Lab (`/lab`).**
- Change: build `FaultCatalog` with a topology target picker, `ActiveInjections`, `ChaosRunner` and `RunReport`. Delete `FaultDrawer` and the header inject button. Hide the Lab route unless lab mode is enabled.

**WI-24 Agents + Build + Settings.**
- Change: `/agents` gets the harness table, replay compare and conformance. `/build` gets the spec editor, plan diff and job log. `/settings` gets the model provider, autonomy and users. Delete `DeploymentsView`, `HarnessesView`, the config iframe and `web/{config,partner,settings,lab-profiles,fault-scenarios,deployments}*`.

**WI-25 Show + Director in React.**
- Change: `/show` is a wall variant of `TopologyCanvas` plus a story caption and the current step. `/director` is the storyline picker, start/skip/stop and the step log. Storyline engine changes per §2.11: remove `propose`, add `await_*` steps. Cut to 3 storylines. Delete `web/` entirely.
- Done when (**live**): the "single cell down" storyline runs end to end, and the wall shows the real harness finding (or "undetermined").

GUI tests: **none in pytest.** One Playwright smoke (`frontend/e2e/smoke.spec.ts`, max 3 checks: network renders, incident timeline renders, lab inject → incident appears). It runs only in the live acceptance.

### Phase 7: TMF trim (1 day)

**WI-26 TMF 639/642/652 only.**
- Change: map from the topology store and the incident store. Add auth on PATCH/POST. Order → topology revision → deployer job. Delete 656, 630 hubs, 688, the geographic endpoints and httpx callbacks.
- Tests (max 3): 639 list/get shape, 642 ack needs auth, and a 652 order creates a revision (deployer faked).

### Phase 8: Acceptance (1 day, then on every phase)

**WI-27 `python -m anl4 acceptance [--quick]`.**
- Change: one script, replacing `deploy/*acceptance*`, that runs stages against a live lab and writes `reports/acceptance-<date>.md`:
  1. `deploy`: `up laptop-3cran`; all probes healthy within 180 s; `apply` +1 gNB / −1 gNB.
  2. `faults`: each of the 12 faults: apply → `effect_present` → clear → healthy.
  3. `detect`: each fault → expected detectors fire within 15 s → one incident with the expected scope.
  4. `diagnose`: rules and llm on each fault → findings (table: correct/incorrect, tool calls, seconds).
  5. `remediate`: L3 approve and L4 auto on `gnb-down` and `n6-route-lost` → verify → resolved.
  6. `baseline`: 10-minute quiet run → false positives (**must be 0**).
  7. `show`: one storyline end to end.
  8. `ui`: the Playwright smoke.
- `--quick` runs stages 1, 3 (3 faults) and 5.
- **This report replaces the "status" section of plan-v3.** Numbers come from this file only.

**WI-28 Docs.**
- Change: rewrite `README.md` (quick start, architecture diagram from §2.2, fault catalog table, how to add a harness). Mark `plan-v2.md`, `plan-v3.md` and `review.md` as superseded in their first line.

### Rough timeline

About 4 weeks for one person working with a coding model:
- Phase 0: ½ day
- Phase 1: 4 days
- Phase 2: 2 days
- Phase 3: 3 days
- Phase 4: 4 days
- Phase 5: 2 days
- Phase 6: 6 days
- Phase 7: 1 day
- Phase 8: 1 day, plus re-runs

**Critical path:** 1 → 2 → 3 → 4. The GUI (Phase 6) can start after WI-13, against the live store.

---

## 7. Test strategy (160 → ~30)

**Principle:** pytest covers **pure logic whose bugs are subtle** (correlation, scoring, policy, diffing, security). Everything about whether the 5G lab behaves is checked by **the live acceptance run**, which produces an evidence report instead of a green dot. No tests of route shapes, dataclass round trips, or mocks being called.

### 7.1 Kept or new tests (target ≤ 30, in ≤ 10 files)

| File | Tests | Covers |
|---|---|---|
| `tests/test_topology.py` | 4 | generator determinism, no overlaps, limits, diff of add-gNB |
| `tests/test_deployer_plan.py` | 1 | plan add/remove (pure) |
| `tests/test_faults.py` | 2 | chaos determinism, answer key sealed while open |
| `tests/test_detection.py` | 7 | 4 detector fixtures (one per layer) + LCA, window split, auto-resolve |
| `tests/test_harness.py` | 4 | tool scope, **no answer leak**, rules decision table, contract conformance |
| `tests/test_executor.py` | 3 | policy levels and kill switch, stale revision, verify→rollback |
| `tests/test_scoring.py` | 3 | match outcomes, missed, false positive |
| `tests/test_security.py` | 2 | every write route guarded, two-person needs two tokens |
| `tests/test_live_delta.py` | 1 | snapshot/delta protocol (keep from `test_live.py`) |
| `tests/test_tmf.py` | 3 | 639 shape, 642 ack auth, 652 order → revision |
| **Total** | **30** | |

Mark anything that needs Docker with `@pytest.mark.lab`, and exclude it by default. The live checks live in `anl4 acceptance`, not in pytest.

### 7.2 Current test files: what happens to each

| Current file (tests) | Action |
|---|---|
| `test_assurance_core.py` (25) | keep ~5 ideas → `test_detection.py` / `test_executor.py`; delete rest |
| `test_tmf.py` (17) | → 3 |
| `test_reports.py` (10), `test_profiles.py` (10) | delete (code deleted) |
| `test_assurance_injectors.py` (12), `test_injections.py` (0) | delete (mock-heavy; live acceptance covers faults) |
| `test_harness_v1.py` (9), `test_harness_m5.py` (7), `test_harness_boundary.py` (1) | → `test_harness.py` (4) |
| `test_drivers.py` (8), `test_placement.py` (7), `test_lab_profiles.py` (2), `test_orchestrator.py` (4), `test_design.py` (3), `test_changes.py` (6), `test_inventory.py` (3) | delete (code deleted) → `test_topology.py` / `test_deployer_plan.py` |
| `test_assurance_api.py` (8), `test_managed_api.py` (5), `test_map_api.py` (2), `test_ues.py` (3), `test_managed_assurance.py` (1) | delete (route-shape tests) |
| `test_auth_roles.py` (2), `test_console_network.py` (2) | → `test_security.py` (2) |
| `test_live.py` (4) | → `test_live_delta.py` (1) |
| `test_show.py` (3), `test_fault_scenarios.py` (3), `test_assurance_runner.py` (2), `test_telemetry.py` (1) | delete; show and scenarios are covered by acceptance stages |

---

## 8. Decisions (v4), overriding plan-v3's D1–D20 where they conflict

| # | Decision |
|---|---|
| D21 | One lab: the managed per-C-RAN stack. The legacy Compose lab is deleted. |
| D22 | One topology source: YAML spec → generator → revisioned JSON. No SQLite inventory. |
| D23 | Injection writes only to the sealed answer key. Incidents come only from telemetry detectors. |
| D24 | Harnesses see only symptoms, scope and tool output. No fault names. Rules and LLM use the same tools. |
| D25 | Scores are computed after close against the answer key and shown only after close. Missed detections and false positives are always reported. |
| D26 | Approver identity comes from authentication, never from the request body. |
| D27 | One React UI. `web/` is removed. No iframes. One WS live store, no polling. |
| D28 | The fault catalog is 12 faults with distinct signatures (§4.1). A fault without an observable signature is not in the catalog. |
| D29 | pytest ≤ 30 tests of pure logic. Lab behavior is proven by `anl4 acceptance` reports. Plan status numbers come only from those reports. |
| D30 | Multi-host, drivers, placement, TMF hubs/688/656, partner portal, report signing and runbooks remain out of scope (D20 retained). |

---

## 9. Risks

| Risk | Mitigation |
|---|---|
| Detectors are noisy on a laptop (CPU spikes → probe timeouts) | Debounce N-of-M; `quiet-baseline` false-positive gate must be 0 before Phase 4. |
| `nr-cli` calls are slow with many UEs | Cache per block for 10 s; probes carry the fast path. |
| A local LLM (9B) diagnoses poorly | That is a valid result. Report it. Offer a Claude provider for comparison; the rules baseline sets the floor. |
| A coding model re-adds parallel systems | §0 rules in `AGENTS.md`; review every diff for new modules that duplicate a deleted one; the delete list in §5 is part of each WI's "done when". |
| Near-twin faults (11/12) are indistinguishable in logs on this Open5GS version | Verify in WI-09. If the logs don't differ, drop #12 and say so in the catalog. |
