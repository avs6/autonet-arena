"""Read and edit desired inventory; deployment is a later milestone."""

from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, ValidationError
from yaml import YAMLError

from anl4.api.security import local_write
from anl4.domain.models import InventoryDocument, entity_adapter
from anl4.domain.addressing import allocate
from anl4.domain.scenario import (
    dump_inventory, dump_scenario, generate, load_inventory, load_scenario, scenario_names,
)
from anl4.domain.store import InventoryConflict, InventoryNotFound, InventoryStore


router = APIRouter()


class BulkChange(BaseModel):
    op: Literal["create", "update", "delete"]
    entity_id: str | None = None
    entity: dict | None = None


class BulkRequest(BaseModel):
    changes: list[BulkChange] = Field(min_length=1, max_length=2000)


def guard_desired_write(request: Request, entity_id: str | None = None,
                        payload: dict | None = None, replace: bool = False):
    task = getattr(request.app.state, "deployment_task", None)
    if task is not None and not task.done():
        raise HTTPException(409, "A deployment job is running. Retry after it finishes.")
    if payload and payload.get("labels", {}).get("anl4.managed") == "true":
        raise HTTPException(409, "Use the deployment expansion API for managed elements.")
    if entity_id:
        try:
            current = store(request).get(entity_id)["entity"]
        except InventoryNotFound:
            return
        if current.get("labels", {}).get("anl4.managed") == "true":
            raise HTTPException(409, "Use the deployment expansion API for managed elements.")
    if replace and any(entity.labels.get("anl4.managed") == "true"
                       for entity in store(request).document().entities):
        raise HTTPException(409, "Remove managed expansions before replacing the inventory.")


def store(request: Request) -> InventoryStore:
    return request.app.state.inventory


def revision_header(value: str | None = Header(default=None, alias="If-Match")) -> int:
    if value is None:
        raise HTTPException(428, "Send If-Match with the current inventory revision.")
    number = value.strip().strip('"')
    if not number.isdigit():
        raise HTTPException(400, "If-Match must be a numeric inventory revision.")
    return int(number)


def etag(response: Response, revision: int):
    response.headers["ETag"] = f'"{revision}"'


def translate(error: Exception):
    if isinstance(error, InventoryConflict):
        raise HTTPException(409, str(error)) from error
    if isinstance(error, InventoryNotFound):
        raise HTTPException(404, f"Unknown inventory entity: {error}") from error
    if isinstance(error, (ValueError, ValidationError, YAMLError)):
        raise HTTPException(422, str(error)) from error
    raise error


@router.get("/api/inventory")
def list_inventory(response: Response, request: Request, kind: str | None = None,
                   offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500)):
    result = store(request).list(kind=kind, offset=offset, limit=limit)
    etag(response, result["revision"])
    return result


@router.get("/api/inventory/summary")
def inventory_summary(response: Response, request: Request):
    result = store(request).summary()
    etag(response, result["revision"])
    return result


@router.get("/api/inventory/address-plan")
def address_plan(response: Response, request: Request):
    result = store(request).addresses()
    etag(response, result["revision"])
    return result


@router.get("/api/inventory/changes")
def inventory_changes(request: Request, offset: int = Query(default=0, ge=0),
                      limit: int = Query(default=100, ge=1, le=500)):
    return {"changes": store(request).changes(offset, limit)}


@router.get("/api/inventory/schema")
def inventory_schema():
    return InventoryDocument.model_json_schema()


@router.get("/api/inventory/scenarios")
def scenarios():
    return {"scenarios": scenario_names()}


@router.get("/api/inventory/scenarios/{name}")
def scenario_config(name: str):
    try:
        return load_scenario(name).model_dump(mode="json")
    except ValueError as error:
        translate(error)


@router.get("/api/inventory/scenarios/{name}/yaml")
def scenario_yaml(name: str):
    try:
        return Response(dump_scenario(load_scenario(name)), media_type="application/yaml")
    except ValueError as error:
        translate(error)


@router.post("/api/inventory/scenarios/{name}/preview")
def preview_scenario(name: str):
    try:
        document = generate(load_scenario(name))
    except (ValueError, ValidationError) as error:
        translate(error)
    return {"scenario": document.scenario, "counts": document.counts(),
            "networks": len(document.address_plan),
            "samples": [entity.model_dump(mode="json") for entity in document.entities[:10]]}


@router.post("/api/inventory/scenarios/{name}/load", dependencies=[Depends(local_write)])
def apply_scenario(name: str, request: Request, response: Response,
                   expected: int = Depends(revision_header)):
    guard_desired_write(request, replace=True)
    try:
        document = generate(load_scenario(name))
        revision = store(request).replace(document, expected)
    except (InventoryConflict, ValueError, ValidationError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "scenario": document.scenario, "counts": document.counts(),
            "networks": len(document.address_plan), "deployment": "planned"}


@router.get("/api/inventory/export")
def export_inventory(request: Request):
    inventory = store(request)
    document = inventory.document()
    return Response(dump_inventory(document), media_type="application/yaml",
                    headers={"ETag": f'"{inventory.revision()}"',
                             "Content-Disposition": 'attachment; filename="anl4-inventory.yaml"'})


@router.post("/api/inventory/import", dependencies=[Depends(local_write)])
async def import_inventory(request: Request, response: Response,
                           expected: int = Depends(revision_header)):
    guard_desired_write(request, replace=True)
    parts = []
    size = 0
    async for part in request.stream():
        size += len(part)
        if size > 40_000_000:
            raise HTTPException(413, "Inventory YAML exceeds 40 MB.")
        parts.append(part)
    raw = b"".join(parts)
    try:
        document = load_inventory(raw.decode("utf-8"))
        if any(entity.labels.get("anl4.managed") == "true" for entity in document.entities):
            raise HTTPException(409, "Use the deployment expansion API for managed elements.")
        revision = store(request).replace(document, expected)
    except (InventoryConflict, ValueError, ValidationError, YAMLError, UnicodeDecodeError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "scenario": document.scenario, "counts": document.counts(),
            "networks": len(document.address_plan), "deployment": "planned"}


@router.get("/api/inventory/{entity_id}")
def get_entity(entity_id: str, response: Response, request: Request):
    try:
        result = store(request).get(entity_id)
    except InventoryNotFound as error:
        translate(error)
    etag(response, result["revision"])
    return result


@router.post("/api/inventory", status_code=201, dependencies=[Depends(local_write)])
def create_entity(payload: dict, request: Request, response: Response,
                  expected: int = Depends(revision_header)):
    guard_desired_write(request, payload=payload)
    try:
        entity = entity_adapter.validate_python(payload)
        revision = store(request).create(entity, expected)
    except (InventoryConflict, ValueError, ValidationError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "entity": entity.model_dump(mode="json"), "deployment": "planned"}


@router.post("/api/inventory/bulk", dependencies=[Depends(local_write)])
def bulk_inventory(payload: BulkRequest, request: Request, response: Response,
                   expected: int = Depends(revision_header)):
    guard_desired_write(request, replace=True)
    try:
        current = store(request).document()
        by_id = {entity.id: entity for entity in current.entities}
        for change in payload.changes:
            if change.op == "delete":
                if not change.entity_id or change.entity is not None:
                    raise ValueError("Delete needs entity_id and no entity payload")
                guard_desired_write(request, entity_id=change.entity_id)
                if change.entity_id not in by_id:
                    raise InventoryNotFound(change.entity_id)
                del by_id[change.entity_id]
            else:
                if change.entity is None:
                    raise ValueError(f"{change.op} needs an entity payload")
                guard_desired_write(request, payload=change.entity)
                entity = entity_adapter.validate_python(change.entity)
                if change.op == "create":
                    if change.entity_id is not None or entity.id in by_id:
                        raise InventoryConflict(f"Entity already exists or create has entity_id: {entity.id}")
                else:
                    if change.entity_id != entity.id or entity.id not in by_id:
                        raise InventoryNotFound(change.entity_id or entity.id)
                    guard_desired_write(request, entity_id=entity.id)
                    if by_id[entity.id].kind != entity.kind:
                        raise ValueError("Entity kind cannot change under an existing id")
                by_id[entity.id] = entity
        document = InventoryDocument(scenario=current.scenario, entities=list(by_id.values()))
        document.address_plan = allocate(document, current.address_plan)
        revision = store(request).replace(document, expected)
    except (InventoryConflict, InventoryNotFound, ValueError, ValidationError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "applied": len(payload.changes), "counts": document.counts()}


@router.put("/api/inventory/{entity_id}", dependencies=[Depends(local_write)])
def update_entity(entity_id: str, payload: dict, request: Request, response: Response,
                  expected: int = Depends(revision_header)):
    guard_desired_write(request, entity_id=entity_id, payload=payload)
    try:
        entity = entity_adapter.validate_python(payload)
        revision = store(request).update(entity_id, entity, expected)
    except (InventoryConflict, InventoryNotFound, ValueError, ValidationError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "entity": entity.model_dump(mode="json"), "deployment": "planned"}


@router.delete("/api/inventory/{entity_id}", dependencies=[Depends(local_write)])
def delete_entity(entity_id: str, request: Request, response: Response,
                  expected: int = Depends(revision_header)):
    guard_desired_write(request, entity_id=entity_id)
    try:
        revision = store(request).delete(entity_id, expected)
    except (InventoryConflict, InventoryNotFound, ValueError, ValidationError) as error:
        translate(error)
    etag(response, revision)
    return {"revision": revision, "deleted": entity_id}
