"""PostgreSQL acceptance for supply-chain risk response closure."""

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
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.supply_risk_service import SupplyRiskService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run supply risk tests"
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
        subject="supply-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER, Role.ADMIN}),
        tenant_id=tenant_id,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"sr-{tenant_id.hex[:10]}", name="Supply Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"sr-{project_id.hex[:10]}",
                name="Supply Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "discrete-manufacturing", principal)
        ontology.publish(project_id, installed.draft.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Supplier",
            {
                "supplierId": "SUP-TEST",
                "supplierCode": "SUP-TEST",
                "name": "测试供应商",
                "status": "active",
                "riskTier": "high",
                "leadTimeDays": 30,
            },
            principal,
            idempotency_key="sr-supplier",
        )
        objects.create_object(
            project_id,
            "Material",
            {
                "materialId": "MAT-TEST",
                "materialCode": "M-TEST",
                "name": "测试物料",
                "materialType": "component",
                "uom": "EA",
                "safetyStock": 10.0,
                "status": "active",
            },
            principal,
            idempotency_key="sr-material",
        )
        objects.create_object(
            project_id,
            "PurchaseOrder",
            {
                "purchaseOrderId": "PO-TEST",
                "poNumber": "PO-TEST",
                "status": "approved",
                "orderDate": "2026-10-01",
                "expectedDate": "2026-10-15",
                "totalAmount": {"amount": "10000.00", "currency": "CNY"},
                "supplierId": "SUP-TEST",
                "buyerId": "EMP-TEST",
            },
            principal,
            idempotency_key="sr-po",
        )
        objects.create_object(
            project_id,
            "PurchaseOrderLine",
            {
                "purchaseOrderLineId": "POL-TEST",
                "lineNumber": "010",
                "quantity": 100,
                "receivedQuantity": 20,
                "unitPrice": {"amount": "100.00", "currency": "CNY"},
                "purchaseOrderId": "PO-TEST",
                "materialId": "MAT-TEST",
            },
            principal,
            idempotency_key="sr-pol",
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


def test_investigation_joins_supplier_chain(context: Context) -> None:
    with _session() as session:
        result = SupplyRiskService(session).investigate(
            context.project_id, "PO-TEST", context.principal
        )
        assert result["purchaseOrder"]["primaryKey"] == "PO-TEST"
        assert result["supplier"]["primaryKey"] == "SUP-TEST"
        assert [row["primaryKey"] for row in result["lines"]] == ["POL-TEST"]
        assert result["materials"][0]["primaryKey"] == "MAT-TEST"
        assert result["delayDays"] > 0
        steps = {item["step"]: item["done"] for item in result["checklist"]}
        assert steps["detect"] is True
        assert steps["open"] is False


def test_open_incident_expedite_and_close(context: Context) -> None:
    with _session() as session:
        service = SupplyRiskService(session)
        actions = ActionService(session)
        opened = actions.execute(
            context.project_id,
            "OpenSupplyRiskIncident",
            {
                "purchaseOrder": {"objectType": "PurchaseOrder", "primaryKey": "PO-TEST"},
                "supplierId": "SUP-TEST",
                "materialId": "MAT-TEST",
                "delayedDays": 30,
                "severity": "high",
                "rootCause": "供应商产能不足",
                "ownerId": "EMP-TEST",
                "impactAmount": {"amount": "10000.00", "currency": "CNY"},
            },
            context.principal,
            idempotency_key="sr-open",
        )
        assert opened.status == "succeeded"
        incident = service.investigate(context.project_id, "PO-TEST", context.principal)["incident"]
        assert incident is not None

        expedited = actions.execute(
            context.project_id,
            "ExpeditePurchaseOrder",
            {
                "purchaseOrder": {"objectType": "PurchaseOrder", "primaryKey": "PO-TEST"},
                "incidentId": incident["primaryKey"],
                "expectedDate": "2026-12-15",
                "reason": "客户承诺风险，申请加急",
            },
            context.principal,
            idempotency_key="sr-expedite",
        )
        assert expedited.status == "pending_approval"

        approver = Principal(
            subject="supply-approver",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.ADMIN}),
            tenant_id=context.tenant_id,
        )
        approved = actions.approve_execution(
            context.project_id, expedited.id, approver, comment="批准加急"
        )
        assert approved.status == "succeeded"

        closed = actions.execute(
            context.project_id,
            "CloseSupplyRiskIncident",
            {
                "incident": {
                    "objectType": "SupplyRiskIncident",
                    "primaryKey": incident["primaryKey"],
                },
                "rootCause": "供应商产能不足",
                "responseNotes": "已加急并写回 ERP",
            },
            context.principal,
            idempotency_key="sr-close",
        )
        assert closed.status == "succeeded"

        final = service.investigate(context.project_id, "PO-TEST", context.principal)
        assert final["closurePct"] == 100
        assert final["purchaseOrder"]["data"]["expectedDate"].startswith("2026-12-15")
