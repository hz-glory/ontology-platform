"""PostgreSQL tests for tenant usage metering and quota enforcement."""

from __future__ import annotations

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
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.usage_service import UsageError, UsageQuotaExceeded, UsageService, current_period

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run usage PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _refund(key: str) -> dict[str, object]:
    return {
        "refundId": key,
        "refundNumber": f"REF-{key}",
        "amount": {"amount": "1.00", "currency": "CNY"},
        "status": "pending",
        "reason": "usage test",
        "requestedAt": "2026-12-17T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="usage-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        from odp_db.models import Project, Tenant

        session.add(Tenant(id=tenant_id, slug=f"usage-{tenant_id.hex[:12]}", name="Usage Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"usage-{project_id.hex[:12]}",
                name="Usage Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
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


def test_period_and_quota_validation(context: Context) -> None:
    assert current_period().count("-") == 1
    with _session() as session:
        service = UsageService(session)
        assert service.get_quota_view(context.tenant_id, context.principal)["limits"] == {}
        with pytest.raises(UsageError):
            service.set_quota(context.tenant_id, {"unknown": 1}, context.principal)
        with pytest.raises(UsageError):
            service.set_quota(context.tenant_id, {"object_writes": -1}, context.principal)
        quota = service.set_quota(
            context.tenant_id, {"object_writes": 2}, context.principal
        )
        assert quota["limits"] == {"object_writes": 2}


def test_meter_enforces_quota_and_reports(context: Context) -> None:
    with _session() as session:
        UsageService(session).set_quota(
            context.tenant_id,
            {"object_writes": 2, "semantic_searches": 1},
            context.principal,
        )
    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            context.project_id, "Refund", _refund("RF-U1"), context.principal,
            idempotency_key="usage-1",
        )
        objects.create_object(
            context.project_id, "Refund", _refund("RF-U2"), context.principal,
            idempotency_key="usage-2",
        )
        with pytest.raises(UsageQuotaExceeded):
            objects.create_object(
                context.project_id, "Refund", _refund("RF-U3"), context.principal,
                idempotency_key="usage-3",
            )
    with _session() as session:
        report = UsageService(session).report(context.tenant_id, context.principal)
        writes = next(item for item in report["metrics"] if item["metric"] == "object_writes")
        assert writes["used"] == 2 and writes["limit"] == 2
        assert report["period"] == current_period()


def test_unconfigured_metrics_do_not_write_counters(context: Context) -> None:
    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            context.project_id, "Refund", _refund("RF-U0"), context.principal,
            idempotency_key="usage-0",
        )
        report = UsageService(session).report(context.tenant_id, context.principal)
        assert all(item["used"] == 0 for item in report["metrics"])
