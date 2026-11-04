"""D5-T6 object facet acceptance tests (PostgreSQL)."""

from __future__ import annotations

import copy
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
from odp_db.object_service import (
    InvalidFacetQuery,
    InvalidObjectQuery,
    ObjectFilter,
    ObjectService,
)
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL facet tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

_EXTRA_PROPERTIES = [
    {
        "apiName": "leadTimeWeeks",
        "displayName": "Lead time (weeks)",
        "dataType": {"type": "double"},
        "derived": {
            "language": "cel",
            "expression": "double(leadTimeDays) / 7.0",
        },
    },
    {
        "apiName": "secretCode",
        "displayName": "Secret code",
        "dataType": {"type": "string"},
        "sensitive": True,
    },
    {
        "apiName": "segment",
        "displayName": "Segment",
        "dataType": {
            "type": "enum",
            "values": ["enterprise", "smb"],
        },
    },
]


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
                slug=f"d5-facet-{tenant_id.hex[:12]}",
                name="D5 Facet Tenant",
            )
        )
        session.flush()
        session.add_all(
            [
                Project(
                    id=project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-facet-{project_id.hex[:12]}",
                    name="D5 Facet Project",
                ),
                Project(
                    id=other_project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-facet-{other_project_id.hex[:12]}",
                    name="D5 Facet Other Project",
                ),
            ]
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-facet-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )

    with _session() as session:
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        supplier = next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Supplier"
        )
        supplier["properties"].extend(copy.deepcopy(_EXTRA_PROPERTIES))
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)

    with _session() as session:
        objects = ObjectService(session)
        for index, (status, risk_tier, lead_time, segment) in enumerate(
            [
                ("active", "low", 10, "enterprise"),
                ("active", "low", 20, "enterprise"),
                ("active", "medium", 30, "smb"),
                ("suspended", "medium", 40, "smb"),
                ("suspended", "high", 50, "enterprise"),
            ],
            start=1,
        ):
            objects.create_object(
                project_id,
                "Supplier",
                {
                    "supplierId": f"SUP-{index}",
                    "name": f"Supplier {index}",
                    "status": status,
                    "riskTier": risk_tier,
                    "leadTimeDays": lead_time,
                    "segment": segment,
                },
                principal,
                idempotency_key=f"d5-facet-{index}",
            )
        # A supplier without a segment proves null buckets are omitted.
        objects.create_object(
            project_id,
            "Supplier",
            {
                "supplierId": "SUP-NULL",
                "name": "Supplier Null",
                "status": "active",
                "riskTier": "low",
                "leadTimeDays": 60,
            },
            principal,
            idempotency_key="d5-facet-null",
        )

    with _session() as session:
        session.add(
            ObjectRecord(
                tenant_id=tenant_id,
                project_id=other_project_id,
                object_type="Supplier",
                primary_key="SUP-OTHER",
                title="Supplier Other",
                data={
                    "supplierId": "SUP-OTHER",
                    "name": "Supplier Other",
                    "status": "active",
                    "riskTier": "low",
                    "leadTimeDays": 999,
                },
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


def _facets(
    context: ProjectContext,
    *,
    facets: tuple[str, ...],
    filters: tuple[ObjectFilter, ...] = (),
    query: str | None = None,
    limit: int = 10,
    object_type: str = "Supplier",
) -> Any:
    with _session() as session:
        return ObjectService(session).facet_objects(
            context.project_id,
            object_type,
            context.principal,
            query=query,
            filters=filters,
            facets=facets,
            limit=limit,
        )


def test_facet_counts_exclude_other_projects_and_nulls(
    project_context: ProjectContext,
) -> None:
    result = _facets(project_context, facets=("status", "riskTier", "segment"))

    assert result.total == 6
    assert result.limit == 10
    assert [facet.to_dict() for facet in result.facets] == [
        {
            "property": "status",
            "values": [
                {"value": "active", "count": 4},
                {"value": "suspended", "count": 2},
            ],
        },
        {
            "property": "riskTier",
            "values": [
                {"value": "low", "count": 3},
                {"value": "medium", "count": 2},
                {"value": "high", "count": 1},
            ],
        },
        {
            "property": "segment",
            "values": [
                {"value": "enterprise", "count": 3},
                {"value": "smb", "count": 2},
            ],
        },
    ]


def test_facets_apply_object_filters_and_search(project_context: ProjectContext) -> None:
    filtered = _facets(
        project_context,
        facets=("riskTier",),
        filters=(ObjectFilter("status", "eq", "active"),),
    )
    assert filtered.total == 4
    assert filtered.facets[0].to_dict()["values"] == [
        {"value": "low", "count": 3},
        {"value": "medium", "count": 1},
    ]

    searched = _facets(project_context, facets=("status",), query="Supplier 3")
    assert searched.total == 1
    assert searched.facets[0].to_dict()["values"] == [
        {"value": "active", "count": 1}
    ]


def test_facet_limit_keeps_top_values_with_deterministic_ties(
    project_context: ProjectContext,
) -> None:
    result = _facets(project_context, facets=("riskTier",), limit=1)

    assert result.facets[0].to_dict()["values"] == [{"value": "low", "count": 3}]


def test_empty_facet_list_returns_total_only(project_context: ProjectContext) -> None:
    result = _facets(project_context, facets=())

    assert result.total == 6
    assert result.facets == ()


def test_numeric_facet_values_are_strings(project_context: ProjectContext) -> None:
    result = _facets(project_context, facets=("leadTimeDays",), limit=2)

    assert [value.to_dict() for value in result.facets[0].values] == [
        {"value": "10", "count": 1},
        {"value": "20", "count": 1},
    ]


def test_archived_objects_are_excluded_from_facets(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        ObjectService(session).archive_object(
            project_context.project_id,
            "Supplier",
            "SUP-5",
            1,
            project_context.principal,
            idempotency_key="d5-facet-archive",
        )

    result = _facets(project_context, facets=("status",))

    assert result.total == 5
    assert result.facets[0].to_dict()["values"] == [
        {"value": "active", "count": 4},
        {"value": "suspended", "count": 1},
    ]


@pytest.mark.parametrize(
    "facets",
    [
        ("missing",),
        ("leadTimeWeeks",),
        ("secretCode",),
        ("totalAmount",),
        ("status", "status"),
        ("status", "riskTier", "leadTimeDays", "name"),
    ],
)
def test_invalid_facets_are_rejected(
    project_context: ProjectContext,
    facets: tuple[str, ...],
) -> None:
    object_type = "Order" if facets == ("totalAmount",) else "Supplier"
    with pytest.raises(InvalidFacetQuery) as excinfo:
        _facets(project_context, facets=facets, object_type=object_type)

    assert excinfo.value.code == "INVALID_FACET"


def test_invalid_facet_limit_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidFacetQuery):
        _facets(project_context, facets=("status",), limit=0)
    with pytest.raises(InvalidFacetQuery):
        _facets(project_context, facets=("status",), limit=101)


def test_derived_filter_still_uses_filter_error_code(
    project_context: ProjectContext,
) -> None:
    with pytest.raises(InvalidObjectQuery) as excinfo:
        _facets(
            project_context,
            facets=("status",),
            filters=(ObjectFilter("leadTimeWeeks", "gt", "1"),),
        )

    assert excinfo.value.code == "INVALID_FILTER"
