"""PostgreSQL acceptance for event timelines (R4-5b)."""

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
from odp_db.event_service import EventService
from odp_db.models import ObjectLink, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL event tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    tenant_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="event-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"event-{tenant_id.hex[:10]}", name="Event Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"event-{project_id.hex[:10]}",
                name="Event Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)

        objects = ObjectService(session)
        order = objects.create_object(
            project_id,
            "Order",
            {
                "orderId": "O-1",
                "orderNumber": "ORD-1",
                "status": "draft",
                "totalAmount": {"amount": "1.00", "currency": "CNY"},
                "createdAt": "2026-01-01T00:00:00Z",
            },
            principal,
            idempotency_key="event-order",
        )
        refund = objects.create_object(
            project_id,
            "Refund",
            {
                "refundId": "R-1",
                "refundNumber": "REF-1",
                "amount": {"amount": "1.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged",
                "requestedAt": "2026-01-03T00:00:00Z",
                "orderId": "O-1",
            },
            principal,
            idempotency_key="event-refund",
        )
        session.add(
            ObjectLink(
                tenant_id=tenant_id,
                project_id=project_id,
                link_type="OrderRefund",
                from_object_id=order.id,
                to_object_id=refund.id,
            )
        )
        session.commit()
    try:
        yield Context(project_id, tenant_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_timeline_returns_linked_timestamped_objects(context: Context) -> None:
    with _session() as session:
        result = EventService(session).timeline(
            context.project_id, "Order", "O-1", context.principal
        )
    assert len(result["events"]) == 1
    event = result["events"][0]
    assert event["primaryKey"] == "R-1"
    assert event["direction"] == "outgoing"
    assert event["linkType"] == "OrderRefund"
