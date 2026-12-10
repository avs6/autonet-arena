"""Versioned profiles stored in the same SQLite database as inventory."""

import json
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel
from sqlalchemy import text
from sqlmodel import Field, Session, SQLModel, select

from anl4.domain.lab_profiles import LabProfile, dump_profile
from anl4.domain.store import InventoryConflict, InventoryNotFound


class LabProfileVersion(BaseModel):
    version: int
    author: str
    saved_at: datetime
    comment: str
    profile: LabProfile


class LabProfileRecord(SQLModel, table=True):
    name: str = Field(primary_key=True)
    version: int
    history: str


class ActiveLabProfile(SQLModel, table=True):
    id: int = Field(default=1, primary_key=True)
    name: str


class LabProfileStore:
    def __init__(self, engine, templates):
        self.engine = engine
        self.templates = templates
        LabProfileRecord.__table__.create(engine, checkfirst=True)
        ActiveLabProfile.__table__.create(engine, checkfirst=True)

    def active(self):
        with Session(self.engine) as session:
            active = session.get(ActiveLabProfile, 1)
            return active.name if active else None

    def mark_applied(self, name):
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            if name not in self.templates and session.get(LabProfileRecord, name) is None:
                return
            active = session.get(ActiveLabProfile, 1)
            if active:
                active.name = name
            else:
                session.add(ActiveLabProfile(name=name))
            session.commit()

    def list(self):
        with Session(self.engine) as session:
            records = session.exec(select(LabProfileRecord).order_by(LabProfileRecord.name)).all()
            return [{"name": name, "version": 0, "template": True} for name in self.templates] + [
                {"name": row.name, "version": row.version, "template": False} for row in records]

    def history(self, name):
        if name in self.templates:
            return []
        with Session(self.engine) as session:
            row = session.get(LabProfileRecord, name)
            if not row:
                raise InventoryNotFound(name)
            return [LabProfileVersion.model_validate(item) for item in json.loads(row.history)]

    def get(self, name, version=None):
        if name in self.templates and version in (None, 0):
            return self.templates[name], 0
        history = self.history(name)
        for entry in reversed(history):
            if version is None or entry.version == version:
                return entry.profile, entry.version
        raise InventoryNotFound(f"{name} version {version}")

    def save(self, profile, comment, original=None, expected=None, restore_version=None):
        if profile.name in self.templates or original in self.templates:
            raise InventoryConflict("Templates are read-only. Save a copy under a new name.")
        if len(dump_profile(profile).encode()) > 1024 * 1024:
            raise ValueError("Profile YAML must be at most 1 MiB")
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            existing = session.get(LabProfileRecord, original) if original else None
            if original and not existing:
                raise InventoryNotFound(original)
            if existing and existing.version != expected:
                raise InventoryConflict("The saved profile has changed. Reload before saving.")
            if original != profile.name and session.get(LabProfileRecord, profile.name):
                raise InventoryConflict(f"A profile named {profile.name} already exists")
            history: list[dict[str, Any]] = json.loads(existing.history) if existing else []
            if restore_version is not None:
                entry = next((item for item in history if item["version"] == restore_version), None)
                if entry is None:
                    raise InventoryNotFound(f"{original} version {restore_version}")
                profile = LabProfile.model_validate({**entry["profile"], "name": original})
            version = existing.version + 1 if existing else 1
            saved = LabProfileVersion(version=version, author="Local operator",
                                      saved_at=datetime.now(timezone.utc), comment=comment, profile=profile)
            history.append(saved.model_dump(mode="json"))
            if existing:
                existing.name = profile.name
                existing.version = version
                existing.history = json.dumps(history)
                active = session.get(ActiveLabProfile, 1)
                if active and active.name == original:
                    active.name = profile.name
            else:
                session.add(LabProfileRecord(name=profile.name, version=version, history=json.dumps(history)))
            session.commit()
            return saved

    def delete(self, name, expected):
        if name in self.templates:
            raise InventoryConflict("Templates are read-only")
        with Session(self.engine) as session:
            session.exec(text("BEGIN IMMEDIATE"))
            row = session.get(LabProfileRecord, name)
            if not row:
                raise InventoryNotFound(name)
            if row.version != expected:
                raise InventoryConflict("The saved profile has changed. Reload before deleting.")
            active = session.get(ActiveLabProfile, 1)
            if active and active.name == name:
                session.delete(active)
            session.delete(row)
            session.commit()
