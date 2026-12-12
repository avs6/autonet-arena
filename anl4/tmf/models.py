"""Hand-written tier-1 TMF models. Pinned API versions live in VERSIONS.md."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class TmfBase(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")


class ResourceCharacteristic(TmfBase):
    name: str
    value: Any = None
    valueType: str | None = None


class ResourceRef(TmfBase):
    id: str
    href: str | None = None
    name: str | None = None
    referredType: str | None = Field(default=None, alias="@referredType")


class Resource(TmfBase):
    id: str | None = None
    href: str | None = None
    name: str
    resourceType: str
    resourceCharacteristic: list[ResourceCharacteristic] = Field(default_factory=list)
    resourceRelationship: list[dict] = Field(default_factory=list)
    place: dict | None = None
    administrativeState: str = "unlocked"
    operationalState: str = "enabled"
    category: str | None = None
    description: str | None = None
    type: str | None = Field(default=None, alias="@type")
    baseType: str | None = Field(default=None, alias="@baseType")
    schemaLocation: str | None = Field(default=None, alias="@schemaLocation")


class Alarm(TmfBase):
    id: str | None = None
    href: str | None = None
    alarmType: str = "processingError"
    perceivedSeverity: str = "major"
    probableCause: str = "equipmentFailure"
    state: str = "raised"
    alarmRaisedTime: str | None = None
    alarmClearedTime: str | None = None
    alarmedObject: ResourceRef | dict | None = None
    source: dict | None = None
    specificProblem: list[dict] = Field(default_factory=list)


class ServiceProblem(TmfBase):
    id: str | None = None
    href: str | None = None
    status: str = "acknowledged"
    severity: str = "major"
    description: str | None = None
    category: str = "networkIssue"
    affectedResource: list[ResourceRef] = Field(default_factory=list)
    rootCause: str | None = None
    resolutionNote: list[dict] = Field(default_factory=list)
    openedDate: str | None = None
    closedDate: str | None = None


class OrderItem(TmfBase):
    id: str | None = None
    action: str
    resource: dict | None = None
    state: str = "acknowledged"


class ResourceOrder(TmfBase):
    id: str | None = None
    href: str | None = None
    externalId: str | None = None
    state: str = "acknowledged"
    orderDate: str | None = None
    completionDate: str | None = None
    orderItem: list[OrderItem] = Field(min_length=1)
    relatedParty: list[dict] = Field(default_factory=list)


class EventSubscription(TmfBase):
    id: str | None = None
    href: str | None = None
    callback: str
    query: str | None = None


class EventRecord(TmfBase):
    eventId: str
    eventTime: str
    eventType: str
    event: dict