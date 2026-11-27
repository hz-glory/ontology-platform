"""PostgreSQL acceptance for time-series queries (R4-5a)."""

from __future__ import annotations

import copy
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
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.timeseries_service import TimeSeriesService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL time-series tests",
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
        subject="ts-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"ts-{tenant_id.hex[:10]}", name="TS Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"ts-{project_id.hex[:10]}",
                name="TS Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
        order["properties"].append(
            {
                "apiName": "throughput",
                "displayName": "产量时序",
                "dataType": {"type": "timeseries", "itemType": {"type": "double"}},
            }
        )
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)

        ObjectService(session).create_object(
            project_id,
            "Order",
            {
                "orderId": "O-TS",
                "orderNumber": "ORD-TS",
                "status": "draft",
                "totalAmount": {"amount": "1.00", "currency": "CNY"},
                "createdAt": "2026-01-01T00:00:00Z",
                "throughput": [
                    {"at": "2026-01-01T00:00:00Z", "value": 10},
                    {"at": "2026-01-03T00:00:00Z", "value": 30},
                ],
            },
            principal,
            idempotency_key="ts-order",
        )
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_time_range_points(context: Context) -> None:
    with _session() as session:
        service = TimeSeriesService(session)
        all_points = service.points(
            context.project_id, "Order", "O-TS", "throughput", context.principal
        )
        assert all_points["count"] == 2
        assert [point["value"] for point in all_points["points"]] == [10, 30]

        filtered = service.points(
            context.project_id,
            "Order",
            "O-TS",
            "throughput",
            context.principal,
            from_at="2026-01-02T00:00:00Z",
        )
        assert filtered["count"] == 1
        assert filtered["points"][0]["value"] == 30
