"""PostgreSQL acceptance for order fulfillment risk closure."""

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
from odp_db.fulfillment_risk_service import FulfillmentRiskService
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run fulfillment risk tests"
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
        subject="fulfillment-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER, Role.ADMIN}),
        tenant_id=tenant_id,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"fr-{tenant_id.hex[:10]}", name="Fulfillment Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"fr-{project_id.hex[:10]}",
                name="Fulfillment Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "discrete-manufacturing", principal)
        ontology.publish(project_id, installed.draft.revision, principal)

        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Customer",
            {
                "customerId": "CUS-TEST",
                "customerNumber": "CUS-TEST",
                "name": "测试客户",
                "segment": "enterprise",
                "country": "CN",
                "status": "active",
                "createdAt": "2026-10-01T00:00:00Z",
                "updatedAt": "2026-10-02T00:00:00Z",
            },
            principal,
            idempotency_key="fr-customer",
        )
        objects.create_object(
            project_id,
            "SalesOrder",
            {
                "salesOrderId": "SO-TEST",
                "orderNumber": "SO-TEST",
                "status": "released",
                "orderDate": "2026-10-01",
                "requestedDate": "2026-11-01",
                "totalAmount": {"amount": "10000.00", "currency": "CNY"},
                "customerId": "CUS-TEST",
                "salesRepId": "EMP-TEST",
                "createdAt": "2026-10-01T00:00:00Z",
                "updatedAt": "2026-10-02T00:00:00Z",
            },
            principal,
            idempotency_key="fr-order",
        )
        objects.create_object(
            project_id,
            "ProductionOrder",
            {
                "productionOrderId": "PRO-TEST",
                "orderNumber": "PRO-TEST",
                "status": "released",
                "plannedStart": "2026-10-05T00:00:00Z",
                "plannedEnd": "2026-10-25T00:00:00Z",
                "plannedQuantity": 100,
                "completedQuantity": 20,
                "productId": "PROD-TEST",
                "salesOrderId": "SO-TEST",
                "createdAt": "2026-10-01T00:00:00Z",
                "updatedAt": "2026-10-02T00:00:00Z",
            },
            principal,
            idempotency_key="fr-production",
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


def test_investigation_joins_order_and_fulfillment_query(context: Context) -> None:
    with _session() as session:
        result = FulfillmentRiskService(session).investigate(
            context.project_id, "SO-TEST", context.principal
        )
        assert result["salesOrder"]["primaryKey"] == "SO-TEST"
        assert result["customer"]["primaryKey"] == "CUS-TEST"
        assert result["productionOrders"][0]["primaryKey"] == "PRO-TEST"
        assert result["fulfillment"] is not None
        steps = {item["step"]: item["done"] for item in result["checklist"]}
        assert steps["evidence"] is True
        assert steps["detect"] is False


def test_detect_expedite_promise_and_close(context: Context) -> None:
    with _session() as session:
        service = FulfillmentRiskService(session)
        actions = ActionService(session)
        detected = actions.execute(
            context.project_id,
            "DetectFulfillmentRisk",
            {
                "salesOrder": {"objectType": "SalesOrder", "primaryKey": "SO-TEST"},
                "customerId": "CUS-TEST",
                "promisedDate": "2026-11-01",
                "projectedDate": "2026-11-20",
                "delayDays": 19,
                "riskLevel": "high",
                "riskScore": 0.72,
                "rootCause": "生产延迟",
                "ownerId": "EMP-TEST",
                "impactAmount": {"amount": "10000.00", "currency": "CNY"},
            },
            context.principal,
            idempotency_key="fr-detect",
        )
        assert detected.status == "succeeded"
        risk = service.investigate(context.project_id, "SO-TEST", context.principal)["risk"]
        assert risk is not None

        expedited = actions.execute(
            context.project_id,
            "ExpediteProductionOrder",
            {
                "productionOrder": {
                    "objectType": "ProductionOrder",
                    "primaryKey": "PRO-TEST",
                },
                "riskId": risk["primaryKey"],
                "newEnd": "2026-11-05T00:00:00Z",
                "reason": "客户违约风险，申请加急",
            },
            context.principal,
            idempotency_key="fr-expedite",
        )
        assert expedited.status == "pending_approval"

        approver = Principal(
            subject="fulfillment-approver",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.ADMIN}),
            tenant_id=context.tenant_id,
        )
        approved = actions.approve_execution(
            context.project_id, expedited.id, approver, comment="批准加急"
        )
        assert approved.status == "succeeded"

        promised = actions.execute(
            context.project_id,
            "ConfirmPromiseToCustomer",
            {
                "risk": {"objectType": "FulfillmentRisk", "primaryKey": risk["primaryKey"]},
                "newPromiseDate": "2026-11-10",
                "message": "生产已加急，新承诺日期 2026-11-10",
            },
            context.principal,
            idempotency_key="fr-promise",
        )
        assert promised.status == "succeeded"

        closed = actions.execute(
            context.project_id,
            "CloseFulfillmentRisk",
            {
                "risk": {"objectType": "FulfillmentRisk", "primaryKey": risk["primaryKey"]},
                "rootCause": "生产延迟",
                "responseNotes": "已加急并确认新承诺日期",
            },
            context.principal,
            idempotency_key="fr-close",
        )
        assert closed.status == "succeeded"

        final = service.investigate(context.project_id, "SO-TEST", context.principal)
        assert final["closurePct"] == 100
        assert final["risk"]["data"]["status"] == "closed"
