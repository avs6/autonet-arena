"""Revisioned desired inventory in SQLite; no Docker operations occur here."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import delete, func, text
from sqlmodel import Field, SQLModel, Session, create_engine, select

from anl4.domain.addressing import allocate, validate_plan
from anl4.domain.models import Deployment, Entity, InventoryDocument, entity_adapter


class InventoryConflict(Exception):
    pass


class InventoryNotFound(Exception):
    pass


class EntityRecord(SQLModel, table=True):
    id: str = Field(primary_key=True)
    kind: str = Field(index=True)
    payload: str


class DeploymentRecord(SQLModel, table=True):
    entity_id: str = Field(primary_key=True)
    payload: str


class InventoryRevision(SQLModel, table=True):
    id: int = Field(default=1, primary_key=True)
    revision: int = 0
    scenario: str | None = None
    address_plan: str = "{}"


class InventoryChange(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    revision: int = Field(index=True)
    operation: str
    entity_id: str | None = None
    entity_kind: str | None = None


class InventoryStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 30},
        )
        with self.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA journal_mode=WAL")
        SQLModel.metadata.create_all(self.engine)
        with Session(self.engine) as session:
            if session.get(InventoryRevision, 1) is None:
                session.add(InventoryRevision())
            # Upgrade inventory written before observed state had a separate table.
            rows = session.exec(select(EntityRecord)).all()
            gnbs = {row.id: json.loads(row.payload) for row in rows if row.kind == "gnb"}
            for row in rows:
                payload = json.loads(row.payload)
                deployment = payload.pop("deployment", None)
                if deployment and deployment.get("status") != "planned" and not session.get(DeploymentRecord, row.id):
                    session.add(DeploymentRecord(entity_id=row.id, payload=json.dumps(deployment)))
                if row.kind == "cell" and payload["gnb_id"] in gnbs:
                    gnb = gnbs[payload["gnb_id"]]
                    shift = 36 - gnb.get("id_length", 32)
                    if payload["nci"] >> shift != gnb["gnb_id"] and payload["nci"] == gnb["gnb_id"]:
                        payload["nci"] = gnb["gnb_id"] << shift
                row.payload = json.dumps(payload)
            session.commit()

    def close(self) -> None:
        self.engine.dispose()

    @staticmethod
    def _meta(session: Session, expected: int | None = None) -> InventoryRevision:
        meta = session.get(InventoryRevision, 1)
        if meta is None:
            raise RuntimeError("Inventory metadata missing")
        if expected is not None and meta.revision != expected:
            raise InventoryConflict(f"Inventory revision changed from {expected} to {meta.revision}")
        return meta

    @staticmethod
    def _row(entity: Entity) -> EntityRecord:
        return EntityRecord(id=entity.id, kind=entity.kind,
                            payload=entity.model_dump_json(exclude={"deployment"}))

    @staticmethod
    def _entities(session: Session) -> list[Entity]:
        records = session.exec(select(EntityRecord)).all()
        observed = {row.entity_id: Deployment.model_validate_json(row.payload)
                    for row in session.exec(select(DeploymentRecord)).all()}
        entities = [entity_adapter.validate_json(row.payload) for row in records]
        for entity in entities:
            entity.deployment = observed.get(entity.id, Deployment())
        return entities

    @staticmethod
    def _observed(session: Session, entity_id: str) -> Deployment:
        row = session.get(DeploymentRecord, entity_id)
        return Deployment.model_validate_json(row.payload) if row else Deployment()

    @staticmethod
    def _record_change(session: Session, meta: InventoryRevision, operation: str, entity: Entity | None):
        meta.revision += 1
        session.add(InventoryChange(revision=meta.revision, operation=operation,
                                    entity_id=entity.id if entity else None,
                                    entity_kind=entity.kind if entity else None))

    def revision(self) -> int:
        with Session(self.engine) as session:
            return self._meta(session).revision

    def summary(self) -> dict:
        with Session(self.engine) as session:
            meta = self._meta(session)
            counts = session.exec(select(EntityRecord.kind, func.count()).group_by(EntityRecord.kind)).all()
            return {"revision": meta.revision, "scenario": meta.scenario,
                    "counts": {kind: count for kind, count in counts},
                    "networks": len(json.loads(meta.address_plan))}

    def list(self, kind: str | None = None, offset: int = 0, limit: int = 100) -> dict:
        with Session(self.engine) as session:
            meta = self._meta(session)
            query = select(EntityRecord)
            count_query = select(func.count()).select_from(EntityRecord)
            if kind:
                query = query.where(EntityRecord.kind == kind)
                count_query = count_query.where(EntityRecord.kind == kind)
            total = session.exec(count_query).one()
            rows = session.exec(query.order_by(EntityRecord.id).offset(offset).limit(limit)).all()
            return {"revision": meta.revision, "total": total, "offset": offset, "limit": limit,
                    "entities": [{**json.loads(row.payload), "deployment": self._observed(session, row.id).model_dump(mode="json")}
                                 for row in rows]}

    def get(self, entity_id: str) -> dict:
        with Session(self.engine) as session:
            meta = self._meta(session)
            row = session.get(EntityRecord, entity_id)
            if row is None:
                raise InventoryNotFound(entity_id)
            return {"revision": meta.revision, "entity":
                    {**json.loads(row.payload), "deployment": self._observed(session, row.id).model_dump(mode="json")}}

    def document(self) -> InventoryDocument:
        return self.versioned_document()[1]

    def versioned_document(self) -> tuple[int, InventoryDocument]:
        with Session(self.engine) as session:
            session.exec(text("BEGIN"))
            meta = self._meta(session)
            document = InventoryDocument(scenario=meta.scenario, entities=self._entities(session),
                                         address_plan=json.loads(meta.address_plan))
            return meta.revision, document

    def addresses(self) -> dict:
        with Session(self.engine) as session:
            meta = self._meta(session)
            return {"revision": meta.revision, "address_plan": json.loads(meta.address_plan)}

    def changes(self, offset: int = 0, limit: int = 100) -> list[dict]:
        with Session(self.engine) as session:
            rows = session.exec(select(InventoryChange).order_by(InventoryChange.revision.desc())
                                .offset(offset).limit(limit)).all()
            return [row.model_dump() for row in rows]

    def set_deployment(self, entity_id: str, deployment: Deployment) -> None:
        """Update observed deployment state without changing desired-state revision."""
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            if session.get(EntityRecord, entity_id) is None:
                return
            row = session.get(DeploymentRecord, entity_id)
            if row is None:
                row = DeploymentRecord(entity_id=entity_id, payload=deployment.model_dump_json())
                session.add(row)
            else:
                row.payload = deployment.model_dump_json()
            session.commit()

    def replace(self, document: InventoryDocument, expected: int) -> int:
        if document.address_plan != allocate(document, document.address_plan):
            raise ValueError("Address plan does not match inventory entities")
        validate_plan(document.address_plan)
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            meta = self._meta(session, expected)
            old_payloads = {row.id: row.payload for row in session.exec(select(EntityRecord)).all()}
            new_rows = [self._row(entity) for entity in document.entities]
            unchanged = {row.id for row in new_rows if old_payloads.get(row.id) == row.payload}
            for observed in session.exec(select(DeploymentRecord)).all():
                if observed.entity_id not in unchanged:
                    session.delete(observed)
            session.exec(delete(EntityRecord))
            session.add_all(new_rows)
            meta.scenario = document.scenario
            meta.address_plan = json.dumps(document.address_plan, sort_keys=True)
            self._record_change(session, meta, "replace", None)
            session.commit()
            return meta.revision

    def create(self, entity: Entity, expected: int) -> int:
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            meta = self._meta(session, expected)
            if session.get(EntityRecord, entity.id):
                raise InventoryConflict(f"Entity already exists: {entity.id}")
            document = InventoryDocument(scenario=meta.scenario, entities=[*self._entities(session), entity])
            addresses = allocate(document, json.loads(meta.address_plan))
            validate_plan(addresses)
            session.add(self._row(entity))
            meta.address_plan = json.dumps(addresses, sort_keys=True)
            self._record_change(session, meta, "create", entity)
            session.commit()
            return meta.revision

    def update(self, entity_id: str, entity: Entity, expected: int) -> int:
        if entity.id != entity_id:
            raise ValueError("Entity id cannot change")
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            meta = self._meta(session, expected)
            row = session.get(EntityRecord, entity_id)
            if row is None:
                raise InventoryNotFound(entity_id)
            if row.kind != entity.kind:
                raise ValueError("Entity kind cannot change under an existing id")
            document = InventoryDocument(scenario=meta.scenario, entities=[entity if old.id == entity_id else old
                                                   for old in self._entities(session)])
            addresses = allocate(document, json.loads(meta.address_plan))
            validate_plan(addresses)
            row.kind = entity.kind
            row.payload = entity.model_dump_json(exclude={"deployment"})
            meta.address_plan = json.dumps(addresses, sort_keys=True)
            self._record_change(session, meta, "update", entity)
            session.commit()
            return meta.revision

    def delete(self, entity_id: str, expected: int) -> int:
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            meta = self._meta(session, expected)
            row = session.get(EntityRecord, entity_id)
            if row is None:
                raise InventoryNotFound(entity_id)
            entity = entity_adapter.validate_json(row.payload)
            document = InventoryDocument(scenario=meta.scenario,
                                         entities=[old for old in self._entities(session) if old.id != entity_id])
            addresses = allocate(document, json.loads(meta.address_plan))
            validate_plan(addresses)
            session.delete(row)
            deployment = session.get(DeploymentRecord, entity_id)
            if deployment:
                session.delete(deployment)
            meta.address_plan = json.dumps(addresses, sort_keys=True)
            self._record_change(session, meta, "delete", entity)
            session.commit()
            return meta.revision
