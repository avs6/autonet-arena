# ANL4: autonomous network lab

A live 5G lab (Open5GS core and UERANSIM radio in Docker) in which **telemetry opens incidents**, **harnesses diagnose them with read-only tools**, and an **executor applies only approved, verified fixes**. A fault engine breaks the network on purpose and keeps a sealed answer key, so every run can be scored honestly afterwards.

<p align="center">
  <img src="docs/images/self-healing.webp" width="100%" alt="The console's service path during a live fault: the user plane and subscribers turn red, the harness diagnoses a lost route, and traffic recovers">
</p>
<p align="center"><sub>A real fault on the live lab, in real time. The UPF loses its route to the edge and all 16 subscribers drop. Telemetry opens the incident, the <code>rules</code> harness names the cause in 8.3 s, and recovery is verified at 16.5 s.</sub></p>

The design is [plan-v4.md](plan-v4.md); what comes next is in [ROADMAP.md](ROADMAP.md). Rules for coding agents are in [AGENTS.md](AGENTS.md).

```
fault engine ──► lab (Docker) ──► telemetry ──► detectors ──► correlator ──► incident
      │                                                                          │
 answer key                                   harness (rules / LLM / remote) ◄───┘ via tool gateway
      │                                                  │ finding + proposal
      └──────────────► scoring ◄── executor (L3 approve / L4 auto, verify from telemetry)
```

## See it work

<table>
<tr>
<td width="50%" valign="top">
<a href="docs/images/signalling-ladder.png"><img src="docs/images/signalling-ladder.png" alt="Signalling ladder between UE, gNodeB, AMF, SMF and UPF, with failed messages in red"></a>
<p><b>Signalling ladder.</b> What the 5G functions said to each other while a gNodeB failed, was diagnosed and came back.</p>
</td>
<td width="50%" valign="top">
<a href="docs/images/map-outage.jpg"><img src="docs/images/map-outage.jpg" alt="Network map with the Las Colinas site down and 0 of 8 UEs served"></a>
<p><b>Network map.</b> The same outage by location. Las Colinas is down, and the harness is about to start.</p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<a href="docs/images/incident-replay.png"><img src="docs/images/incident-replay.png" alt="Incident replay paused with the gNodeB in red, beside the finding and the verified fix"></a>
<p><b>Incident replay.</b> Scrub through any incident, with the finding, the evidence and the fix alongside.</p>
</td>
<td width="50%" valign="top">
<a href="docs/images/harness-leaderboard.png"><img src="docs/images/harness-leaderboard.png" alt="Leaderboard comparing the rules and LLM harnesses on the same five faults"></a>
<p><b>Harness leaderboard.</b> Each harness works alone on the same faults and is scored against the sealed answer key.</p>
</td>
</tr>
</table>

<sub>Map data: Esri, HERE, Garmin, USGS, EPA, NPS, © OpenStreetMap contributors.</sub>

## Quick start

Needs Docker Desktop and Python 3.12. Node 20+ is needed only to rebuild the UI.

```powershell
uv venv .venv; uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.venv\Scripts\python.exe -m anl4 up laptop-3cran      # deploy or reconcile: 3 C-RANs, 5 gNodeBs, 32 UEs
.venv\Scripts\python.exe -m anl4 serve                # console at http://127.0.0.1:8184
```

Rebuild the UI after changing `frontend/`:

```powershell
cd frontend; npm install; npm run build
```

### Stopping and starting the lab

The lab shows up in Docker Desktop as one group, `anl4-lab`. There is no compose file: the containers come from the topology
spec, and the deployer adds the labels that group them and give their start order. Stop the console first, or at L4 it will
treat the stopped containers as faults.

```powershell
docker compose -p anl4-lab stop
docker compose -p anl4-lab start
```

If anything is missing or has no traffic afterwards, `python -m anl4 up laptop-3cran` starts what is stopped and repairs the
rest. Do not use `docker compose down` or the group's delete button: they remove the containers.

## Commands

| Command | What it does |
|---|---|
| `python -m anl4 topology <spec>` | Print the expanded topology tree for `topologies/<spec>.yaml` |
| `python -m anl4 plan <spec>` | Show which containers `up` would create, recreate or remove |
| `python -m anl4 up <spec>` | Deploy or reconcile the lab. Re-running with no change does nothing |
| `python -m anl4 status` | One telemetry sample, per entity |
| `python -m anl4 serve` | The console: API, live socket, React UI |
| `python -m anl4 acceptance [--quick]` | Inject each catalog fault on the live lab, approve the proposed fixes, score the run, and write `reports/` |
| `python -m anl4 down` | Remove every lab container and network |

## How it works

- **Topology.** `topologies/*.yaml` are the source specs: C-RANs, gNodeBs per C-RAN and UEs per gNodeB. `anl4/topology/generator.py` expands a spec into entities with names, addresses and IMSIs. Each applied topology is stored as a revision under `.anl4-runtime/v4/topology/`.
- **Lab.** `anl4/lab/deployer.py` reconciles Docker to the topology by per-container fingerprint. Each C-RAN has its own UPF, N6 router and edge app; the core is shared.
- **Faults.** `anl4/faults/catalog.py` lists 13 faults, and `mechanisms.py` implements apply/clear/present for each. `engine.py` runs manual injections, seeded chaos and the six `scenarios/*.yaml`. Injections are recorded only in fault runs (the answer key). They never write incidents.
- **Telemetry and detection.** `anl4/telemetry/collector.py` samples every entity every 2 s: container state, NG state, per-UE HTTP probes through the GTP tunnel, UPF routes and PFCP. Detectors in `anl4/detection/detectors.py` need 2 of the last 3 fresh samples. `correlator.py` groups symptoms by topology (lowest common ancestor) into incidents and resolves them after 8 quiet seconds.
- **Harnesses.** Each harness receives an incident envelope plus a per-incident token for 10 read-only tools (`anl4/harness/tools.py`), served in-process, over `POST /api/tools/{tool}`, or over MCP at `/mcp`. Three kinds:
  - `rules` (`harness/rules.py`): a fixed procedure, used as the baseline.
  - `llm` (`harness/llm.py`): a tool-calling loop on the model set in Settings.
  - **Remote:** any HTTP endpoint that speaks the contract (`/api/contract`).
- **Executor.** `anl4/executor/` has 5 actions. At L3 a person approves (two different people when two-person approval is on); at L4 every action runs without approval unless the kill switch is on. Before running, it re-checks the topology revision and the target kind. Afterwards it verifies that the incident's symptoms cleared; if they did not, the action is marked unverified and escalated.
- **Scoring.** `anl4/scoring/score.py` joins a finished run's answer key to incidents, findings and actions. It reports detected, missed, false positives, detect and diagnose times, RCA score, action correctness and MTTR, overall and per harness.

## Console

| View | Purpose |
|---|---|
| Network | One schematic per C-RAN (UE tiles → gNodeB → UPF → router → edge app) or a map. Every colour comes from that entity's own signal; anything older than 6 s shows grey. Click an entity to inspect it. |
| Incidents | List, ordered timeline (symptoms → tool calls → finding → proposal → approval → action → verify), and a decision panel. The UI never chooses a fix. |
| Lab | Fault catalog with target pickers, active faults, chaos and scenario programs, and run reports. Reports appear only after a run ends. |
| Harnesses | Autonomous Network Harnesses: conformance, remote registration, and side-by-side runs on the same incident. |
| Build | Edit a topology spec, plan the diff, apply it, view revisions. |
| Settings | Identity, model provider, autonomy, users and tokens. |
| `#/show`, `#/director` | Expo wall and its control panel. A storyline injects one fault and then shows only what really happens. |

## Security

The console serves this machine plus one local network: `lan_subnet` in `anl4/config.py` (`192.168.1.0/24`), or `ANL4_LAN_SUBNET` if set. Other addresses get a 403. From another device, open `http://<this machine's IP>:8184` and paste a token from **Settings → Users and tokens**; without one it can read some data but change nothing. Traffic is plain HTTP, so use it only on a network you trust. `python -m anl4 serve --host 127.0.0.1` keeps the console on this machine. Every write route depends on `require(role)` in `anl4/api/security.py`; `tests/test_security.py` walks all routes to check this. The console on the same machine acts as `local-operator`. Other people use bearer tokens created in Settings (roles: viewer, partner, operator, admin). The approver identity always comes from the token, never from the request body.

## TM Forum

Views of the same state under `/tmf-api`, following TMF630:
- TMF639 resources (topology entities with live status);
- TMF642 alarms (incident symptoms), with acknowledge, clear and an event hub that POSTs changes to registered listeners;
- TMF621 trouble tickets (one per incident, following its status; `PATCH` adds a note);
- TMF652 resource orders (topology revisions; `POST` applies a spec).

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q tests
```

The suite has 45 tests of pure logic: topology, deployer plan, faults, detection, harness, executor, scoring, security, live delta and TMF. Lab behaviour is proven by `python -m anl4 acceptance`.

## Notes

- All C-RANs share one UE pool (`10.62.0.0/16`). This works because each C-RAN has its own N6 network and edge app. plan-v4 suggested a pool per UPF; it is not needed at this scale.
- `nr-cli` occasionally stalls under load. The deployer retries once, and a timeout reads as "NG state unknown", never as "NG down".
- `plan.md`, `plan-v2.md`, `plan-v3.md` and `review.md` are kept for history and are superseded by `plan-v4.md`.
