"""PostgreSQL acceptance for the manufacturing quality incident closure."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import ActionService
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.quality_incident_service import QualityIncidentService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run quality incident tests"
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("quality_quarantine"):
            pytest.skip("N4/N5 migrations are not applied")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="quality-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER, Role.ADMIN}),
        tenant_id=tenant_id,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"qi-{tenant_id.hex[:10]}", name="Incident Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"qi-{project_id.hex[:10]}",
                name="Incident Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "discrete-manufacturing", principal)
        ontology.publish(project_id, installed.draft.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "WorkOrder",
            {
                "workOrderId": "WO-TEST",
                "workOrderNumber": "WO-TEST",
                "status": "completed",
                "plannedQuantity": 10,
                "completedQuantity": 8,
                "scrapQuantity": 2,
                "plannedStart": "2026-11-01T00:00:00Z",
                "plannedEnd": "2026-11-02T00:00:00Z",
                "productionOrderId": "PRO-TEST",
                "workCenterId": "WC-TEST",
                "createdAt": "2026-11-01T00:00:00Z",
                "updatedAt": "2026-11-02T00:00:00Z",
            },
            principal,
            idempotency_key="qi-wo",
        )
        objects.create_object(
            project_id,
            "Batch",
            {
                "batchId": "BAT-TEST",
                "batchNumber": "BAT-TEST",
                "status": "released",
                "producedAt": "2026-11-01T01:00:00Z",
                "quantity": {"value": 10.0, "uom": "EA"},
                "workOrderId": "WO-TEST",
                "materialId": "MAT-TEST",
            },
            principal,
            idempotency_key="qi-batch",
        )
        objects.create_object(
            project_id,
            "QualityInspection",
            {
                "qualityInspectionId": "QI-TEST",
                "inspectionNumber": "QI-TEST",
                "inspectedAt": "2026-11-02T00:00:00Z",
                "result": "fail",
                "sampleSize": 40,
                "defectCount": 2,
                "workOrderId": "WO-TEST",
                "batchId": "BAT-TEST",
                "inspectorId": "EMP-TEST",
            },
            principal,
            idempotency_key="qi-inspection",
        )
        objects.create_object(
            project_id,
            "Defect",
            {
                "defectId": "DEF-TEST",
                "defectNumber": "DEF-TEST",
                "defectCode": "D-FIT",
                "description": "装配间隙超差",
                "severity": "critical",
                "detectedAt": "2026-11-02T00:00:00Z",
                "quantity": 2,
                "qualityInspectionId": "QI-TEST",
                "ownerId": "EMP-TEST",
            },
            principal,
            idempotency_key="qi-defect",
        )
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )


def test_investigation_stitches_object_chain_and_checklist(context: Context) -> None:
    with _session() as session:
        result = QualityIncidentService(session).investigate(
            context.project_id, "QI-TEST", context.principal
        )
        assert result["inspection"]["primaryKey"] == "QI-TEST"
        assert result["batch"]["primaryKey"] == "BAT-TEST"
        assert result["workOrder"]["primaryKey"] == "WO-TEST"
        assert len(result["defects"]) == 1
        assert result["incident"] is None
        steps = {item["step"]: item["done"] for item in result["checklist"]}
        assert steps["detect"] is True
        assert steps["defect"] is True
        assert steps["open"] is False
        assert result["closurePct"] == 33


def test_open_incident_updates_closure(context: Context) -> None:
    with _session() as session:
        service = QualityIncidentService(session)
        params: dict[str, Any] = {
            "inspection": {"objectType": "QualityInspection", "primaryKey": "QI-TEST"},
            "defectId": "DEF-TEST",
            "severity": "critical",
            "rootCauseCode": "D-FIT",
            "ownerId": "EMP-TEST",
        }
        execution = ActionService(session).execute(
            context.project_id,
            "OpenQualityIncident",
            params,
            context.principal,
            idempotency_key="qi-open",
        )
        assert execution.status == "succeeded"

        result = service.investigate(context.project_id, "QI-TEST", context.principal)
        assert result["incident"] is not None
        assert result["incident"]["data"]["status"] == "open"
        assert result["incident"]["data"]["batchId"] == "BAT-TEST"
        assert any(
            item["actionType"] == "OpenQualityIncident" for item in result["actions"]
        )

        incidents = service.list_incidents(context.project_id, context.principal)
        assert [item["primaryKey"] for item in incidents] == [
            result["incident"]["primaryKey"]
        ]
        assert (
            session.scalar(
                select(ObjectRecord).where(
                    ObjectRecord.object_type == "QualityIncident",
                    ObjectRecord.primary_key == result["incident"]["primaryKey"],
                )
            )
            is not None
        )
