"""PostgreSQL tests for read-only object history snapshots (D8)."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.object_history_service import ObjectHistoryError, ObjectHistoryService
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run object history PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _refund(reason: str) -> dict[str, object]:
    return {
        "refundId": "RF-HIST-1",
        "refundNumber": "REF-HIST-1",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": reason,
        "requestedAt": "2026-12-16T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="history-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        from odp_db.models import Project, Tenant

        session.add(Tenant(id=tenant_id, slug=f"hist-{tenant_id.hex[:12]}", name="History Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"hist-{project_id.hex[:12]}",
                name="History Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
        objects = ObjectService(session)
        objects.create_object(
            project_id, "Refund", _refund("first"), principal, idempotency_key="history-create"
        )
        current = objects.get_object(project_id, "Refund", "RF-HIST-1", principal)
        objects.update_object(
            project_id,
            "Refund",
            "RF-HIST-1",
            {"reason": "second"},
            current.revision,
            principal,
            idempotency_key="history-update-1",
        )
        current = objects.get_object(project_id, "Refund", "RF-HIST-1", principal)
        objects.update_object(
            project_id,
            "Refund",
            "RF-HIST-1",
            {"reason": "third"},
            current.revision,
            principal,
            idempotency_key="history-update-2",
        )
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' = :pid"),
                {"pid": str(project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_snapshot_timeline_diff_and_export(context: Context) -> None:
    with _session() as session:
        service = ObjectHistoryService(session)
        total, items = service.list_snapshots(
            context.project_id, "Refund", "RF-HIST-1", context.principal
        )
        assert total == 3
        assert [item.revision for item in items] == [1, 2, 3]
        assert items[0].data["reason"] == "first"

        at_revision = service.snapshot_at(
            context.project_id,
            "Refund",
            "RF-HIST-1",
            context.principal,
            revision=1,
        )
        assert at_revision["snapshot"]["data"]["reason"] == "first"
        assert any(change["path"] == "reason" for change in at_revision["changes"])

        at_time = service.snapshot_at(
            context.project_id,
            "Refund",
            "RF-HIST-1",
            context.principal,
            at=items[0].created_at + (items[1].created_at - items[0].created_at) / 2,
        )
        assert at_time["snapshot"]["revision"] == 1

        exported = json.loads(
            service.export(
                context.project_id, "Refund", "RF-HIST-1", context.principal, format="json"
            )
        )
        assert [item["revision"] for item in exported] == [1, 2, 3]
        csv_text = service.export(
            context.project_id, "Refund", "RF-HIST-1", context.principal, format="csv"
        )
        assert csv_text.startswith("revision,eventType,actorType,createdAt,data")

        with pytest.raises(ObjectHistoryError):
            service.snapshot_at(
                context.project_id, "Refund", "RF-HIST-1", context.principal
            )
