"""PostgreSQL acceptance for general action reverts."""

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

from odp_api.schemas import ActionExecutionResponse
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import ActionService
from odp_db.models import ActionExecution, AuditEvent, ObjectRecord, OutboxEvent, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.revert_service import (
    RevertRevisionConflict,
    RevertService,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL revert tests",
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
        inspector = inspect(connection)
        columns = {
            column["name"] for column in inspector.get_columns("action_executions")
        } if inspector.has_table("action_executions") else set()
        if "reverts_execution_id" not in columns:
            pytest.skip("revert migration is not applied to ODP_TEST_DATABASE_URL")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="revert-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    shipment = {
        "shipmentId": "SH-1",
        "trackingNumber": "TRACK-1",
        "status": "planned",
        "estimatedArrival": "2026-11-01",
        "supplierId": "SUP-1",
        "orderId": "O-1",
    }
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"rv-{tenant_id.hex[:10]}", name="Revert Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"rv-{project_id.hex[:10]}",
                name="Revert Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "retail-supply-chain", principal)
        ontology.publish(project_id, installed.draft.revision, principal)
        ObjectService(session).create_object(
            project_id, "Shipment", shipment, principal, idempotency_key="rv-shipment"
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


def _parameters() -> dict[str, Any]:
    return {
        "shipment": {"objectType": "Shipment", "primaryKey": "SH-1"},
        "status": "in_transit",
        "note": "moving",
    }


def _status(context: Context) -> str:
    with _session() as session:
        record = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == context.project_id,
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert record is not None
        return str(record.data["status"])


def test_revert_restores_before_state_and_records_execution(context: Context) -> None:
    with _session() as session:
        original = ActionService(session).execute(
            context.project_id,
            "UpdateShipmentStatus",
            _parameters(),
            context.principal,
            idempotency_key="rv-execute",
        )
    assert _status(context) == "in_transit"

    with _session() as session:
        service = RevertService(session)
        plan = service.build_plan(context.project_id, original.id, context.principal)
        assert plan["canRevert"]
        assert len(plan["objects"]) == 1
        assert plan["objects"][0]["action"] == "update"

        result = service.revert(
            context.project_id,
            original.id,
            context.principal,
            idempotency_key="rv-revert",
            reason="mistake",
        )
        assert result["status"] == "succeeded"
        assert result["revertsExecutionId"] == str(original.id)
        withdrawals = session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.project_id == context.project_id,
                OutboxEvent.topic == "retail.shipment.status_changed.withdraw",
            )
        ).all()
        assert len(withdrawals) >= 1
        assert withdrawals[0].payload["op"] == "withdraw"
        assert withdrawals[0].payload["originalEventId"] == original.result["sideEffects"][0]["outboxEventId"]
        # The service view must satisfy the real API response model.
        ActionExecutionResponse(**result)

    assert _status(context) == "planned"

    with _session() as session:
        revert = session.scalar(
            select(ActionExecution).where(
                ActionExecution.project_id == context.project_id,
                ActionExecution.action_type == "system:revert",
            )
        )
        assert revert is not None
        assert revert.reverts_execution_id == original.id
        assert revert.input["reason"] == "mistake"
        events = session.scalars(
            select(AuditEvent).where(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type.in_(("object.reverted", "action.reverted")),
            )
        ).all()
        types = {event.event_type for event in events}
        assert {"object.reverted", "action.reverted"} <= types

        view = ActionService(session).get_execution(
            context.project_id, original.id, context.principal
        )
        assert str(view.reverted_by_execution_id) == str(revert.id)


def test_revert_is_idempotent(context: Context) -> None:
    with _session() as session:
        original = ActionService(session).execute(
            context.project_id,
            "UpdateShipmentStatus",
            _parameters(),
            context.principal,
            idempotency_key="rv-execute-2",
        )
    with _session() as session:
        service = RevertService(session)
        first = service.revert(
            context.project_id,
            original.id,
            context.principal,
            idempotency_key="rv-revert-2",
        )
        second = service.revert(
            context.project_id,
            original.id,
            context.principal,
            idempotency_key="rv-revert-2",
        )
    assert first["id"] == second["id"]
    assert _status(context) == "planned"


def test_revert_rejects_stale_records_unless_forced(context: Context) -> None:
    with _session() as session:
        original = ActionService(session).execute(
            context.project_id,
            "UpdateShipmentStatus",
            _parameters(),
            context.principal,
            idempotency_key="rv-execute-3",
        )
        objects = ObjectService(session)
        current = objects.get_object(context.project_id, "Shipment", "SH-1", context.principal)
        objects.update_object(
            context.project_id,
            "Shipment",
            "SH-1",
            {"trackingNumber": "TRACK-LATER"},
            current.revision,
            context.principal,
            idempotency_key="rv-later-edit",
        )

    with _session() as session:
        service = RevertService(session)
        plan = service.build_plan(context.project_id, original.id, context.principal)
        assert not plan["canRevert"]
        assert plan["conflicts"]
        with pytest.raises(RevertRevisionConflict):
            service.revert(
                context.project_id,
                original.id,
                context.principal,
                idempotency_key="rv-revert-3",
            )

        forced = service.revert(
            context.project_id,
            original.id,
            context.principal,
            idempotency_key="rv-revert-3-force",
            force=True,
        )
    assert forced["status"] == "succeeded"
    assert _status(context) == "planned"
