"""End-to-end demo import acceptance tests (PostgreSQL)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_db.demo_manufacturing import generate_manufacturing_demo
from odp_db.demo_seed import (
    ManufacturingSeedResult,
    seed_manufacturing_demo,
    verify_trace,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the demo import suite",
)

_engine: Engine | None = (
    create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
)


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the demo import suite")
    return _engine


def _require_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        tables: set[str] = set(
            connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'"
                )
            ).scalars()
        )
    required = {
        "connections",
        "datasets",
        "dataset_columns",
        "object_mappings",
        "objects",
        "object_links",
        "sync_runs",
        "link_types_index",
    }
    if not required <= tables:
        pytest.skip("migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


@dataclass(frozen=True, slots=True)
class DemoContext:
    session_factory: sessionmaker[Session]
    data_dir: Path
    tenant_slug: str
    project_slug: str
    tenant_id: uuid.UUID
    first: ManufacturingSeedResult


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Iterator[DemoContext]:
    _require_tables()
    engine = _engine_or_skip()
    data_dir = tmp_path_factory.mktemp("demo-seed")
    generate_manufacturing_demo(data_dir)

    suffix = uuid.uuid4().hex[:10]
    tenant_slug = f"demo-seed-{suffix}"
    project_slug = f"demo-seed-{suffix}"
    tenant_id = uuid.uuid4()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )

    with session_factory() as session:
        first = seed_manufacturing_demo(
            session,
            data_dir=data_dir,
            tenant_slug=tenant_slug,
            tenant_name="Demo Seed Test",
            project_slug=project_slug,
            project_name="Demo Seed Test",
            max_rows=5,
        )
        tenant_id = session.execute(
            text("SELECT id FROM tenants WHERE slug = :slug"),
            {"slug": tenant_slug},
        ).scalar_one()

    try:
        yield DemoContext(
            session_factory=session_factory,
            data_dir=data_dir,
            tenant_slug=tenant_slug,
            project_slug=project_slug,
            tenant_id=tenant_id,
            first=first,
        )
    finally:
        _cleanup_tenant(tenant_id)


def _payload(result: ManufacturingSeedResult) -> dict[str, Any]:
    return result.to_dict()


def test_first_import_creates_and_links_objects(demo: DemoContext) -> None:
    result = demo.first
    payload = _payload(result)

    assert result.created_ontology is True
    assert payload["tenantSlug"] == demo.tenant_slug
    assert payload["projectSlug"] == demo.project_slug
    assert result.connections == 5
    assert result.datasets == 31
    assert result.mappings == 31
    assert result.synced == 31
    assert result.skipped_syncs == 0
    assert result.objects == 155
    assert result.links > 0
    assert result.discarded_events > 0
    assert payload["discardedEvents"] == result.discarded_events

    with demo.session_factory() as session:
        pending_sync_events = session.execute(
            text(
                "SELECT count(*) FROM outbox_events o "
                "JOIN projects p ON p.id = o.project_id "
                "WHERE p.slug = :slug AND o.topic = 'object.synced' "
                "AND o.status = 'pending'"
            ),
            {"slug": demo.project_slug},
        ).scalar_one()
    assert pending_sync_events == 0

    assert result.trace == {
        "customerId": "CUS-00001",
        "salesOrderId": "SO-00001",
        "salesOrderLineId": "SOL-00001",
        "productionOrderId": "PRO-00001",
        "workOrderId": "WO-00001",
        "workCenterId": "WC-00001",
        "machineId": "MCH-00001",
        "productionReportId": "RPT-000001",
        "batchId": "BAT-00001",
        "qualityInspectionId": "QI-00001",
        "defectId": "DEF-00001",
        "employeeId": "EMP-00001",
        "employeeSkillId": "ESK-00001",
        "skillId": "SKL-01",
        "certificationId": "CERT-00001",
        "shiftId": "SHF-SH-A",
    }

    with demo.session_factory() as session:
        project_id: uuid.UUID = session.execute(
            text(
                "SELECT p.id FROM projects p JOIN tenants t ON t.id = p.tenant_id "
                "WHERE t.slug = :tenant_slug AND p.slug = :project_slug"
            ),
            {"tenant_slug": demo.tenant_slug, "project_slug": demo.project_slug},
        ).scalar_one()
        assert verify_trace(session, project_id) == result.trace

        run_statuses: set[str] = set(
            session.execute(
                text(
                    "SELECT status FROM sync_runs WHERE project_id = :project_id"
                ),
                {"project_id": project_id},
            ).scalars()
        )
        assert run_statuses == {"succeeded"}


def test_second_import_is_idempotent(demo: DemoContext) -> None:
    with demo.session_factory() as session:
        second = seed_manufacturing_demo(
            session,
            data_dir=demo.data_dir,
            tenant_slug=demo.tenant_slug,
            tenant_name="Demo Seed Test",
            project_slug=demo.project_slug,
            project_name="Demo Seed Test",
            max_rows=5,
            refresh_ontology=True,
        )

    assert second.created_ontology is False
    assert second.connections == 5
    assert second.datasets == 31
    assert second.mappings == 31
    assert second.synced == 0
    assert second.skipped_syncs == 31
    assert second.objects == demo.first.objects
    assert second.links == demo.first.links
    assert second.trace == demo.first.trace
