"""PostgreSQL tests for audit retention policies and guarded pruning (P1-9c)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ids import uuid7
from odp_db.audit_retention_service import (
    AuditRetentionService,
    InvalidRetentionPolicy,
    sweep_audit_retention,
)
from odp_db.models import AuditEvent, AuditRetentionPolicy, Tenant

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL audit retention tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def retention_context() -> Iterator[tuple[uuid.UUID, Principal]]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    principal = Principal(
        subject="retention-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"retention-{tenant_id.hex[:10]}", name="Retention Test")
        )
        for days_ago in (400, 30):
            session.add(
                AuditEvent(
                    id=uuid7(),
                    tenant_id=tenant_id,
                    actor_type=ActorType.DEVELOPMENT.value,
                    actor_id=uuid.uuid4(),
                    event_type="object.created",
                    resource_type="object",
                    resource_id=f"O-{days_ago}",
                    created_at=datetime.now(UTC) - timedelta(days=days_ago),
                )
            )
        session.commit()
    try:
        yield tenant_id, principal
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _count(session: Session, tenant_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.tenant_id == tenant_id)
        )
        or 0
    )


def test_default_policy_preview_and_dry_run(
    retention_context: tuple[uuid.UUID, Principal],
) -> None:
    tenant_id, principal = retention_context
    with _session() as session:
        service = AuditRetentionService(session)
        policy = service.get_policy(tenant_id)
        assert policy.retention_days == 365
        assert policy.legal_hold is False
        assert policy.configured is False

        preview = service.preview(tenant_id)
        assert preview["expiredEvents"] == 1

        result = service.prune(tenant_id, principal, dry_run=True)
        assert result["dryRun"] is True
        assert result["deleted"] == 0
        assert _count(session, tenant_id) == 2


def test_direct_delete_is_still_blocked(retention_context: tuple[uuid.UUID, Principal]) -> None:
    tenant_id, _ = retention_context
    with _session() as session:
        with pytest.raises(DBAPIError):
            session.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
        session.rollback()


def test_prune_requires_policy_and_legal_hold_blocks(
    retention_context: tuple[uuid.UUID, Principal],
) -> None:
    tenant_id, principal = retention_context
    with _session() as session:
        service = AuditRetentionService(session)
        with pytest.raises(InvalidRetentionPolicy):
            service.prune(tenant_id, principal)
        service.upsert_policy(tenant_id, 100, True, principal)

        blocked = service.prune(tenant_id, principal)
        assert blocked["skipped"] == "legal_hold"
        assert blocked["deleted"] == 0
        assert session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(AuditEvent.tenant_id == tenant_id, AuditEvent.resource_id == "O-400")
        ) == 1

        service.upsert_policy(tenant_id, 100, False, principal)
        result = service.prune(tenant_id, principal)
        assert result["deleted"] == 1
        events = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.tenant_id == tenant_id)
            .order_by(AuditEvent.created_at)
        ).all()
        assert all(event.resource_id != "O-400" for event in events)
        assert "object.created" in {event.event_type for event in events}
        assert "audit.retention_pruned" in {event.event_type for event in events}
        assert "audit.retention_policy_updated" in {event.event_type for event in events}


def test_worker_sweep_prunes_configured_tenants(
    retention_context: tuple[uuid.UUID, Principal],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert _engine is not None
    tenant_id, principal = retention_context
    monkeypatch.setattr(
        "odp_db.session.SessionLocal",
        lambda: Session(_engine, expire_on_commit=False),
    )
    with _session() as session:
        AuditRetentionService(session).upsert_policy(tenant_id, 100, False, principal)
    result = sweep_audit_retention()
    assert result["deleted"] >= 1
    with _session() as session:
        assert session.scalar(
            select(AuditRetentionPolicy.retention_days).where(
                AuditRetentionPolicy.tenant_id == tenant_id
            )
        ) == 100
