"""PostgreSQL acceptance for predictive equipment maintenance closure."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import ActionService
from odp_db.equipment_risk_service import EquipmentRiskService
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run equipment risk tests"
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
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="equipment-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER, Role.ADMIN}),
        tenant_id=tenant_id,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"er-{tenant_id.hex[:10]}", name="Equipment Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"er-{project_id.hex[:10]}",
                name="Equipment Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "discrete-manufacturing", principal)
        ontology.publish(project_id, installed.draft.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Machine",
            {
                "machineId": "MCH-TEST",
                "assetTag": "MCH-TEST",
                "name": "测试设备",
                "status": "running",
                "installedAt": "2020-01-01",
                "workCenterId": "WC-TEST",
            },
            principal,
            idempotency_key="er-machine",
        )
        objects.create_object(
            project_id,
            "DowntimeEvent",
            {
                "downtimeEventId": "DT-TEST",
                "eventNumber": "DT-TEST",
                "reasonCode": "DT-FAULT",
                "category": "unplanned",
                "startedAt": "2026-10-01T00:00:00Z",
                "endedAt": "2026-10-01T04:00:00Z",
                "durationMinutes": 240,
                "machineId": "MCH-TEST",
            },
            principal,
            idempotency_key="er-downtime",
        )
        objects.create_object(
            project_id,
            "ProductionReport",
            {
                "productionReportId": "RPT-TEST",
                "reportNumber": "RPT-TEST",
                "reportedAt": "2026-10-02T00:00:00Z",
                "goodQuantity": 80,
                "scrapQuantity": 20,
                "operatorId": "EMP-TEST",
                "workOrderId": "WO-TEST",
                "machineId": "MCH-TEST",
            },
            principal,
            idempotency_key="er-report",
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


def test_investigation_joins_downtime_and_oee(context: Context) -> None:
    with _session() as session:
        result = EquipmentRiskService(session).investigate(
            context.project_id, "MCH-TEST", context.principal
        )
        assert result["machine"]["primaryKey"] == "MCH-TEST"
        assert [row["primaryKey"] for row in result["downtime"]] == ["DT-TEST"]
        assert result["oee"] is not None
        steps = {item["step"]: item["done"] for item in result["checklist"]}
        assert steps["evidence"] is True
        assert steps["detect"] is False


def test_detect_schedule_complete_and_verify(context: Context) -> None:
    with _session() as session:
        service = EquipmentRiskService(session)
        actions = ActionService(session)
        detected = actions.execute(
            context.project_id,
            "DetectEquipmentRisk",
            {
                "machine": {"objectType": "Machine", "primaryKey": "MCH-TEST"},
                "riskLevel": "high",
                "riskScore": 0.72,
                "signalSummary": "停机 240 分钟，OEE 偏低",
                "downtimeMinutes": 240,
                "oeeBefore": 0.55,
                "predictedFailureAt": "2026-12-20T00:00:00Z",
                "ownerId": "EMP-TEST",
            },
            context.principal,
            idempotency_key="er-detect",
        )
        assert detected.status == "succeeded"
        risk = service.investigate(context.project_id, "MCH-TEST", context.principal)["risk"]
        assert risk is not None

        scheduled = actions.execute(
            context.project_id,
            "SchedulePredictiveMaintenance",
            {
                "risk": {"objectType": "EquipmentRisk", "primaryKey": risk["primaryKey"]},
                "machineId": "MCH-TEST",
                "scheduledStart": "2026-12-15T00:00:00Z",
                "technicianId": "EMP-TEST",
                "notes": "预测性维护",
            },
            context.principal,
            idempotency_key="er-schedule",
        )
        assert scheduled.status == "pending_approval"

        approver = Principal(
            subject="equipment-approver",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.ADMIN}),
            tenant_id=context.tenant_id,
        )
        approved = actions.approve_execution(
            context.project_id, scheduled.id, approver, comment="批准预测性维护"
        )
        assert approved.status == "succeeded"

        state = service.investigate(context.project_id, "MCH-TEST", context.principal)
        order = state["maintenanceOrder"]
        assert order is not None

        completed = actions.execute(
            context.project_id,
            "CompleteMaintenanceOrder",
            {
                "maintenanceOrder": {
                    "objectType": "MaintenanceOrder",
                    "primaryKey": order["primaryKey"],
                },
                "resultNotes": "维护完成",
            },
            context.principal,
            idempotency_key="er-complete",
        )
        assert completed.status == "succeeded"

        verified = actions.execute(
            context.project_id,
            "VerifyEquipmentRisk",
            {
                "risk": {"objectType": "EquipmentRisk", "primaryKey": risk["primaryKey"]},
                "oeeAfter": 0.78,
                "verificationNotes": "OEE 回升至 0.78",
            },
            context.principal,
            idempotency_key="er-verify",
        )
        assert verified.status == "succeeded"

        final = service.investigate(context.project_id, "MCH-TEST", context.principal)
        assert final["closurePct"] == 100
        assert final["risk"]["data"]["status"] == "closed"
        assert final["risk"]["data"]["oeeAfter"] == 0.78
