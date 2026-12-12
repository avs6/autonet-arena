"""Pure inventory edits for the managed lab: add/remove gNodeB and UE blocks.

These functions only change desired inventory. The caller re-places the result,
derives the deployer design and reconciles it.
"""

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import (
    Cell, CellSite, CranSite, GNodeB, InventoryDocument, Link, Subscriber, UE, UeBlock,
)


def _rebuild(document, entities, pools=None):
    result = InventoryDocument(scenario=document.scenario, entities=entities)
    result.address_plan = allocate(result, document.address_plan, pools=pools)
    validate_plan(result.address_plan)
    return result


def _next_gnb_number(document):
    return max((entity.gnb_id for entity in document.entities
                if isinstance(entity, GNodeB)), default=0) + 1


def _free_imsi_range(document, count):
    used = {int(entity.imsi) for entity in document.entities if isinstance(entity, Subscriber)}
    start = max(used, default=999700001000099) + 1
    while any(start + offset in used for offset in range(count)):
        start += count
    return start


def _subscribers(imsis, location, gnb_id, dnn_id="dnn-internet"):
    entities = []
    for imsi in imsis:
        entities.extend([
            Subscriber(id=f"sub-{imsi}", name=f"Synthetic subscriber {imsi}",
                       imsi=imsi, dnn_ids=[dnn_id]),
            UE(id=f"ue-{imsi}", name=f"UE-{imsi}", subscriber_id=f"sub-{imsi}",
               gnb_id=gnb_id, location=location),
        ])
    return entities


def add_gnb(document, key: str, cran_id: str, ues: int, pools=None) -> InventoryDocument:
    if ues < 1:
        raise ValueError("A gNodeB needs at least one UE")
    by_id = {entity.id: entity for entity in document.entities}
    cran = by_id.get(cran_id)
    if not isinstance(cran, CranSite):
        raise ValueError(f"Unknown C-RAN: {cran_id}")
    gnb_id = f"gnb-{key}"
    if gnb_id in by_id:
        raise ValueError(f"Entity already exists: {gnb_id}")
    upf_id = f"nf-upf-{cran_id}"
    if upf_id not in by_id:
        raise ValueError(f"C-RAN {cran_id} has no UPF")
    numeric = _next_gnb_number(document)
    if numeric >= 1 << 32:
        raise ValueError("gNodeB id space exhausted")
    tac = cran.tac or numeric
    first = _free_imsi_range(document, ues)
    imsis = [str(first + offset) for offset in range(ues)]
    site_id = f"site-{key}"
    additions = [
        CellSite(id=site_id, name=f"{key} cell site", cran_site_id=cran_id,
                 location=cran.location),
        GNodeB(id=gnb_id, name=f"{key} gNodeB", cell_site_id=site_id, cu_site_id=cran_id,
               gnb_id=numeric, plmn="99970", tac=tac, location=cran.location),
        Cell(id=f"cell-{key}", name=f"{key} cell", gnb_id=gnb_id, nci=numeric << 4, tac=tac),
        Link(id=f"link-fh-{key}", name=f"{key} fronthaul", a=site_id, b=cran_id,
             link_type="fronthaul"),
        Link(id=f"link-n2-{key}", name=f"{key} N2", a=gnb_id, b="nf-amf", link_type="N2"),
        Link(id=f"link-n3-{key}", name=f"{key} N3", a=gnb_id, b=upf_id, link_type="N3"),
        UeBlock(id=f"ue-block-{key}", name=f"{key} UE block", gnb_id=gnb_id,
                first_imsi=imsis[0], count=ues),
        *_subscribers(imsis, cran.location, gnb_id),
    ]
    return _rebuild(document, [*document.entities, *additions], pools)


def append_ues(document, gnb_id: str, count: int, pools=None) -> InventoryDocument:
    if count < 1:
        raise ValueError("Add at least one UE")
    by_id = {entity.id: entity for entity in document.entities}
    gnb = by_id.get(gnb_id)
    if not isinstance(gnb, GNodeB):
        raise ValueError(f"Unknown gNodeB: {gnb_id}")
    block = next((entity for entity in document.entities
                  if isinstance(entity, UeBlock) and entity.gnb_id == gnb_id), None)
    if block is None:
        raise ValueError(f"{gnb_id} has no UE block")
    if block.count + count > 100:
        raise ValueError("A UE block holds at most 100 UEs")
    first = int(block.first_imsi) + block.count
    used = {int(entity.imsi) for entity in document.entities if isinstance(entity, Subscriber)}
    imsis = [str(first + offset) for offset in range(count)]
    if any(int(imsi) in used for imsi in imsis):
        raise ValueError("The gNodeB's IMSI range overlaps an existing subscriber")
    updated = block.model_copy(update={"count": block.count + count})
    entities = [updated if entity.id == block.id else entity for entity in document.entities]
    entities.extend(_subscribers(imsis, gnb.location, gnb_id))
    return _rebuild(document, entities, pools)


def remove_gnb(document, gnb_id: str, pools=None) -> InventoryDocument:
    by_id = {entity.id: entity for entity in document.entities}
    gnb = by_id.get(gnb_id)
    if not isinstance(gnb, GNodeB):
        raise ValueError(f"Unknown gNodeB: {gnb_id}")
    ues = [entity for entity in document.entities
           if isinstance(entity, UE) and entity.gnb_id == gnb_id]
    target = {gnb_id, gnb.cell_site_id, *[ue.id for ue in ues],
              *[ue.subscriber_id for ue in ues],
              *[entity.id for entity in document.entities
                if isinstance(entity, Cell) and entity.gnb_id == gnb_id],
              *[entity.id for entity in document.entities
                if isinstance(entity, UeBlock) and entity.gnb_id == gnb_id]}
    target.update(entity.id for entity in document.entities
                  if isinstance(entity, Link) and (entity.a in target or entity.b in target))
    return _rebuild(document, [entity for entity in document.entities
                               if entity.id not in target], pools)