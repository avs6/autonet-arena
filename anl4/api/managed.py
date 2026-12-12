"""Console surface for the managed deployment. Writes are TMF652 orders."""

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from anl4.api.security import operator_write
from anl4.tmf.models import OrderItem, ResourceOrder


router = APIRouter(prefix="/api/managed")


class ManagedOrderRequest(BaseModel):
    action: Literal["add", "add-ues", "delete"]
    gnb: str = Field(min_length=1, max_length=100)
    cran: str = "cran-west"
    ues: int = Field(default=1, ge=1, le=100)


def _service(request: Request):
    service = getattr(request.app.state, "tmf", None)
    if service is None:
        raise HTTPException(503, "No managed deployment is configured")
    return service


@router.get("/status")
def status(request: Request):
    return _service(request).status()


@router.get("/orders")
def list_orders(request: Request):
    return [order.model_dump(by_alias=True) for order in _service(request).list_orders()]


@router.get("/orders/{order_id}")
def get_order(order_id: str, request: Request):
    order = _service(request).order(order_id)
    if order is None:
        raise HTTPException(404, "Unknown managed order")
    return order


@router.post("/orders", status_code=201, dependencies=[Depends(operator_write)])
async def create_order(payload: ManagedOrderRequest, request: Request):
    service = _service(request)
    if payload.action == "add":
        item = OrderItem(action="add", resource={
            "resourceType": "GNodeB", "name": payload.gnb,
            "resourceCharacteristic": [{"name": "cran", "value": payload.cran},
                                       {"name": "ueCount", "value": payload.ues}]})
    elif payload.action == "add-ues":
        item = OrderItem(action="add", resource={
            "resourceType": "UeBlock", "name": payload.gnb,
            "resourceCharacteristic": [{"name": "gnb", "value": payload.gnb},
                                       {"name": "ueCount", "value": payload.ues}]})
    else:
        item = OrderItem(action="delete", resource={
            "id": payload.gnb, "resourceType": "GNodeB"})
    order = service.create_order(ResourceOrder(orderItem=[item]))
    asyncio.create_task(service.process_order(order.id))
    return order