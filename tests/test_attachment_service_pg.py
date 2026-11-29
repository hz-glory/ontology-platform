"""PostgreSQL acceptance for object attachments."""

from __future__ import annotations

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
from odp_db.attachment_service import AttachmentService
from odp_db.models import AuditEvent, ObjectAttachment, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL attachment tests",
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
        subject="attachment-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"att-{tenant_id.hex[:10]}", name="Attachment Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"att-{project_id.hex[:10]}",
                name="Attachment Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)
        ObjectService(session).create_object(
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
            idempotency_key="att-order",
        )
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id})
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_upload_list_download_delete(context: Context) -> None:
    with _session() as session:
        service = AttachmentService(session)
        created = service.upload(
            context.project_id, "Order", "O-1", "evidence.txt", "text/plain", b"hello", context.principal
        )
        attachment_id = uuid.UUID(created["id"])
        assert created["sha256"]

        listed = service.list(context.project_id, "Order", "O-1", context.principal)
        assert [item["id"] for item in listed] == [created["id"]]

        row, path = service.download(context.project_id, attachment_id, context.principal)
        assert path.read_bytes() == b"hello"

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type == "attachment.uploaded",
            )
        )
        assert audit is not None

        service.delete(context.project_id, attachment_id, context.principal)
        assert not path.exists()
        assert session.scalar(
            select(ObjectAttachment).where(ObjectAttachment.id == attachment_id)
        ) is None
