from anl4.incidents.store import Symptom

RIM = "/tmf-api/resourceInventoryManagement/v4/resource"


def test_tmf639_resources_mirror_the_topology_with_tmf630_paging_fields_and_errors(client, runtime):
    resources = client.get(RIM).json()
    assert {item["id"] for item in resources} == {entity.id for entity in runtime.topology().entities}
    gnb = client.get(f"{RIM}/cran-1-gnb-1").json()
    assert gnb["resourceRelationship"][0]["relationshipType"] == "isContainedIn"
    assert gnb["resourceRelationship"][0]["resource"]["id"] == "cran-1"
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
