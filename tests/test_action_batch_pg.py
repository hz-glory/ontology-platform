"""PostgreSQL tests for batch action execution (PRD §2.2 P1)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role
from odp_core.ids import uuid7
from odp_core.ontology import load_document
from odp_db.action_service import ActionService
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the batch action PostgreSQL tests",
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _cleanup(tenant_id: uuid.UUID) -> None:
    assert _engine is not None
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})


@pytest.fixture()
def ctx() -> Iterator[tuple[uuid.UUID, uuid.UUID, Principal]]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("object_types_index"):
            pytest.skip("ontology migrations are not applied to ODP_TEST_DATABASE_URL")
    tenant_id, project_id = uuid7(), uuid7()
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"batch-{tenant_id.hex[:10]}", name="Batch Test"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"batch-{project_id.hex[:10]}",
                name="Batch Project",
            )
        )
        session.commit()
    principal = Principal(
        subject="batch-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield tenant_id, project_id, principal
    finally:
        _cleanup(tenant_id)


def _shipment(primary_key: str) -> dict[str, Any]:
    return {
        "shipmentId": primary_key,
        "trackingNumber": f"TRK-{primary_key}",
        "status": "planned",
        "orderId": "O-BATCH",
    }


def _seed_shipments(project_id: uuid.UUID, principal: Principal, *keys: str) -> None:
    with _session() as session:
        service = ObjectService(session)
        for key in keys:
            service.create_object(
                project_id,
                "Shipment",
                _shipment(key),
                principal,
                idempotency_key=f"shipment-{key}",
            )


def test_batch_executes_all_objects_and_is_idempotent(
    ctx: tuple[uuid.UUID, uuid.UUID, Principal],
) -> None:
    _tenant, project_id, principal = ctx
    _seed_shipments(project_id, principal, "SH-1", "SH-2")
    with _session() as session:
        result = ActionService(session).execute_batch(
            project_id,
            "UpdateShipmentStatus",
            ["SH-1", "SH-2"],
            {"status": "in_transit"},
            principal,
            idempotency_key="batch-transit-1",
        )
        session.commit()
        payload = result.to_dict()

    assert (payload["total"], payload["succeeded"], payload["failed"]) == (2, 2, 0)
    assert {item["status"] for item in payload["executions"]} == {"succeeded"}
    assert {item["target"]["primaryKey"] for item in payload["executions"]} == {"SH-1", "SH-2"}

    with _session() as session:
        objects = ObjectService(session).list_objects(project_id, "Shipment", principal, limit=10)
        assert all(item.data["status"] == "in_transit" for item in objects.items)

        repeated = ActionService(session).execute_batch(
            project_id,
            "UpdateShipmentStatus",
            ["SH-1", "SH-2"],
            {"status": "in_transit"},
            principal,
            idempotency_key="batch-transit-1",
        )
        session.commit()
    assert {item.id for item in repeated.executions} == {
        uuid.UUID(item["id"]) for item in payload["executions"]
    }


def test_batch_reports_per_object_failure_and_continues(
    ctx: tuple[uuid.UUID, uuid.UUID, Principal],
) -> None:
    _tenant, project_id, principal = ctx
    _seed_shipments(project_id, principal, "SH-3")
    with _session() as session:
        result = ActionService(session).execute_batch(
            project_id,
            "UpdateShipmentStatus",
            ["SH-3", "MISSING"],
            {"status": "in_transit"},
            principal,
            idempotency_key="batch-partial-1",
        )
        session.commit()
        payload = result.to_dict()

    assert (payload["total"], payload["succeeded"], payload["failed"]) == (2, 1, 1)
    assert payload["failures"][0]["primaryKey"] == "MISSING"
    assert payload["failures"][0]["code"]

    # A failed row can succeed later with a fresh key once it exists.
    with _session() as session:
        ObjectService(session).create_object(
            project_id,
            "Shipment",
            _shipment("MISSING"),
            principal,
            idempotency_key="shipment-MISSING",
        )
        retry = ActionService(session).execute_batch(
            project_id,
            "UpdateShipmentStatus",
            ["MISSING"],
            {"status": "in_transit"},
            principal,
            idempotency_key="batch-partial-2",
        )
        session.commit()
    assert retry.to_dict()["succeeded"] == 1


def test_batch_requires_targeted_action_and_operator_role(
    ctx: tuple[uuid.UUID, uuid.UUID, Principal],
) -> None:
    tenant_id, project_id, principal = ctx
    viewer = Principal(
        subject="batch-viewer",
        actor_type=ActorType.USER,
        roles=frozenset({Role.VIEWER}),
        tenant_id=tenant_id,
    )
    with _session() as session:
        with pytest.raises(AuthorizationError):
            ActionService(session).execute_batch(
                project_id,
                "UpdateShipmentStatus",
                ["SH-1"],
                {"status": "in_transit"},
                viewer,
                idempotency_key="batch-viewer-1",
            )
        # Empty batches are rejected before any object lookup.
        from odp_db.action_service import ActionValidationFailed

        with pytest.raises(ActionValidationFailed):
            ActionService(session).execute_batch(
                project_id,
                "UpdateShipmentStatus",
                [],
                {"status": "in_transit"},
                principal,
                idempotency_key="batch-empty-1",
            )
