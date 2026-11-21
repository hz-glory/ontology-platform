"""Object list CSV export on real PostgreSQL (P0-6).

Covers filter/column alignment with the Web list, search and sort reuse,
unknown-column validation, and chunked streaming for large exports.
"""

from __future__ import annotations

import csv
import io
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.object_service import InvalidObjectQuery, ObjectFilter, ObjectService, ObjectSort
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL object export tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        if not inspect(connection).has_table("objects"):
            pytest.skip("object migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    with _engine_or_skip().begin() as connection:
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


def _order(
    primary_key: str,
    number: str,
    *,
    status: str = "draft",
    supplier_id: str = "SUP-A",
) -> dict[str, Any]:
    return {
        "orderId": primary_key,
        "orderNumber": number,
        "status": status,
        "totalAmount": {"amount": "120.00", "currency": "CNY"},
        "createdAt": "2026-10-28T10:00:00Z",
        "supplierId": supplier_id,
    }


@pytest.fixture()
def project_context(request: pytest.FixtureRequest) -> Iterator[ProjectContext]:
    _require_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"p06-export-{tenant_id.hex[:12]}",
                name="P0-6 Export Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"p06-export-{project_id.hex[:12]}",
                name="P0-6 Export Project",
            )
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="p06-export-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        ontology = OntologyService(session)
        installed = ontology.install_template(project_id, "retail-supply-chain", principal)
        ontology.publish(project_id, installed.draft.revision, principal)

    with _session() as session:
        objects = ObjectService(session)
        for index, order in enumerate(
            [
                _order("O-1", "ORD-1", supplier_id="SUP-A"),
                _order("O-2", "ORD-2", supplier_id="SUP-B", status="submitted"),
                _order("O-3", "NEEDLE-3", supplier_id="SUP-C", status="submitted"),
            ],
            start=1,
        ):
            objects.create_object(
                project_id,
                "Order",
                order,
                principal,
                idempotency_key=f"p06-export-{index}",
            )

    return ProjectContext(tenant_id=tenant_id, project_id=project_id, principal=principal)


def _csv_rows(chunks: Iterator[str]) -> list[list[str]]:
    return list(csv.reader(io.StringIO("".join(chunks))))


def test_export_matches_active_filter_and_columns(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        rows = _csv_rows(
            service.iter_export(
                project_context.project_id,
                "Order",
                project_context.principal,
                filters=(ObjectFilter("status", "eq", "submitted"),),
                sorts=(ObjectSort("orderNumber", "asc"),),
                columns=("status", "supplierId"),
            )
        )

    assert rows[0] == ["primaryKey", "title", "status", "supplierId", "updatedAt"]
    assert [row[0] for row in rows[1:]] == ["O-3", "O-2"]
    assert rows[1][1:4] == ["NEEDLE-3", "submitted", "SUP-C"]
    assert rows[2][1:4] == ["ORD-2", "submitted", "SUP-B"]


def test_export_reuses_search_and_sort(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        rows = _csv_rows(
            service.iter_export(
                project_context.project_id,
                "Order",
                project_context.principal,
                query="NEEDLE",
                columns=("status",),
            )
        )

    assert rows[0] == ["primaryKey", "title", "status", "updatedAt"]
    assert [row[0] for row in rows[1:]] == ["O-3"]


def test_export_rejects_unknown_column(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ObjectService(session)
        with pytest.raises(InvalidObjectQuery) as excinfo:
            service.iter_export(
                project_context.project_id,
                "Order",
                project_context.principal,
                columns=("notAProperty",),
            )

    assert excinfo.value.code == "INVALID_FILTER"
    assert excinfo.value.details == [{"field": "notAProperty"}]


def test_export_streams_large_result_in_chunks(project_context: ProjectContext) -> None:
    with _session() as session:
        session.add_all(
            [
                ObjectRecord(
                    tenant_id=project_context.tenant_id,
                    project_id=project_context.project_id,
                    object_type="Order",
                    primary_key=f"BULK-{index:04d}",
                    title=f"BULK-{index:04d}",
                    data={
                        "orderId": f"BULK-{index:04d}",
                        "orderNumber": f"{index:04d}-" + ("x" * 400),
                        "status": "draft",
                    },
                    revision=1,
                )
                for index in range(250)
            ]
        )
        session.commit()

    with _session() as session:
        service = ObjectService(session)
        chunks = list(
            service.iter_export(
                project_context.project_id,
                "Order",
                project_context.principal,
                columns=("orderNumber",),
            )
        )

    assert len(chunks) > 1
    body = "".join(chunks)
    assert body.count("\n") == 254  # header + 250 bulk rows + 3 seeded orders
