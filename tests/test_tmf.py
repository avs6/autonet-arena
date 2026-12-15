import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from anl4.api import tmf_hub
from anl4.incidents.store import Symptom

RIM = "/tmf-api/resourceInventoryManagement/v4/resource"


def test_tmf639_resources_mirror_the_topology_with_tmf630_paging_fields_and_errors(client, runtime):
    resources = client.get(RIM).json()
    assert {item["id"] for item in resources} == {entity.id for entity in runtime.topology().entities}
    gnb = client.get(f"{RIM}/cran-1-gnb-1").json()
    assert (gnb["resourceRelationship"][0]["relationshipType"], gnb["resourceRelationship"][0]["id"]) == ("isContainedIn", "cran-1")
    assert gnb["place"]["geometry"] and gnb["resourceSpecification"]["href"].endswith("/resource?category=gnb")  # v4: one object, and a link
    assert all("place" not in item or item["place"] for item in resources)  # no empty values
    page = client.get(RIM, params={"category": "gnb", "fields": "name", "limit": 1})
    assert page.status_code == 206 and page.headers["X-Result-Count"] == "1"
    assert int(page.headers["X-Total-Count"]) == sum(e.kind == "gnb" for e in runtime.topology().entities)
    assert set(page.json()[0]) == {"id", "href", "@type", "name"}
    missing = client.get(f"{RIM}/nope")
    assert missing.status_code == 404 and missing.json()["code"] == "404" and "reason" in missing.json()


def test_tmf642_alarms_are_incident_symptoms(client, runtime):
    incident = runtime.incidents.new("cran-1-upf", 1)
    incident.symptoms.append(Symptom("upf_route_missing", "cran-1-upf", incident.opened_at, incident.opened_at))
    [alarm] = client.get("/tmf-api/alarmManagement/v4/alarm", params={"state": "raised"}).json()
    assert alarm["probableCause"] == "upf_route_missing" and alarm["alarmedObject"]["id"] == "cran-1-upf"
    assert alarm["href"].endswith(f"/alarm/{alarm['id']}") and alarm["sourceSystemId"] and alarm["@type"] == "Alarm"


def test_tmf642_hub_sends_one_event_per_symptom_change_and_retries(client, runtime, monkeypatch):
    monkeypatch.setattr(tmf_hub, "RETRY_WAITS_S", (0, 0))
    received, refusals = [], [500]

    class Listener(BaseHTTPRequestHandler):
        def do_POST(self):
            event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status = refusals.pop() if refusals else 204
            if status == 204:
                received.append((self.path, event["eventType"], event["event"]["alarm"]))
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Listener)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hub, console = "/tmf-api/alarmManagement/v4/hub", {"x-anl4-console": "1"}
    url = f"http://127.0.0.1:{server.server_port}"
    assert client.post(hub, json={"callback": url}).status_code == 401
    assert client.post(hub, json={"callback": "file:///etc/passwd"}, headers=console).json()["code"] == "400"
    ids = [client.post(hub, json={"callback": url + path, "query": query}, headers=console).json()["id"]
           for path, query in (("/raised", "state=raised"), ("/all", ""))]

    topology, down = runtime.topology(), {("upf_route_missing", "cran-1-upf"): "no route"}
    for firing in (down, down, {}, down):  # new, still firing, cleared, returned
        runtime.correlator.update(topology, firing)
    deadline = time.monotonic() + 10
    while len(received) < 5 and time.monotonic() < deadline:
        time.sleep(0.02)
    sent = {path: [kind for at, kind, _ in received if at == path] for path in ("/raised", "/all")}
    assert sent["/raised"] == ["AlarmCreateEvent", "AlarmStateChangeEvent"]
    assert sent["/all"] == ["AlarmCreateEvent", "AlarmStateChangeEvent", "AlarmStateChangeEvent"]
    assert client.get(received[0][2]["href"]).json()["id"] == received[0][2]["id"]
    assert [client.delete(f"{hub}/{one}", headers=console).status_code for one in (*ids, ids[0])] == [204, 204, 404]
    server.shutdown()


def test_tmf642_acknowledge_and_clear_change_the_alarm_but_never_the_incident(client, runtime):
    base, console = "/tmf-api/alarmManagement/v4", {"x-anl4-console": "1"}
    topology, down = runtime.topology(), {("upf_route_missing", "cran-1-upf"): "", ("nf_down", "cran-1-upf"): ""}
    heard = []
    runtime.on_symptom = lambda incident, symptom, change: heard.append(change)
    runtime.correlator.update(topology, down)
    [incident] = runtime.incidents.open()
    route = f"{base}/alarm/{incident.id}:upf_route_missing:cran-1-upf"

    ack = {"ackState": "acknowledged", "ackUserId": "noc-7", "ackSystemId": "oss"}
    assert client.patch(route, json=ack).status_code == 401
    assert client.patch(route, json={**ack, "state": "cleared"}, headers=console).status_code == 400
    for _ in range(2):  # the second one changes nothing
        assert client.patch(route, json=ack, headers=console).status_code == 200
    alarm = client.get(route).json()
    assert (alarm["ackState"], alarm["ackUserId"], alarm["state"]) == ("acknowledged", "noc-7", "raised") and "alarmClearedTime" not in alarm
    [noted] = [event for event in incident.timeline if event["kind"] == "alarm"]
    assert (noted["state"], noted["user"], noted["by"]) == ("acknowledged", "noc-7", "local-operator")

    assert client.post(f"{base}/clearAlarms", json={"alarmPattern": [{}]}, headers=console).status_code == 400
    pattern = {"alarmPattern": [{"alarmedObject": {"id": "cran-1-upf"}, "probableCause": "upf_route_missing"}]}
    task = client.post(f"{base}/clearAlarms", json=pattern, headers=console).json()
    assert task["state"] == "done" and [item["id"] for item in task["clearedAlarm"]] == [alarm["id"]]
    runtime.correlator.update(topology, down)
    assert client.get(route).json()["state"] == "cleared"
    assert incident.status == "open" and all(symptom.active for symptom in incident.symptoms)

    runtime.correlator.update(topology, {})
    runtime.correlator.update(topology, down)  # it comes back: raised, and nobody has acknowledged it yet
    alarm = client.get(route).json()
    assert (alarm["state"], alarm["ackState"]) == ("raised", "unacknowledged")
    assert heard[2:4] == ["acknowledged", "cleared_by_person"]


def test_tmf621_tickets_follow_incidents_and_take_notes(client, runtime):
    base, console = "/tmf-api/troubleTicket/v4/troubleTicket", {"x-anl4-console": "1"}
    runtime.correlator.update(runtime.topology(), {("upf_route_missing", "cran-1-upf"): "no route"})
    [incident] = runtime.incidents.open()
    route, seen = f"{base}/{incident.id}", []

    def status():
        seen.append(client.get(route).json()["status"])

    status()
    runtime.incident_event(incident.id, "harness_started", harness="rules")
    status()
    incident.status, incident.resolved_at = "resolved", incident.opened_at
    status()
    runtime.incidents.close(incident.id, "done")
    status()
    assert seen == ["acknowledged", "inProgress", "resolved", "closed"]

    ticket = client.get(route).json()
    [alarm] = [item for item in ticket["relatedEntity"] if item["role"] == "alarm"]
    assert client.get(alarm["href"]).json()["externalAlarmId"] == incident.id
    note = {"note": [*ticket["note"], {"text": "Customer called", "author": "desk-3"}]}
    assert client.patch(route, json=note).status_code == 401
    assert client.patch(route, json={**note, "status": "closed"}, headers=console).status_code == 400
    after = client.patch(route, json=note, headers=console).json()["note"]
    assert len(after) == len(ticket["note"]) + 1 and (after[-1]["author"], after[-1]["text"]) == ("desk-3", "Customer called")
    assert incident.timeline[-1]["by"] == "local-operator"
