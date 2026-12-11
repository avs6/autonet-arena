"""Desired inventory types. Runtime telemetry never belongs in these records."""

from datetime import datetime, timezone
from ipaddress import IPv4Network
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


Slug = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$", max_length=100)]


class Location(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


class Deployment(BaseModel):
    container_id: str | None = None
    ip_addresses: dict[str, str] = Field(default_factory=dict)
    image_digest: str | None = None
    status: Literal["planned", "rendering", "starting", "ready", "failed"] = "planned"
    reason: str | None = None


class Placement(BaseModel):
    """Where a deployable entity runs. Set by the placement policy."""

    model_config = ConfigDict(extra="forbid")

    host: str | None = None
    pod: str | None = None


class EntityBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Slug
    name: str = Field(min_length=1, max_length=200)
    kind: str
    labels: dict[str, str] = Field(default_factory=dict)
    admin_state: Literal["unlocked", "locked"] = "unlocked"
    created_at: datetime = Field(default_factory=utc_now)
    deployment: Deployment = Field(default_factory=Deployment)
    placement: Placement = Field(default_factory=Placement)
    location: Location | None = None
    address: str | None = None

    @field_validator("id")
    @classmethod
    def reserved_api_ids(cls, value):
        if value in {"summary", "export", "schema", "changes", "address-plan", "scenarios", "import"}:
            raise ValueError("Entity id is reserved for an inventory API route")
        return value


class Region(EntityBase):
    kind: Literal["region"] = "region"
    bbox: tuple[float, float, float, float] | None = None


class Host(EntityBase):
    """A deployment host from the profile. Created at plan time, not by a scenario."""

    kind: Literal["host"] = "host"
    docker_endpoint: str = "default"
    lab_nic: str | None = None
    cpu: int = Field(ge=1)
    memory_gb: int = Field(ge=1)
    roles: list[Literal["control", "core", "ran"]] = Field(min_length=1)


class CoreSite(EntityBase):
    kind: Literal["core_site"] = "core_site"
    region_id: Slug
    tier: Literal["regional", "national"] = "regional"
    location: Location


class CranSite(EntityBase):
    kind: Literal["cran_site"] = "cran_site"
    region_id: Slug
    core_site_id: Slug
    upf_mode: Literal["distributed-per-cran", "shared-regional", "multi-upf-weighted", "by-dnn"] = "distributed-per-cran"
    tac: int | None = Field(default=None, ge=1, le=16777215)
    location: Location


class CellSite(EntityBase):
    kind: Literal["cell_site"] = "cell_site"
    cran_site_id: Slug
    structure: Literal["macro", "small"] = "macro"
    location: Location


class GNodeB(EntityBase):
    kind: Literal["gnb"] = "gnb"
    cell_site_id: Slug
    cu_site_id: Slug
    gnb_id: int = Field(ge=1)
    id_length: int = Field(default=32, ge=22, le=32)
    plmn: str = Field(pattern=r"^[0-9]{5,6}$")
    tac: int = Field(ge=1, le=16777215)
    supported_slice_ids: list[Slug] = Field(default_factory=list)
    overlap_group: str | None = None
    estimated_power_w: float | None = Field(default=None, ge=0)
    location: Location


class Cell(EntityBase):
    kind: Literal["cell"] = "cell"
    gnb_id: Slug
    nci: int = Field(ge=1, lt=1 << 36)
    tac: int = Field(ge=1, le=16777215)


class NetworkFunction(EntityBase):
    kind: Literal["network_function"] = "network_function"
    nf_type: Literal["AMF", "SMF", "UPF", "NRF", "AUSF", "UDM", "UDR", "PCF", "NSSF", "SCP", "BSF"]
    version: str = "Open5GS"
    site_id: Slug
    serves_cran_ids: list[Slug] = Field(default_factory=list)
    dnn_ids: list[Slug] = Field(default_factory=list)
    # An SMF lists the UPFs it controls; each UPF belongs to exactly one SMF.
    controls_upf_ids: list[Slug] = Field(default_factory=list)


class UpfSelectionPolicy(EntityBase):
    kind: Literal["upf_selection_policy"] = "upf_selection_policy"
    mode: Literal["distributed-per-cran", "shared-regional", "multi-upf-weighted", "by-dnn"]
    smf_id: Slug | None = None
    upf_ids: list[Slug] = Field(default_factory=list)
    dnn_ids: list[Slug] = Field(default_factory=list)


class DataNetwork(EntityBase):
    kind: Literal["data_network"] = "data_network"
    dnn: str = Field(min_length=1)
    ue_pool: str | None = None
    s_nssai: str = "1"
    upf_ids: list[Slug] = Field(default_factory=list)

    @field_validator("ue_pool")
    @classmethod
    def valid_pool(cls, value):
        if value is not None:
            IPv4Network(value, strict=True)
        return value


class EdgeApp(EntityBase):
    kind: Literal["edge_app"] = "edge_app"
    site_id: Slug
    dnn_id: Slug
    endpoint: str


class Link(EntityBase):
    kind: Literal["link"] = "link"
    a: Slug
    b: Slug
    link_type: Literal["fronthaul", "backhaul", "N2", "N3", "N4", "N6"]
    srlg: str | None = None


class Subscriber(EntityBase):
    kind: Literal["subscriber"] = "subscriber"
    imsi: str = Field(pattern=r"^[0-9]{15}$")
    dnn_ids: list[Slug] = Field(default_factory=list)
    slice_ids: list[Slug] = Field(default_factory=list)


class UE(EntityBase):
    kind: Literal["ue"] = "ue"
    subscriber_id: Slug
    gnb_id: Slug
    traffic_profile: str = "edge-http"
    location: Location


class UeBlock(EntityBase):
    """One UERANSIM process holding 1-100 consecutive UEs on a gNodeB."""

    kind: Literal["ue_block"] = "ue_block"
    gnb_id: Slug
    first_imsi: str = Field(pattern=r"^[0-9]{15}$")
    count: int = Field(ge=1, le=100)
    probe_sample: float = Field(default=1.0, gt=0, le=1)


class Intent(EntityBase):
    kind: Literal["intent"] = "intent"
    owner: str
    scope_ids: list[Slug] = Field(default_factory=list)
    expectations: list[dict] = Field(default_factory=list)
    priority: int = Field(default=50, ge=0, le=100)
    status: Literal["proposed", "active", "compliant", "at_risk", "violated", "retired"] = "proposed"


class Slice(EntityBase):
    kind: Literal["slice"] = "slice"
    sst: int = Field(ge=0, le=255)
    sd: str | None = Field(default=None, pattern=r"^[0-9A-Fa-f]{6}$")
    dnn_ids: list[Slug] = Field(default_factory=list)
    upf_ids: list[Slug] = Field(default_factory=list)
    intent_ids: list[Slug] = Field(default_factory=list)


class MaintenanceWindow(EntityBase):
    kind: Literal["maintenance_window"] = "maintenance_window"
    scope_ids: list[Slug] = Field(default_factory=list)
    starts_at: datetime
    ends_at: datetime
    owner: str
    change_ticket: str | None = None
    expected_impact: str | None = None

    @model_validator(mode="after")
    def ordered_window(self):
        if self.ends_at <= self.starts_at:
            raise ValueError("Maintenance end must follow start")
        return self


class CustomerTicket(EntityBase):
    kind: Literal["customer_ticket"] = "customer_ticket"
    customer_alias: str
    ue_id: Slug | None = None
    symptom: str
    incident_id: str | None = None


class Runbook(EntityBase):
    kind: Literal["runbook"] = "runbook"
    path: str
    fault_classes: list[str] = Field(default_factory=list)
    entity_kinds: list[str] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)


class User(EntityBase):
    kind: Literal["user"] = "user"
    oidc_subject: str
    role_ids: list[Slug] = Field(default_factory=list)


class Role(EntityBase):
    kind: Literal["role"] = "role"
    permissions: list[str] = Field(default_factory=list)


Entity = Annotated[Union[
    Region, Host, CoreSite, CranSite, CellSite, GNodeB, Cell, NetworkFunction,
    UpfSelectionPolicy, DataNetwork, EdgeApp, Link, Subscriber, UE, UeBlock,
    Intent, Slice, MaintenanceWindow, CustomerTicket, Runbook, User, Role,
], Field(discriminator="kind")]
entity_adapter = TypeAdapter(Entity)


class InventoryDocument(BaseModel):
    schema_version: Literal["1"] = "1"
    scenario: str | None = None
    entities: list[Entity] = Field(default_factory=list)
    address_plan: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def valid_graph(self):
        by_id = {entity.id: entity for entity in self.entities}
        if len(by_id) != len(self.entities):
            raise ValueError("Inventory entity ids must be unique")
        unique_fields = ((GNodeB, "gnb_id"), (Cell, "nci"), (Subscriber, "imsi"),
                     (UeBlock, "first_imsi"))
        for entity_type, field in unique_fields:
            values = [getattr(entity, field) for entity in self.entities if isinstance(entity, entity_type)]
            if len(values) != len(set(values)):
                raise ValueError(f"Inventory {field} values must be unique")
        references = {
            "core_site": {"region_id": "region"},
            "cran_site": {"region_id": "region", "core_site_id": "core_site"},
            "cell_site": {"cran_site_id": "cran_site"},
            "gnb": {"cell_site_id": "cell_site", "cu_site_id": "cran_site"},
            "cell": {"gnb_id": "gnb"},
            "network_function": {"site_id": ("core_site", "cran_site")},
            "edge_app": {"site_id": ("core_site", "cran_site"), "dnn_id": "data_network"},
            "upf_selection_policy": {"smf_id": "network_function"},
            "ue": {"subscriber_id": "subscriber", "gnb_id": "gnb"},
            "ue_block": {"gnb_id": "gnb"},
            "customer_ticket": {"ue_id": "ue"},
        }
        list_references = {
            "gnb": {"supported_slice_ids": "slice"},
            "network_function": {"serves_cran_ids": "cran_site", "dnn_ids": "data_network",
                                 "controls_upf_ids": "network_function"},
            "upf_selection_policy": {"upf_ids": "network_function", "dnn_ids": "data_network"},
            "data_network": {"upf_ids": "network_function"},
            "subscriber": {"dnn_ids": "data_network", "slice_ids": "slice"},
            "intent": {"scope_ids": None},
            "slice": {"dnn_ids": "data_network", "upf_ids": "network_function", "intent_ids": "intent"},
            "maintenance_window": {"scope_ids": None},
            "user": {"role_ids": "role"},
        }
        for entity in self.entities:
            if isinstance(entity, GNodeB) and entity.gnb_id >= 1 << entity.id_length:
                raise ValueError(f"{entity.id}.gnb_id exceeds id_length")
            if isinstance(entity, Cell):
                parent = by_id.get(entity.gnb_id)
                if isinstance(parent, GNodeB) and entity.nci >> (36 - parent.id_length) != parent.gnb_id:
                    raise ValueError(f"{entity.id}.nci does not encode {parent.id}'s gNodeB ID")
            for field, expected_kind in references.get(entity.kind, {}).items():
                target_id = getattr(entity, field)
                if target_id is None:
                    continue
                target = by_id.get(target_id)
                if target is None or target.kind not in ((expected_kind,) if isinstance(expected_kind, str) else expected_kind):
                    raise ValueError(f"{entity.id}.{field} must reference {expected_kind}: {target_id}")
            for field, expected_kind in list_references.get(entity.kind, {}).items():
                for target_id in getattr(entity, field):
                    target = by_id.get(target_id)
                    if target is None or (expected_kind is not None and target.kind != expected_kind):
                        raise ValueError(f"{entity.id}.{field} must reference {expected_kind or 'an entity'}: {target_id}")
                    if field in {"upf_ids", "controls_upf_ids"} and getattr(target, "nf_type", None) != "UPF":
                        raise ValueError(f"{entity.id}.{field} must reference an UPF: {target_id}")
            if entity.placement.host:
                host = by_id.get(entity.placement.host)
                if not isinstance(host, Host):
                    raise ValueError(f"{entity.id}.placement.host must reference a host: {entity.placement.host}")
            if isinstance(entity, Link):
                if entity.a == entity.b or entity.a not in by_id or entity.b not in by_id:
                    raise ValueError(f"{entity.id} must link two existing, distinct entities")
            if isinstance(entity, UpfSelectionPolicy) and entity.smf_id:
                if getattr(by_id[entity.smf_id], "nf_type", None) != "SMF":
                    raise ValueError(f"{entity.id}.smf_id must reference an SMF")
        return self

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for entity in self.entities:
            counts[entity.kind] = counts.get(entity.kind, 0) + 1
        return counts
