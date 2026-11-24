"""PostgreSQL tests for SCIM token management and user provisioning."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, Tenant
from odp_db.scim_service import ScimError, ScimService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL")
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@pytest.fixture()
def context() -> Iterator[tuple[uuid.UUID, Principal]]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("scim_tokens"):
            pytest.skip("SCIM migrations are not applied")
    tenant_id = uuid7()
    with Session(_engine, expire_on_commit=False) as session:
        session.add(Tenant(id=tenant_id, slug=f"scim-{tenant_id.hex[:10]}", name="SCIM Test"))
        session.commit()
    principal = Principal(
        subject="scim-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    try:
        yield tenant_id, principal
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})


def test_scim_token_and_user_lifecycle(context: tuple[uuid.UUID, Principal]) -> None:
    tenant_id, principal = context
    assert _engine is not None
    with Session(_engine, expire_on_commit=False) as session:
        service = ScimService(session)
        token_view, raw = service.create_token(tenant_id, "IdP", principal)
        assert raw.startswith("scim_")
        assert service.resolve_token(raw) == tenant_id

        user_view = service.upsert_user(
            tenant_id,
            {"userName": "fde-user@example.com", "displayName": "FDE User", "userType": "operator"},
        )
        assert user_view.role == "operator"
        assert user_view.active is True

        users, total = service.list_users(tenant_id, user_name="fde-user@example.com")
        assert total == 1
        assert users[0].id == user_view.id

        patched = service.patch_user(tenant_id, user_view.id, {"active": False})
        assert patched.active is False
        again = service.get_user(tenant_id, user_view.id)
        assert again.active is False

        service.deactivate_user(tenant_id, user_view.id)
        service.revoke_token(tenant_id, token_view.id, principal)
        with pytest.raises(ScimError):
            service.resolve_token(raw)

        events = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.event_type.like("scim.%"),
                )
            )
        )
        assert {event.event_type for event in events} >= {
            "scim.token_created",
            "scim.user.created",
            "scim.user.updated",
            "scim.user.deactivated",
            "scim.token_revoked",
        }
