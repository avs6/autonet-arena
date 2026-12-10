"""Build and remove a managed gNodeB plus real UE block in desired inventory."""

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import (
    Cell, CellSite, CoreSite, CranSite, DataNetwork, EdgeApp, GNodeB,
    InventoryDocument, Link, Location, NetworkFunction, Region, Subscriber, UE,
)
from anl4.domain.scenario import generate, load_scenario, metro_records
from anl4.orchestrator.reconcile import MANAGED


def _lab_location() -> Location:
    return next(row["location"] for row in metro_records() if row["name"].startswith("Dallas-Fort Worth"))


def expand(document: InventoryDocument, gnb_id: str, count: int) -> InventoryDocument:
    if not document.entities:
        document = generate(load_scenario("dev-small"))
    by_id = {entity.id: entity for entity in document.entities}
    if gnb_id in by_id:
        raise ValueError(f"Entity already exists: {gnb_id}")
    location = _lab_location()
    additions = []
    infrastructure = [
        Region(id="region-live", name="Live lab region", location=location),
        CoreSite(id="core-live", name="Shared Compose core", region_id="region-live", location=location,
                 labels={"anl4.external": "compose"}),
        CranSite(id="cran-live", name="Live C-RAN hub", region_id="region-live", core_site_id="core-live",
                 location=location, labels={"anl4.external": "compose"}),
        DataNetwork(id="dnn-internet", name="Internet", dnn="internet", ue_pool="10.45.0.0/16"),
        NetworkFunction(id="nf-amf-live", name="Shared AMF", nf_type="AMF", site_id="core-live",
                        labels={"anl4.external": "compose"}),
        NetworkFunction(id="nf-smf-live", name="Shared SMF", nf_type="SMF", site_id="core-live",
                        labels={"anl4.external": "compose"}),
        NetworkFunction(id="nf-upf-live", name="Shared UPF", nf_type="UPF", site_id="cran-live",
                        dnn_ids=["dnn-internet"], labels={"anl4.external": "compose"}),
        EdgeApp(id="edge-live", name="Shared edge HTTP", site_id="cran-live", dnn_id="dnn-internet",
                endpoint="http://10.203.30.10:8080/health", location=location,
                labels={"anl4.external": "compose"}),
        Link(id="link-backhaul-live", name="Live backhaul", a="cran-live", b="core-live", link_type="backhaul"),
    ]
    additions.extend(entity for entity in infrastructure if entity.id not in by_id)
    site_id = f"site-{gnb_id}"
    numeric_gnb = max((entity.gnb_id for entity in document.entities if isinstance(entity, GNodeB)), default=1000) + 1
    if numeric_gnb == 1:
        numeric_gnb = 1001
    managed = {MANAGED: "true"}
    additions.extend([
        CellSite(id=site_id, name=f"{gnb_id} cell site", cran_site_id="cran-live", location=location,
                 labels=managed),
        GNodeB(id=gnb_id, name=f"{gnb_id} gNodeB", cell_site_id=site_id, cu_site_id="cran-live",
               gnb_id=numeric_gnb, plmn="99970", tac=1, location=location, labels=managed),
        Cell(id=f"cell-{gnb_id}", name=f"{gnb_id} cell", gnb_id=gnb_id, nci=numeric_gnb << 4,
             tac=1, labels=managed),
        Link(id=f"link-fh-{gnb_id}", name=f"{gnb_id} fronthaul", a=site_id, b="cran-live",
             link_type="fronthaul", labels=managed),
        Link(id=f"link-n2-{gnb_id}", name=f"{gnb_id} N2", a=gnb_id, b="nf-amf-live",
             link_type="N2", labels=managed),
        Link(id=f"link-n3-{gnb_id}", name=f"{gnb_id} N3", a=gnb_id, b="nf-upf-live",
             link_type="N3", labels=managed),
    ])
    additions.extend(_new_ues(document, gnb_id, location, count))
    return _updated(document, [*document.entities, *additions])


def _new_ues(document, gnb_id, location, count):
    additions = []
    managed = {MANAGED: "true"}
    suffixes = [int(entity.imsi[-9:]) for entity in document.entities if isinstance(entity, Subscriber)
                and entity.imsi.startswith("999700")]
    first_number = max(100001, max(suffixes, default=100000) + 1)
    for offset in range(count):
        number = first_number + offset
        subscriber_id = f"sub-dynamic-{number}"
        additions.extend([
            Subscriber(id=subscriber_id, name=f"Dynamic subscriber {number}",
                       imsi=f"999700{number:09d}", dnn_ids=["dnn-internet"], labels=managed),
            UE(id=f"ue-dynamic-{number}", name=f"Dynamic UE {number}", subscriber_id=subscriber_id,
               gnb_id=gnb_id, location=location, labels=managed),
        ])
    return additions


def append_ues(document: InventoryDocument, gnb_id: str, count: int) -> InventoryDocument:
    gnb = next((entity for entity in document.entities if entity.id == gnb_id), None)
    if not isinstance(gnb, GNodeB) or gnb.labels.get(MANAGED) != "true":
        raise ValueError(f"Choose a managed gNodeB: {gnb_id}")
    return _updated(document, [*document.entities, *_new_ues(document, gnb_id, gnb.location, count)])


def _updated(document, entities):
    result = InventoryDocument(scenario=document.scenario, entities=entities)
    result.address_plan = allocate(result, document.address_plan)
    validate_plan(result.address_plan)
    return result


def trim_ues(document: InventoryDocument, gnb_id: str, count: int) -> InventoryDocument:
    subscribers = {entity.id: entity.imsi for entity in document.entities if isinstance(entity, Subscriber)}
    ues = sorted((entity for entity in document.entities if isinstance(entity, UE)
                  and entity.gnb_id == gnb_id and entity.labels.get(MANAGED) == "true"),
                 key=lambda ue: subscribers[ue.subscriber_id])
    removed = {key for ue in ues[count:] for key in (ue.id, ue.subscriber_id)}
    return _updated(document, [entity for entity in document.entities if entity.id not in removed])


def remove_expansion(document: InventoryDocument, gnb_id: str) -> InventoryDocument:
    by_id = {entity.id: entity for entity in document.entities}
    gnb = by_id.get(gnb_id)
    if not isinstance(gnb, GNodeB) or gnb.labels.get(MANAGED) != "true":
        raise ValueError(f"Unknown managed gNodeB: {gnb_id}")
    ue_ids = {entity.id for entity in document.entities if isinstance(entity, UE) and entity.gnb_id == gnb_id}
    subscriber_ids = {entity.subscriber_id for entity in document.entities if isinstance(entity, UE) and entity.id in ue_ids}
    target_ids = {gnb_id, gnb.cell_site_id, f"cell-{gnb_id}", *ue_ids, *subscriber_ids}
    target_ids.update(entity.id for entity in document.entities if isinstance(entity, Link)
                      and (entity.a in target_ids or entity.b in target_ids))
    result = InventoryDocument(scenario=document.scenario,
                               entities=[entity for entity in document.entities if entity.id not in target_ids])
    result.address_plan = allocate(result, document.address_plan)
    validate_plan(result.address_plan)
    return result
