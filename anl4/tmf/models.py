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
    resourceSpecification: dict | None = None
    resourceCharacteristic: list[ResourceCharacteristic] = Field(default_factory=list)
    resourceRelationship: list[dict] = Field(default_factory=list)
    place: dict | None = None
    administrativeState: str = "unlocked"
    operationalState: str = "enable"
    category: str | None = None
    description: str | None = None
    type: str | None = Field(default=None, alias="@type")
    baseType: str | None = Field(default=None, alias="@baseType")
    schemaLocation: str | None = Field(default=None, alias="@schemaLocation")

    @property
    def resourceType(self) -> str | None:
        """Convenience for callers; TMF639 carries the type in resourceSpecification."""
        return (self.resourceSpecification or {}).get("id")


class Alarm(TmfBase):
    id: int | None = None
    href: str | None = None
    alarmType: str = "processingError"
    perceivedSeverity: str = "major"
    probableCause: str = "equipmentFailure"
    state: str = "raised"
    ackState: str = "unacknowledged"
    alarmRaisedTime: str | None = None
    alarmClearedTime: str | None = None
    alarmedObject: ResourceRef | dict | None = None
    sourceSystemId: str | None = None
    reportingSystemId: str | None = None
    alarmDetails: str | None = None
    specificProblem: str | None = None


class ServiceProblem(TmfBase):
    id: str | None = None
    href: str | None = None
    status: str = "acknowledged"
    description: str | None = None
    category: str = "networkIssue"
    impactImportanceFactor: str | None = None
    priority: int | None = None
    reason: str | None = None
    affectedResource: list[ResourceRef] = Field(default_factory=list)
    note: list[dict] = Field(default_factory=list)
    creationDate: str | None = None
    resolutionDate: str | None = None
    lastUpdate: str | None = None
    statusChangeDate: str | None = None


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
    callback: str
    query: str | None = None


class EventRecord(TmfBase):
    eventId: str
    eventTime: str
    eventType: str
    event: dict