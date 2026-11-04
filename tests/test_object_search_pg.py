"""D5-T5 object free-text search tests (PostgreSQL)."""

from __future__ import annotations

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
from odp_db.object_service import ObjectService, ObjectSort
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL search tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    other_project_id: uuid.UUID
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
    supplier_id: str = "SUP-A",
    status: str = "draft",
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
    other_project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"d5-search-{tenant_id.hex[:12]}",
                name="D5 Search Tenant",
            )
        )
        session.flush()
        session.add_all(
            [
                Project(
                    id=project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-search-{project_id.hex[:12]}",
                    name="D5 Search Project",
                ),
                Project(
                    id=other_project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-search-{other_project_id.hex[:12]}",
                    name="D5 Search Other Project",
                ),
            ]
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-search-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)

    with _session() as session:
        objects = ObjectService(session)
        for index, order in enumerate(
            [
                _order("O-1", "NEEDLE", supplier_id="SUP-A"),
                _order("O-2", "NEEDLE-2", supplier_id="SUP-B"),
                _order("O-3", "ORD-3", supplier_id="NEEDLE"),
                _order("O-4", "ORD-4", supplier_id="SUP-OTHER", status="submitted"),
                _order("O-5", "50% OFF", supplier_id="SUP-E"),
            ],
            start=1,
        ):
            objects.create_object(
                project_id,
                "Order",
                order,
                principal,
                idempotency_key=f"d5-search-{index}",
            )
        objects.create_object(
            project_id,
            "Supplier",
            {
                "supplierId": "SUP-NUMERIC",
                "name": "Supplier A",
                "status": "active",
                "riskTier": "low",
                "leadTimeDays": 4242,
            },
            principal,
            idempotency_key="d5-search-supplier",
        )

    # A matching object in another project must never appear in search results.
    with _session() as session:
        session.add(
            ObjectRecord(
                tenant_id=tenant_id,
                project_id=other_project_id,
                object_type="Order",
                primary_key="O-OTHER",
                title="NEEDLE OTHER",
                data=_order("O-OTHER", "NEEDLE OTHER", supplier_id="NEEDLE"),
                revision=1,
            )
        )
        session.commit()

    yield ProjectContext(
        tenant_id=tenant_id,
        project_id=project_id,
        other_project_id=other_project_id,
        principal=principal,
    )


def _search(
    context: ProjectContext,
    query: str,
    *,
    object_type: str = "Order",
    sorts: tuple[ObjectSort, ...] = (),
):
    with _session() as session:
        return ObjectService(session).list_objects(
            context.project_id,
            object_type,
            context.principal,
            query=query,
            sorts=sorts,
        )


def test_search_matches_text_properties_not_only_title_or_primary_key(
    project_context: ProjectContext,
) -> None:
    result = _search(project_context, "SUP-A")

    assert [item.primary_key for item in result.items] == ["O-1"]
    assert result.total == 1


def test_search_is_case_insensitive_and_matches_enum_values(
    project_context: ProjectContext,
) -> None:
    assert _search(project_context, "supplier").total == 0
    assert _search(project_context, "sup-a").total == 1
    assert [item.primary_key for item in _search(project_context, "SUBMITTED").items] == [
        "O-4"
    ]


def test_relevance_ranks_exact_then_prefix_then_property_matches(
    project_context: ProjectContext,
) -> None:
    result = _search(project_context, "NEEDLE")

    assert [item.primary_key for item in result.items] == ["O-1", "O-2", "O-3"]


def test_explicit_sort_overrides_relevance(project_context: ProjectContext) -> None:
    result = _search(
        project_context,
        "NEEDLE",
        sorts=(ObjectSort("orderNumber", "desc"),),
    )

    assert [item.primary_key for item in result.items] == ["O-3", "O-2", "O-1"]


def test_numeric_properties_are_not_searched(project_context: ProjectContext) -> None:
    result = _search(project_context, "4242", object_type="Supplier")

    assert result.total == 0


def test_like_wildcards_are_escaped(project_context: ProjectContext) -> None:
    assert [item.primary_key for item in _search(project_context, "50%").items] == ["O-5"]
    assert [item.primary_key for item in _search(project_context, "%").items] == ["O-5"]
    assert [item.primary_key for item in _search(project_context, "_").items] == []


def test_archived_objects_do_not_match(project_context: ProjectContext) -> None:
    with _session() as session:
        ObjectService(session).archive_object(
            project_context.project_id,
            "Order",
            "O-1",
            1,
            project_context.principal,
            idempotency_key="d5-search-archive",
        )

    result = _search(project_context, "NEEDLE")

    assert [item.primary_key for item in result.items] == ["O-2", "O-3"]


def test_search_is_isolated_between_projects(project_context: ProjectContext) -> None:
    result = _search(project_context, "NEEDLE OTHER")

    assert result.total == 0


def test_blank_query_keeps_default_listing(project_context: ProjectContext) -> None:
    result = _search(project_context, "   ")

    assert result.total == 5
