# ANL4 roadmap

What comes after [plan-v4.md](plan-v4.md). Each item says what it is, why it matters, where the
change goes, and when it is done, so it can be handed to a coding agent as one work item.
[AGENTS.md](AGENTS.md) applies to every item: replace rather than add, configuration in
`anl4/config.py`, no new test file unless the item names it, and an injected fault never writes
anything a harness can read.

Sizes: **S** is under a day, **M** is a few days, **L** is a week or more.

## Now: the TM Forum story

The console exposes TMF639, TMF642 and TMF652 v4 under `/tmf-api`, following the TMF630 REST
guidelines (`fields`, `offset`/`limit` with count headers, attribute filtering, TMF error bodies).
**Settings → TM Forum** runs 24 live checks against them. Those checks are modelled on the
specifications; they are not TM Forum's Conformance Test Kit (CTK). Until the CTK passes, say
"built on TM Forum Open APIs", not "TM Forum compliant" or "certified".

### R1. TMF688 event hub for alarms (M)
- **Why:** an OSS should subscribe to alarms instead of polling. This is the biggest gap in the TM Forum story.
- **What:**
  - `POST /tmf-api/alarmManagement/v4/hub` registers a listener `{callback, query}`; `DELETE …/hub/{id}` removes it.
  - Send `AlarmCreateEvent`, `AlarmAttributeValueChangeEvent` and `AlarmClearedEvent` when symptoms are raised or cleared.
  - Retry with backoff and record each delivery.
- **Where:**
  - `anl4/api/tmf.py` for the routes;
  - the place where `anl4/runtime.py` records symptom changes, for the events;
  - listeners stored in `runtime/tmf-hubs.json`.
- **Done when:** a listener registered with `query=state=raised` receives one create event per new symptom, and **Settings → TM Forum** shows the registered listeners and their last delivery.

### R2. TMF642 acknowledge and clear (S)
- **Why:** NOC tools acknowledge alarms; the alarm list today is read-only.
- **What:**
  - `PATCH /alarm/{id}` with `ackState`, `ackUserId`, `ackSystemId`.
  - The `ackalarms` and `clearalarms` task resources.
  - Acknowledgement is stored by the console and never changes incident logic.
- **Where:** `anl4/api/tmf.py`, with acknowledgements kept in the incident store next to the symptom.
- **Done when:** an acknowledged alarm reads back `ackState: acknowledged` with the user and time, and the incident timeline records who acknowledged it.

### R3. TMF621 trouble tickets for incidents (M)
- **Why:** service desks work in tickets. One ticket per incident links the OSS view to the console.
- **What:**
  - `GET /tmf-api/troubleTicket/v4/troubleTicket` maps incidents to tickets: status, severity, related alarms, notes from the timeline.
  - `PATCH` adds a note.
- **Where:** `anl4/api/tmf.py`.
- **Done when:** every incident appears as a ticket whose status follows the incident (open → inProgress → resolved → closed), and the checks in **Settings → TM Forum** cover TMF621.

### R4. Run the official TM Forum CTK (M)
- **Why:** to be allowed to say "conformant", and to find whatever our own checks miss.
- **What:**
  - Run the CTKs for TMF639, TMF642 and TMF652 against a deployed lab and fix what fails.
  - Record the CTK version and the results in `docs/tmf-conformance.md`.
- **Where:** `anl4/api/tmf.py`; the CTK runs outside the repo.
- **Done when:** the CTK reports are clean and the TM Forum page links to them. Only then change the wording to "conformant", and apply for certification if you want the badge.

### R5. Service layer: TMF638 / TMF641 (L)
- **Why:** an OSS orders services, not resources. "Edge app reachable from C-RAN X" is a service.
- **What:**
  - TMF638 service inventory: one service per C-RAN edge path, with its health taken from the probes.
  - TMF641 service orders that add or remove a C-RAN through the existing topology job.
- **Where:** `anl4/api/tmf.py` plus a small service model in `anl4/topology/`.
- **Done when:** ordering a new C-RAN service through TMF641 deploys it, and it appears in TMF638 and on the map.

## Next: showing what happens

### R6. Incident replay (M)
- **Why:** the strongest demo. Scrub through an incident after it is over and watch the service flow and the map change as they did live.
- **What:**
  - A timeline scrubber on the incident page that replays the stored events (symptoms, tool calls, findings, approvals, actions, verification) over the service flow and the map.
  - Playback speeds 1×, 4× and 16×.
- **Where:**
  - `frontend/src/views/Incidents.tsx`;
  - the renderers in `ServiceFlow.tsx` and `GeoMap.tsx`, which need a "state at time t" input instead of live signals only.
- **Done when:** a finished gnb-down incident replays from the first symptom to verified recovery, with evidence pulses at the right moments.

### R7. Protocol ladder (M)
- **Why:** shows what the harness saw. NGAP, PFCP and GTP-U messages are where a telecom audience looks first.
- **What:**
  - A message sequence diagram (UE, gNodeB, AMF, SMF, UPF) built from the NF logs around an incident.
  - Failed or missing messages are marked.
- **Where:**
  - log parsing next to the `nf_logs` tool in `anl4/harness/tools.py`, exposed as a read-only endpoint;
  - the diagram as a panel on the incident page.
- **Done when:** a gnb-down incident shows the NG Setup and the lost association, and an n4-pfcp-loss incident shows the failed PFCP session messages.

### R8. Trends (S)
- **Why:** one incident is a story; a trend is evidence that the harnesses get better.
- **What:** sparklines and a small chart of time to diagnose and time to fix per day, and diagnosis accuracy per harness, from the scored runs.
- **Where:** the scorecard on the Network page and the harness cards; the data comes from `anl4/scoring/score.py`.
- **Done when:** the last 30 days are shown, and they match the scored-run reports.

### R9. Harness leaderboard (M)
- **Why:** comparing harnesses is the point of the arena. Today you compare them one incident at a time.
- **What:**
  - Rank harnesses over scored runs: accuracy against the injected fault, time to diagnosis, time to verified fix, and tool calls.
  - Each harness is scored on the same scenario seeds.
- **Where:** `anl4/scoring/score.py` and the Harnesses page.
- **Rule:** scoring reads the injection record after the run. A harness still never sees it.
- **Done when:** running the same scenario program for two harnesses produces a ranked table with per-fault-class accuracy.

### R10. Show wall attract mode (S)
- **Why:** an unattended booth screen should never sit idle.
- **What:**
  - When idle for N minutes, run storylines in a loop at L4.
  - Stop on any operator input.
  - Never loop when lab mode is off.
- **Where:** `anl4/api/show.py` (the Director), with the idle time in `anl4/config.py`.
- **Done when:** the wall cycles through storylines on its own, and pressing any wall control hands it back.

## Later: reach and operations

### R11. More regions on the map (M)
- **Why:** the map opens on the whole US but shows one cluster. A second metro makes the national view real.
- **What:**
  - A second city in `anl4/topology/cities.py`, and a topology YAML that places C-RANs in two regions, each with its own core.
  - Each region shows as its own pin on the US view.
- **Where:** `anl4/topology/cities.py`, `topologies/*.yaml` and the region handling in `anl4/topology/generator.py`. Per AGENTS.md rule 4, city names and coordinates stay in those files.
- **Done when:** `demo-2region` deploys and the map shows two region pins that each zoom to their own sites.

### R12. Approval alerts to Slack or Teams (S)
- **Why:** at L3, a fix waits for a human who may not be looking at the console.
- **What:** a webhook post when a proposal needs approval, with the finding, the proposed action, and a link to the incident.
- **Where:** the proposal event in `anl4/runtime.py`; the webhook URL in `anl4/config.py` settings (not an environment variable).
- **Done when:** an L3 proposal posts once, and a decision in the console updates or closes the message.

### R13. Root-cause report export (S)
- **Why:** a closed incident should leave a document behind.
- **What:** a Markdown and PDF report per incident: timeline, evidence, finding, the action taken, verification, and time to diagnose and fix.
- **Where:** a route in `anl4/api/incidents.py` and a button on the incident page.
- **Done when:** a resolved incident exports a report that reads correctly without the console.

## Done

These items came out of the reviews after plan-v4 and are already in the console:

- The map is its own view of the whole network: street and satellite tiles, region, site and gNodeB pins, and each site coloured only from its own equipment.
- The service flow is per C-RAN, picked from a collapsible side nav.
- Lab fault injection, chaos programs and scored runs are in the Network side nav.
- An injected fault clears as soon as a verified fix repairs it, not only when its time-to-live runs out.
- TMF639, TMF642 and TMF652 follow the TMF630 list and error rules, with live checks in **Settings → TM Forum**.
- The lab setup diagram is in **Settings → Lab setup**.
- The Harnesses page was rebuilt: harness cards and recent investigations with each harness's verdict side by side.
- The vertical live incident feed, and the approval banner on the show wall.
- The harness registration guide and the API reference are in Settings.
