"""PostgreSQL acceptance for entity resolution (R4-4b)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.entity_resolution_service import EntityResolutionService
from odp_db.models import AuditEvent, ObjectRecord, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL entity resolution tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="resolution-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"resolve-{tenant_id.hex[:10]}", name="Resolution Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"resolve-{project_id.hex[:10]}",
                name="Resolution Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        pack["spec"]["entityResolutions"] = [
            {
                "apiName": "supplierDedupe",
                "displayName": "供应商去重",
                "objectType": "Supplier",
                "matchKeys": ["name"],
                "strategy": "manual",
            }
        ]
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)

        objects = ObjectService(session)
        for primary_key in ("S-1", "S-2"):
            objects.create_object(
                project_id,
                "Supplier",
                {
                    "supplierId": primary_key,
                    "name": "Same Supplier",
                    "status": "active",
                    "riskTier": "low",
                },
                principal,
                idempotency_key=f"resolve-{primary_key}",
            )
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_duplicate_detection_and_merge(context: Context) -> None:
    with _session() as session:
        service = EntityResolutionService(session)
        report = service.find_duplicates(context.project_id, "supplierDedupe", context.principal)
        assert len(report["duplicates"]) == 1
        members = report["duplicates"][0]["objects"]
        assert len(members) == 2

        result = service.merge(
            context.project_id,
            "supplierDedupe",
            "S-1",
            ["S-2"],
            context.principal,
        )
        assert result["merged"] == 1

        active = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == context.project_id,
                ObjectRecord.object_type == "Supplier",
                ObjectRecord.primary_key == "S-2",
            )
        )
        assert active is not None and active.deleted_at is not None
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type == "entity.resolved",
            )
        )
        assert audit is not None


def test_source_priority_survivorship_and_auto_merge(context: Context) -> None:
    pid = context.project_id
    principal = context.principal
    with _session() as session:
        ontology = OntologyService(session)
        draft = ontology.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        supplier = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Supplier"
        )
        supplier["properties"].append(
            {"apiName": "sourceSystem", "displayName": "Source system", "dataType": {"type": "string"}}
        )
        pack["spec"]["entityResolutions"] = [
            {
                "apiName": "supplierDedupe",
                "displayName": "供应商去重",
                "objectType": "Supplier",
                "matchKeys": ["name"],
                "sourceProperty": "sourceSystem",
                "strategy": "sourcePriority",
                "sourcePriority": ["ERP", "MES"],
                "confidenceFields": ["status"],
                "confidenceWeights": {"status": 1.0, "name": 0.0},
                "sourcePriorityBonus": 0.2,
                "confidenceThreshold": 0.8,
                "goldenFields": ["leadTimeDays"],
                "autoMerge": True,
            }
        ]
        updated = ontology.put_draft(pid, pack, draft.revision, principal)
        ontology.publish(pid, updated.revision, principal)

        objects = ObjectService(session)
        for primary_key, source, risk, status in (
            ("S-1", "MES", "low", "active"),
            ("S-2", "ERP", "high", "suspended"),
        ):
            current = objects.get_object(pid, "Supplier", primary_key, principal)
            objects.update_object(
                pid,
                "Supplier",
                primary_key,
                {
                    "sourceSystem": source,
                    "riskTier": risk,
                    "status": status,
                    **({"leadTimeDays": 30} if source == "MES" else {}),
                },
                current.revision,
                principal,
                idempotency_key=f"survivorship-{primary_key}",
            )

        service = EntityResolutionService(session)
        report = service.find_duplicates(pid, "supplierDedupe", principal)
        group = report["duplicates"][0]
        assert group["suggestedSurvivor"] == "S-2"
        assert group["goldenRecord"]["leadTimeDays"] == 30
        assert any(
            detail["field"] == "status" and detail["weight"] == 1.0
            for detail in group["confidenceDetails"]
        )
        # One status mismatch + source-priority bonus (0.5 + 0.2) is below 0.8.
        assert group["confidence"] == 0.7
        assert service.auto_merge(pid, "supplierDedupe", principal)["merged"] == 0

        current = objects.get_object(pid, "Supplier", "S-1", principal)
        objects.update_object(
            pid,
            "Supplier",
            "S-1",
            {"status": "suspended"},
            current.revision,
            principal,
            idempotency_key="survivorship-align-status",
        )
        report = service.find_duplicates(pid, "supplierDedupe", principal)
        assert report["duplicates"][0]["confidence"] == 1.0
        result = service.auto_merge(pid, "supplierDedupe", principal)
        assert result["merged"] >= 1

        survivor = objects.get_object(pid, "Supplier", "S-2", principal)
        assert survivor.data["leadTimeDays"] == 30
        active_keys = {
            row.primary_key
            for row in session.scalars(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == pid,
                    ObjectRecord.object_type == "Supplier",
                    ObjectRecord.deleted_at.is_(None),
                )
            ).all()
        }
        assert "S-2" in active_keys and "S-1" not in active_keys

        events = {
            row.event_type
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.project_id == pid)
            ).all()
        }
        assert {"entity.golden_record", "entity.resolved", "entity.auto_merged"} <= events
