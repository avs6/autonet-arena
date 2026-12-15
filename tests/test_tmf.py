from anl4.incidents.store import Symptom


def test_tmf639_resources_mirror_the_topology(client, runtime):
    resources = client.get("/tmf-api/resourceInventoryManagement/v4/resource").json()
    assert {item["id"] for item in resources} == {entity.id for entity in runtime.topology().entities}
    gnb = client.get("/tmf-api/resourceInventoryManagement/v4/resource/cran-1-gnb-1").json()
    assert gnb["resourceRelationship"] == [{"relationshipType": "isContainedIn", "resource": {"id": "cran-1"}}]


def test_tmf642_alarms_are_incident_symptoms(client, runtime):
    incident = runtime.incidents.new("cran-1-upf", 1)
    incident.symptoms.append(Symptom("upf_route_missing", "cran-1-upf", incident.opened_at, incident.opened_at))
    [alarm] = client.get("/tmf-api/alarmManagement/v4/alarm", params={"state": "raised"}).json()
    assert alarm["probableCause"] == "upf_route_missing" and alarm["alarmedObject"]["id"] == "cran-1-upf"
