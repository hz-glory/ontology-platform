"""PostgreSQL tests for tenant custom domains and absolute links."""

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
from odp_db.models import Project, Tenant
from odp_db.notification_service import _project_link
from odp_db.tenant_domain_service import TenantDomainError, TenantDomainService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run tenant domain PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="domain-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"domain-{tenant_id.hex[:12]}", name="Domain Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug="demo",
                name="Demo",
            )
        )
        session.commit()
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_register_verify_and_absolute_link(context: Context) -> None:
    with _session() as session:
        service = TenantDomainService(session)
        with pytest.raises(TenantDomainError):
            service.add_domain(context.tenant_id, "https://evil.example/path", context.principal)
        domain = service.add_domain(context.tenant_id, "ODP.Example.COM.", context.principal)
        assert domain["domain"] == "odp.example.com"
        assert domain["status"] == "pending" and len(domain["verificationToken"]) == 32

        project = session.get(Project, context.project_id)
        assert project is not None
        assert _project_link(session, project, "ontology/actions/approvals").startswith("/w/")

        with pytest.raises(TenantDomainError):
            service.verify_domain(
                context.tenant_id, uuid.UUID(domain["id"]), "0" * 32, context.principal
            )
        verified = service.verify_domain(
            context.tenant_id, uuid.UUID(domain["id"]), domain["verificationToken"], context.principal
        )
        assert verified["status"] == "verified" and verified["verificationToken"] is None
        assert verified["verifiedAt"]

        session.expire_all()
        project = session.get(Project, context.project_id)
        assert project is not None
        assert _project_link(session, project, "ontology/actions/approvals").startswith(
            "https://odp.example.com/w/"
        )
