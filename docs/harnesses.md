# Register a new Autonomous Network Harness

An **Autonomous Network Harness** (ANH, "harness" for short) is what investigates an incident. ANL4 ships two built-in harnesses: `rules`, a fixed troubleshooting procedure used as the baseline, and `llm`, which calls tools with the model chosen in Settings. You can add your own harness, written in any language and running anywhere ANL4 can reach over HTTP. It gets exactly what the built-ins get: the same incident envelope, the same read-only tools and the same budget.

> A harness only **reads and proposes**. It can never change the network itself. The executor runs each proposal: at autonomy **L3** after a person approves it, at **L4** on its own. The executor then verifies from telemetry that the symptoms cleared. A harness also never sees the fault answer key; it has to find the fault from telemetry and tools.

## How an investigation works

1. Telemetry notices a symptom, and the correlator opens an incident. A fault injection never opens one directly.
2. After 8 seconds of settling, ANL4 runs every harness listed under **Settings → Model and autonomy → Harnesses on incident open**. You can also run any harness on an open incident from **Incidents → Ask another harness**.
3. For a remote harness, ANL4 issues a **tool token** scoped to this incident (its entity and the enclosing C-RAN, 25 calls, 5 minutes). It then `POST`s the **incident envelope** to your endpoint.
4. Your harness calls tools with that token, decides, and replies with a **HarnessResult**: findings, plus at most two proposals.
5. ANL4 records every event on the incident timeline. The first finding becomes the incident's diagnosis, and the first harness's proposals go to the executor.
6. ANL4 revokes the token as soon as you reply.
7. If you found nothing and telemetry then adds a symptom, ANL4 waits 8 seconds and asks you again, with a new token and the longer symptom list. It asks at most four times per incident.

## 1. Build the endpoint

Your endpoint receives one `POST` per investigation. The body is the `IncidentEnvelope`:

```json
{
  "contract_version": "1.0",
  "incident_id": "inc-9f3c21",
  "opened_at": "2026-12-14T19:20:05+00:00",
  "deadline": "2026-12-14T19:25:05+00:00",
  "symptoms": [
    {"symptom_id": "s0", "type": "gnb_not_running", "entity_id": "cran-1-gnb-2",
     "first_seen": "2026-12-14T19:20:01+00:00", "count": 3, "detail": ""}
  ],
  "scope": {"entity_ids": ["cran-1-gnb-2", "cran-1"]},
  "tool_endpoint": {
    "transport": "mcp-streamable-http",
    "url": "http://127.0.0.1:8184/mcp",
    "http_fallback_url": "http://127.0.0.1:8184/api/tools",
    "token": "<per-incident token>",
    "expires_at": "..."
  },
  "budget": {"wall_seconds": 180, "max_tool_calls": 25},
  "policy_hint": {"proposable_actions": ["clear_link_impairment", "reprovision_subscriber",
                  "restart_gnb", "restart_nf", "restore_route"], "max_proposals": 2}
}
```

Reply within `budget.wall_seconds`. The reply is a `HarnessResult`, optionally wrapped together with events:

```json
{
  "result": {
    "status": "diagnosed",
    "summary": "The gNodeB container is stopped; its UEs lost radio.",
    "findings": [
      {"finding_id": "f1", "root_entity": "cran-1-gnb-2", "fault_class": "gnb-down",
       "confidence": 0.9, "summary": "gNodeB process not running", "evidence_refs": ["e-41ab"]}
    ],
    "proposals": [
      {"proposal_id": "p1", "action": "restart_gnb", "params": {"target": "cran-1-gnb-2"},
       "rationale": "Restarting the gNodeB re-attaches its UEs."}
    ]
  },
  "events": [
    {"type": "tool", "data": {"tool": "gnb_state", "params": {"entity_id": "cran-1-gnb-2"}, "status": "ok"}}
  ]
}
```

Rules your reply must follow:

| Field | Rule |
|---|---|
| `status` | `diagnosed`, `undetermined` or `failed`. `diagnosed` needs at least one finding. |
| `fault_class` | One of `gnb-down`, `n2-sctp-loss`, `n3-blackhole`, `session-loss`, `fiber-cut`, `upf-down`, `n4-pfcp-loss`, `n6-route-lost`, `edge-down`, `n3-latency`, `amf-down`, `subscriber-deprovisioned`, `wrong-subscriber-key`. |
| `proposals` | At most two. `action` must be in `policy_hint.proposable_actions`, and `params.target` must be an entity inside `scope`. |
| Extra fields | Rejected: the contract uses strict schemas. |

`events` is optional. Events of type `tool` appear in the live incident feed and drive the harness-evidence animation on the Network page.

The full JSON schemas are at `GET /api/contract`.

## 2. Call the tools

Use the token from the envelope as a bearer token. There are two equivalent transports:

- **MCP** (streamable HTTP, JSON-RPC): `POST {tool_endpoint.url}` with `initialize`, `tools/list` and `tools/call`.
- **Plain HTTP**: `POST {http_fallback_url}/{tool}` with the parameters as the JSON body.

`GET /api/tools` lists the tools and their input schemas:

| Tool | What it answers |
|---|---|
| `topology` | The entities in scope and how they connect |
| `probe_status` | Per-UE probe results: reachability and latency |
| `ue_state` | Registration and PDU session state of a UE block, and `idle_ues` (registered, but idle with data waiting) |
| `gnb_state` | gNodeB process, NG (N2) state, `n2_attempt` (how the last SCTP connection to the AMF ended: `Connection refused` means the AMF was not listening, no answer or a timeout means N2 is blocked), and `lost_session_errors` (packets dropped for lack of a PDU session) |
| `nf_status` | Core / UPF process state, PFCP peers and sessions |
| `nf_logs` | Recent log lines from a network function |
| `pfcp_sessions` | N4 sessions on a UPF |
| `routes` | UPF routes toward the edge (N6) |
| `ping` | Reachability between two entities |
| `recent_changes` | Actions executed recently and topology revisions |

Every call returns a `ToolResult` with an `evidence_id`; quote these in `evidence_refs`. A call outside the incident's scope returns `out_of_scope`, and the 26th call returns `budget_exhausted`.

```python
import httpx

def tool(envelope, name, **params):
    endpoint = envelope["tool_endpoint"]
    response = httpx.post(f'{endpoint["http_fallback_url"]}/{name}', json=params,
                          headers={"Authorization": f'Bearer {endpoint["token"]}'}, timeout=30)
    return response.json()   # {"evidence_id", "tool", "status", "data", ...}
```

A minimal harness built with FastAPI:

```python
from fastapi import FastAPI

app = FastAPI()

@app.post("/investigate")
def investigate(envelope: dict):
    gnb = envelope["symptoms"][0]["entity_id"]
    state = tool(envelope, "gnb_state", entity_id=gnb)
    if state["status"] == "ok" and state["data"].get("container") != "running":
        return {"result": {
            "status": "diagnosed", "summary": f"{gnb} is not running",
            "findings": [{"finding_id": "f1", "root_entity": gnb, "fault_class": "gnb-down",
                          "confidence": 0.8, "summary": "gNodeB stopped",
                          "evidence_refs": [state["evidence_id"]]}],
            "proposals": [{"proposal_id": "p1", "action": "restart_gnb", "params": {"target": gnb}}]}}
    return {"result": {"status": "undetermined", "summary": "No conclusive evidence"}}
```

## 3. Register it

You need the **admin** role. The console on the ANL4 machine is admin; elsewhere, use an admin token from **Settings → Identity and users**.

**From the console:** open **Harnesses → Register a remote harness**, then enter a name, the endpoint URL, a description, and optionally an API key. ANL4 sends the API key to your endpoint as `Authorization: Bearer <key>`.

**From the API:**

```bash
curl -X POST http://127.0.0.1:8184/api/harnesses \
  -H "Authorization: Bearer <admin token>" -H "Content-Type: application/json" \
  -d '{"name": "my-agent", "endpoint": "http://10.0.0.5:9000/investigate",
       "description": "Our in-house Autonomous Network Harness", "api_key": "optional-secret"}'
```

The names `rules` and `llm` are reserved. Registrations are stored in `.anl4-runtime/v4/harnesses.json`. To remove one, call `DELETE /api/harnesses/my-agent`.

## 4. Check conformance

Before you trust a harness, run **Harnesses → Conformance** (or `POST /api/harnesses/my-agent/conformance`). This sends canned incidents with **no tool endpoint**: a gNodeB outage, and the same outage with `nf_status` unavailable. It then checks that your harness:

- does not crash or time out;
- uses only catalogue fault classes and allowed actions;
- makes at most two proposals, each with a `target`;
- never reports `diagnosed` without a finding.

Your harness must cope with `tool_endpoint: null`, for example by returning `undetermined`.

## 5. Put it to work

- **Run it on every new incident:** add its name to **Settings → Model and autonomy → Harnesses on incident open**, for example `rules, my-agent`. The first harness in the list proposes the fix; the others then investigate the same incident one after another, for comparison only.
- **Run it on one incident:** use **Incidents → Ask another harness**.
- **Score it:** inject faults from the **Network** page, or start a chaos program or scenario, then **End run and score**. The report shows each harness's RCA score against the answer key. **Harnesses → Side by side** compares harnesses on the same incidents.
