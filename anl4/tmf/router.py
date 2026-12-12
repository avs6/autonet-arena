"""Tier-1 TM Forum Open API routes (639, 642, 656, 652, 688, plus 634/673/675)."""

import asyncio

from fastapi import APIRouter, Query, Request, Response

from anl4.tmf.behavior import apply_fields, apply_filter, error, page, set_headers, sort_items
from anl4.tmf.models import EventSubscription, ResourceOrder
from anl4.tmf.service import TmfService, TmfUnavailable


router = APIRouter()


def service(request: Request) -> TmfService:
    instance = getattr(request.app.state, "tmf", None)
    if instance is None:
        error(503, "SERVICE_UNAVAILABLE", "TMF service is not configured",
              "Set ANL4_TMF_STACK and start the console with a saved deployment")
    return instance


def _run(request: Request):
    try:
        return service(request)
    except TmfUnavailable as exc:
        error(503, "SERVICE_UNAVAILABLE", "Managed deployment unavailable", str(exc))


def _listing(request, response, items, offset, limit, fields, filter_expression, sort):
    try:
        rows = [item.model_dump(by_alias=True, exclude_none=True) for item in items]
    except TmfUnavailable as exc:
        error(503, "SERVICE_UNAVAILABLE", "Managed deployment unavailable", str(exc))
    rows = apply_filter(rows, filter_expression)
    rows = sort_items(rows, sort)
    total = len(rows)
    result = [apply_fields(row, fields) for row in page(rows, offset, limit)]
    set_headers(response, total, offset, limit)
    return result


@router.get("/tmf-api/resourceInventoryManagement/v4/resource")
def list_resources(request: Request, response: Response, offset: int = 0,
                   limit: int = Query(default=20, ge=1, le=100), fields: str | None = None,
                   filter: str | None = None, sort: str | None = None):
    instance = _run(request)
    return _listing(request, response, instance.resources(), offset, limit, fields, filter, sort)


@router.get("/tmf-api/resourceInventoryManagement/v4/resource/{resource_id}")
def get_resource(resource_id: str, request: Request, response: Response):
    resource = _run(request).resource(resource_id)
    if resource is None:
        error(404, "RESOURCE_NOT_FOUND", "Resource not found", resource_id)
    return resource


@router.patch("/tmf-api/resourceInventoryManagement/v4/resource/{resource_id}")
def patch_resource(resource_id: str, payload: dict, request: Request):
    try:
        resource = _run(request).update_resource(resource_id, payload)
    except ValueError as error_detail:
        error(422, "INVALID_RESOURCE", str(error_detail), resource_id)
    if resource is None:
        error(404, "RESOURCE_NOT_FOUND", "Resource not found", resource_id)
    return resource


@router.get("/tmf-api/alarmManagement/v4/alarm")
def list_alarms(request: Request, response: Response, offset: int = 0,
                limit: int = Query(default=20, ge=1, le=100), fields: str | None = None,
                filter: str | None = None, sort: str | None = None):
    instance = _run(request)
    return _listing(request, response, instance.alarms(), offset, limit, fields, filter, sort)


@router.get("/tmf-api/alarmManagement/v4/alarm/{alarm_id}")
def get_alarm(alarm_id: str, request: Request):
    alarm = _run(request).alarm(alarm_id)
    if alarm is None:
        error(404, "ALARM_NOT_FOUND", "Alarm not found", alarm_id)
    return alarm


@router.patch("/tmf-api/alarmManagement/v4/alarm/{alarm_id}")
def patch_alarm(alarm_id: str, payload: dict, request: Request):
    try:
        alarm = _run(request).update_alarm(alarm_id, payload)
    except ValueError as error_detail:
        error(422, "INVALID_ALARM", str(error_detail), alarm_id)
    if alarm is None:
        error(404, "ALARM_NOT_FOUND", "Alarm not found", alarm_id)
    return alarm


@router.get("/tmf-api/serviceProblemManagement/v4/serviceProblem")
def list_problems(request: Request, response: Response, offset: int = 0,
                  limit: int = Query(default=20, ge=1, le=100), fields: str | None = None,
                  filter: str | None = None, sort: str | None = None):
    instance = _run(request)
    return _listing(request, response, instance.problems(), offset, limit, fields, filter, sort)


@router.get("/tmf-api/serviceProblemManagement/v4/serviceProblem/{problem_id}")
def get_problem(problem_id: str, request: Request):
    problem = _run(request).problem(problem_id)
    if problem is None:
        error(404, "PROBLEM_NOT_FOUND", "Service problem not found", problem_id)
    return problem


@router.patch("/tmf-api/serviceProblemManagement/v4/serviceProblem/{problem_id}")
def patch_problem(problem_id: str, payload: dict, request: Request):
    problem = _run(request).update_problem(problem_id, payload)
    if problem is None:
        error(404, "PROBLEM_NOT_FOUND", "Service problem not found", problem_id)
    return problem


@router.get("/tmf-api/resourceOrderManagement/v4/resourceOrder")
def list_orders(request: Request, response: Response, offset: int = 0,
                limit: int = Query(default=20, ge=1, le=100), fields: str | None = None,
                filter: str | None = None, sort: str | None = None):
    instance = _run(request)
    return _listing(request, response, instance.list_orders(), offset, limit, fields, filter, sort)


@router.post("/tmf-api/resourceOrderManagement/v4/resourceOrder", status_code=201)
async def create_order(order: ResourceOrder, request: Request, response: Response):
    instance = _run(request)
    created = instance.create_order(order)
    asyncio.create_task(instance.process_order(created.id))
    response.headers["Location"] = created.href
    return created


@router.get("/tmf-api/resourceOrderManagement/v4/resourceOrder/{order_id}")
def get_order(order_id: str, request: Request):
    order = _run(request).order(order_id)
    if order is None:
        error(404, "ORDER_NOT_FOUND", "Resource order not found", order_id)
    return order


@router.get("/tmf-api/resourceCatalogManagement/v4/resourceCatalog")
def list_catalog(request: Request):
    return _run(request).catalog()


@router.get("/tmf-api/resourceCatalogManagement/v4/resourceSpecification")
def list_specifications(request: Request):
    return _run(request).catalog()


@router.get("/tmf-api/geographicSiteManagement/v4/geographicSite")
def list_sites(request: Request):
    return _run(request).geographic_sites()


@router.get("/tmf-api/geographicAddressManagement/v4/geographicAddress")
def list_addresses(request: Request):
    return _run(request).geographic_sites()


@router.post("/tmf-api/eventManagement/v4/hub", status_code=201)
def register_hub(subscription: EventSubscription, request: Request, response: Response):
    created = _run(request).register_hub(subscription)
    response.headers["Location"] = f"/tmf-api/eventManagement/v4/hub/{created.id}"
    return created


@router.get("/tmf-api/eventManagement/v4/hub")
def list_hubs(request: Request):
    return _run(request).list_hubs()


@router.delete("/tmf-api/eventManagement/v4/hub/{hub_id}", status_code=204)
def delete_hub(hub_id: str, request: Request):
    if not _run(request).delete_hub(hub_id):
        error(404, "HUB_NOT_FOUND", "Event hub not found", hub_id)