# 5G Service Assurance

A live Open5GS standalone lab with three UERANSIM subscribers, a shared gNodeB, an edge application, and a browser console. The console starts a read-only Deep Agents investigation after three consecutive failed probe rounds by default. A separate executor applies one fixed N6 route repair when the operator approves it and live preconditions match.

## Milestone 0 structure

The live lab controller is in `anl4/network/lab.py`. `labctl.py` remains the CLI entry point. The in-process harness contract lives in `anl4/harness/contract`, and `anl4/harness/runner.py` supplies a read-only tool client to `anl4/harness/adapters/deepagents`. The console runs investigations through that runner. `diagnose.py` remains a standalone CLI entry point. The adapter imports the contract and its own model settings; it has no import of the network controller or Docker access. This is the v0 in-process seam; the remote/MCP v1 contract in `plan-v2.md` is Milestone 4.

`anl4/faults/catalog.py` is the single list of the four real fixtures, their display names, and descriptions. The console serves it at `/api/faults`; both browser views populate their scenario selector from that endpoint.

## Run the lab

Use Docker Engine with Compose, Linux SCTP and TUN support, Python 3.12, and Ollama. On Windows, use Docker Desktop’s Linux engine. The Compose stack uses private networks and publishes no lab service ports. Subscriber credentials are public synthetic test values. The subscriber database persists across ordinary Compose restarts.

```sh
docker compose up -d
docker compose exec -T probe python /lab/probe.py
python labctl.py status
```

Repeat the tunnel probe after the subscriber has registered and established its session. Services `probe`, `probe2`, and `probe3` each run in their corresponding subscriber’s network namespace. A healthy result includes `"interface": "uesimtun0"`, a source IP in the `10.45.0.0/16` subscriber pool, and `"http_status": 200`.

## Start the browser console

Ensure Ollama is running and `qwen3.5:9b` is available. To use another model or a different local Ollama address, set `ANL4_MODEL` or `ANL4_OLLAMA_URL` before launching the console.

```sh
uv venv --python 3.12
uv pip install -r requirements.txt
uv run python -m uvicorn console:app --host 127.0.0.1 --port 8184
```

Open [the local console](http://127.0.0.1:8184). For remote viewing on a Linux VM, keep the console bound to loopback and forward port 8184 over SSH from the viewing computer. Run Docker, Ollama, and the console on that VM.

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
