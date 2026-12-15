> **Superseded by [plan-v4.md](plan-v4.md).** Kept for history only.

# 5G standalone service assurance demo

## Goal

Demonstrate a telecom operations workflow for the complaint “My handset is registered on 5G, but my app won’t load.” A live probe opens an incident. A local Ollama model uses Deep Agents to investigate, collects evidence from the 5G core and user plane, and proposes a repair when the evidence supports it. The operator approves one bounded lab change, and the system proves recovery with an HTTP request from the subscriber’s tunnel.

The demo runs on a Linux VM and is operated from a browser on a second device. All model inference and network traffic needed for the demo run on the VM. The first release covers one subscriber, one 5G standalone core, one edge application, and two incident scenarios.

## What the audience sees

1. Open the dashboard and show a healthy subscriber. The handset is registered, its PDU session has a subscriber IP, and its edge application requests succeed.
2. Select **Inject N6 outage**. Registration and the PDU session stay healthy while the subscriber’s HTTP requests begin to time out. The monitor opens an incident from the probe results.
3. Watch the agent check registration and session state, look for uplink traffic arriving at the UPF over N3, and compare reachability from the UPF and the application network. The incident view identifies the failing segment and shows the evidence behind that conclusion.
4. Select **Approve repair** after reviewing the route and target. The executor restores the lab’s expected N6 route. The dashboard shows fresh HTTP successes from the handset’s tunnel and marks the incident recovered.
5. Reset the lab and select **Inject DNN mismatch**. The edge app is still unreachable from the handset, but this time registration succeeds and the PDU session fails. The agent identifies the mismatch and leaves a provisioning finding for an operator.

## Lab topology

```text
UERANSIM UE ── simulated radio ── UERANSIM gNodeB
                                       │
                    N2 / NGAP          ├──────────── Open5GS AMF
                    N3 / GTP-U         └──────────── Open5GS UPF
                                                           │
                                      Open5GS SMF ── N4 ───┤
                                                           │
                                                      N6 / IP
                                                           │
                                                  Edge HTTP service
```

- **5G core.** Open5GS provides the standalone core, including the AMF for access and mobility, SMF for session management, and UPF for forwarding subscriber traffic. Use one synthetic subscriber profile, one valid Data Network Name (DNN), and a documented subscriber address pool. [Open5GS quickstart](https://open5gs.org/open5gs/docs/guide/01-quickstart/)
- **Access.** UERANSIM provides the simulated user equipment (UE) and gNodeB. Use its UE tunnel for the subscriber probe and place the simulator and UPF in separate network namespaces or containers. Open5GS documents a same-namespace routing issue when the simulator and UPF share a Linux host. [UERANSIM](https://github.com/aligungr/UERANSIM) · [Open5GS troubleshooting](https://open5gs.org/open5gs/docs/troubleshoot/01-simple-issues/)
- **Edge.** Serve a fixed HTTP health response on a private address behind the UPF. Configure forwarding and an explicit return path to the subscriber subnet. Put the edge network behind a lab-owned N6 next hop so one dedicated route determines reachability. Confirm the app remains healthy from an independent probe on the edge side throughout the N6 fault.
- **Management.** Keep the app, telemetry collectors, fault controls, and operator console reachable over a separate management path. The N6 fault affects only the route to the demo edge prefix. Use an IP-based HTTP probe for v1 so DNS adds no dependency to either scenario.

## Incident scenarios

| Scenario | Fault fixture | Expected evidence | Allowed outcome |
| --- | --- | --- | --- |
| N6 forwarding outage | Remove the dedicated edge-prefix route from the lab UPF’s routing context. Verify in the fixture that no default or alternate route can carry traffic to that prefix. | UE registered, expected PDU session established, uplink N3 GTP-U observed during the failed UE probe, edge-side health probe healthy, expected N6 route missing, and UPF-to-edge probe failing. | Propose restoration of the configured N6 route. Apply only after approval and fresh checks. |
| DNN mismatch | Set the UE’s requested DNN to a value absent from its provisioned profile and attempt a new PDU session. The fixture must re-establish or confirm registration and eliminate any old working session before evaluation. | UE registered, expected PDU session absent or rejected, requested DNN differs from the provisioned DNN, and the edge-side probe stays healthy. Capture the actual session failure evidence from the lab. | Record a provisioning finding for the operator. The N6 repair tool is ineligible. |

The fault controls and reset are operator actions outside the agent’s tool inventory. The incident input contains the service identifier, probe symptom, and timestamps. Fault fixture names stay out of the incident input so both scenarios exercise diagnosis from telemetry.

The monitor records a missing UE tunnel as a distinct observation. It must never fall back to the VM’s normal network path for the subscriber probe when session setup fails. Tune polling and alert thresholds from measured convergence during lab bring-up. Start with three consecutive failed observations to open an incident and two consecutive successful subscriber HTTP probes to verify recovery.

## Agent harness and integration

Use the Deep Agents Python SDK for the model and tool loop and its approval interrupt for the single write tool. Start with Ollama’s installed `qwen3.5:9b` and pin the model digest and dependency versions after a live tool-call test. Set a time and tool-call budget per incident. If telemetry is incomplete or the model times out, record the evidence collected so far and send the incident to operator review. [Deep Agents tooling](https://docs.langchain.com/oss/python/deepagents/customization) · [Deep Agents approval flow](https://docs.langchain.com/oss/python/deepagents/human-in-the-loop) · [ChatOllama](https://docs.langchain.com/oss/python/integrations/chat/ollama)

| Tool | Input | Evidence or action |
| --- | --- | --- |
| `get_registration` | Subscriber alias | Current AMF or UERANSIM registration evidence and timestamp. Include the serving gNodeB when available. |
| `get_pdu_session` | Subscriber alias | Session status, reported DNN, UE IP, and relevant session failure evidence. |
| `get_subscriber_profile` | Subscriber alias | Requested and provisioned DNN values from the lab configuration. Return only the fields needed for diagnosis. |
| `observe_n3_traffic` | Service ID | Bounded observation of matching uplink GTP-U during the UE probe window. Report the source, destination, interval, and packet count so an idle tunnel can be distinguished from a probe that generated traffic. |
| `check_edge_path` | Service ID | Expected versus observed N6 route and independent edge-side and UPF-side probe results. |
| `restore_n6_route` | Incident ID and service ID | Request and, after approval, restore the single route defined in inventory. Return the prior state, applied outcome, and evidence IDs. |

Prefer the AMF and SMF JSON APIs when the pinned Open5GS build provides them. The Open5GS guide documents optional AMF and SMF endpoints, so verify availability and field meanings on the chosen build. Keep a small adapter behind the same tool interfaces that can use UERANSIM status and structured lab log extraction if the chosen release lacks those APIs. A telemetry timeout, missing record, and explicit rejection must have distinct results. Convert subscriber identities to lab aliases before sending evidence to the model or displaying it in the GUI. [Open5GS infoAPI](https://open5gs.org/open5gs/docs/tutorial/07-infoAPI-UE-gNB-session-data/)

### Who can change the lab

- The model selects diagnostic tools and proposes the predefined repair. Register tools with typed arguments and resolve service IDs through pinned lab inventory. Keep the agent process away from the Docker socket, host shell, and privileged network credentials. Review the SDK’s bundled tools when pinning the version and run its process with only the access needed for diagnosis and the action API.
- A separate lab executor owns the route change. It validates the operator approval, action arguments, current incident state, inventory revision, and fresh evidence before acting. Bind approval to the exact action and expire it if the lab is reset or the relevant route or session state changes.
- Use an idempotency key for each incident/action pair and serialize changes to the affected route. If the process restarts after a write, reconcile against the live route before retrying. An already-restored route is a no-op with an audit entry.
- Run independent verification after the write. Confirm the expected route, a healthy subscriber session, and fresh HTTP responses through the UE tunnel. If any check fails, keep the incident open with the observed evidence and hand it to the operator. Record the pre-change route for a supervised rollback.

## Incident lifecycle and browser UI

Use one incident and Deep Agents thread per active service outage. Correlate alerts by service and current outage window. Store evidence as timestamped observations with a source, status, and reference ID. Keep an incident event history for probe failure, tool results, proposal, approval or rejection, change outcome, and verification. Persist checkpoints and incident records so a waiting approval and its evidence survive a service restart. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/add-memory#use-in-production)

Use LangChain’s Agent Chat UI with a compatible Agent Server for the first browser integration. Test that it renders tool results and can resume the repair interrupt. Add a compact status view beside it for the subscriber, PDU session, N3 observation, N6 path, and edge HTTP result. The incident view should link each conclusion to a recorded observation and show before-and-after probe results. Place **Inject fault** and **Reset lab** in the operator controls. [Agent Chat UI](https://github.com/langchain-ai/agent-chat-ui)

Check Agent Server licensing and connectivity during the first milestone. If the documented deployment requirements are a poor fit for the VM, embed the same Deep Agents SDK with a PostgreSQL checkpointer in a small Python service and serve a minimal incident and approval screen against that service. Use the SDK’s interrupt/resume primitives in both deployments. Keep provider keys server-side. [Agent Server deployment requirements](https://docs.langchain.com/langsmith/deploy-standalone-server)

## Build milestones

| Milestone | Work | Exit test |
| --- | --- | --- |
| 1. Bring up the 5G lab | Pin Open5GS and UERANSIM builds, provision the synthetic subscriber, wire N2/N3/N6, and run the UE and edge probes. Check serving options and VM connectivity. | A named subscriber registers, establishes the expected session, and gets the known HTTP response through its tunnel. |
| 2. Make incidents repeatable | Add the two fault fixtures, isolated reset, probes, and normalized telemetry adapters. | Repeat both faults and reset. Verify the N6 scenario preserves registration and the PDU session, and the DNN scenario preserves registration while session setup fails. |
| 3. Connect Deep Agents and Ollama | Run a read-only configuration against live telemetry. Pin dependencies and record model latency and tool behavior. | The same symptom produces two evidence-backed diagnoses. Measure the time to diagnosis and confirm the model handles missing telemetry without proposing a change. |
| 4. Add approval and recovery | Add the executor, approval binding, persistent state, audit events, browser controls, and verification. | A browser approval produces one route change and verified UE HTTP recovery. Rejection and stale approvals produce zero writes. |
| 5. Package and rehearse | Add pinned deployment manifests, example configuration, a setup and reset runbook, and a demo script. Deploy on a Linux VM with a private UI endpoint. | Run both scenarios from a second device with the original laptop off. Repeat the demo after restarting the VM. |

Before reserving a larger VM, measure the model’s memory use and diagnostic latency with the 5G stack running. Keep the model configurable so a smaller tool-capable model can use the same tool contracts if needed. Package the demo with named network boundaries and health checks for the core, simulator, probe, model, and operator app. Verify Linux TUN, forwarding, and SCTP support as part of lab bring-up.

## Acceptance tests

| Test | Pass condition |
| --- | --- |
| Healthy baseline | The subscriber has the expected registration and session, and the UE-tunnel HTTP check succeeds. No incident opens. |
| N6 incident | The probe opens one incident. The agent identifies the missing N6 route using evidence from the affected path. Approval applies one change. The UE-tunnel probe and session checks verify recovery. |
| DNN incident | The UE registers and fails to establish the expected session. The agent shows evidence of the mismatched DNN and produces a provisioning finding. No network write occurs. |
| Approval rejection and staleness | Rejecting the proposal or changing lab state before approval yields zero writes and a visible outcome. |
| Restart and duplicate event | A pending approval survives restart. Repeated alerts and retried approvals do not replay the route change. |
| Failed verification | If the edge service is unavailable after a route change, the UI keeps the incident open and shows the failed subscriber check. |
| Dependency outage | An unavailable model or unavailable telemetry is visible in the incident. Any write with missing or stale prerequisites is rejected. |
| Portability | The second device can load the GUI and complete the demo with the original laptop disconnected. |

## Deliverables and path beyond the demo

Deliver versioned lab and app deployment files, synthetic subscriber provisioning, two fault and reset fixtures, the Deep Agents configuration and typed adapters, the operator GUI, and setup and demo instructions. Include a recorded run or exported incident history for each scenario so reviewers can inspect the evidence.

For a later operational pilot, reuse the same harness and tool schemas with read-only production telemetry and real operator identities. Validate against historical incident traces before connecting an approved change executor. Add new repair types only after defining preconditions, the target inventory, approval ownership, independent verification, and rollback for each action.

## Open checks

- Confirm the pinned Open5GS and UERANSIM combination supports the expected session evidence. Record the exact DNN rejection behavior observed in the lab.
- Verify that the N6 fault preserves registration and session state and that the subscriber probe cannot reach the edge through another route.
- Confirm that `qwen3.5:9b` completes both diagnoses reliably within a practical demo window on the target VM.
- Verify browser approval and resume with the chosen UI/backend pair and settle Agent Server licensing before committing to that deployment option.
