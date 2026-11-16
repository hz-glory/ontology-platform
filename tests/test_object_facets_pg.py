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
    {
        "apiName": "capabilities",
        "displayName": "Capabilities",
        "dataType": {"type": "array", "itemType": {"type": "string"}},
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
            "kind": "scalar",
            "values": [
                {"value": "active", "count": 4, "lower": None, "upper": None, "upperInclusive": False},
                {"value": "suspended", "count": 2, "lower": None, "upper": None, "upperInclusive": False},
            ],
        },
        {
            "property": "riskTier",
            "kind": "scalar",
            "values": [
                {"value": "low", "count": 3, "lower": None, "upper": None, "upperInclusive": False},
                {"value": "medium", "count": 2, "lower": None, "upper": None, "upperInclusive": False},
                {"value": "high", "count": 1, "lower": None, "upper": None, "upperInclusive": False},
            ],
        },
        {
            "property": "segment",
            "kind": "scalar",
            "values": [
                {"value": "enterprise", "count": 3, "lower": None, "upper": None, "upperInclusive": False},
                {"value": "smb", "count": 2, "lower": None, "upper": None, "upperInclusive": False},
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
    assert [
        {"value": v.value, "count": v.count} for v in filtered.facets[0].values
    ] == [
        {"value": "low", "count": 3},
        {"value": "medium", "count": 1},
    ]

    searched = _facets(project_context, facets=("status",), query="Supplier 3")
    assert searched.total == 1
    assert [
        {"value": v.value, "count": v.count} for v in searched.facets[0].values
    ] == [{"value": "active", "count": 1}]


def test_facet_limit_keeps_top_values_with_deterministic_ties(
    project_context: ProjectContext,
) -> None:
    result = _facets(project_context, facets=("riskTier",), limit=1)

    assert [
        {"value": v.value, "count": v.count} for v in result.facets[0].values
    ] == [{"value": "low", "count": 3}]


def test_empty_facet_list_returns_total_only(project_context: ProjectContext) -> None:
    result = _facets(project_context, facets=())

    assert result.total == 6
    assert result.facets == ()


def test_numeric_facets_use_range_buckets(project_context: ProjectContext) -> None:
    """数值分面改为等宽区间桶（§9.55）：leadTimeDays 10–60 → 4 桶。"""

    result = _facets(project_context, facets=("leadTimeDays",))

    assert result.facets[0].kind == "range"
    assert [
        {"value": v.value, "count": v.count} for v in result.facets[0].values
    ] == [
        {"value": "10 – 22.5", "count": 2},
        {"value": "22.5 – 35", "count": 1},
        {"value": "35 – 47.5", "count": 1},
        {"value": "47.5 – 60", "count": 2},
    ]
    last = result.facets[0].values[-1]
    assert last.lower == 47.5
    assert last.upper == 60.0
    assert last.upper_inclusive is True


def test_numeric_range_facet_applies_filters(project_context: ProjectContext) -> None:
    filtered = _facets(
        project_context,
        facets=("leadTimeDays",),
        filters=(ObjectFilter("status", "eq", "active"),),
    )
    # active suppliers: 10, 20, 30, 60 → 桶 [10–22.5):2, [22.5–35):1, [47.5–60]:1
    assert [
        {"value": v.value, "count": v.count} for v in filtered.facets[0].values
    ] == [
        {"value": "10 – 22.5", "count": 2},
        {"value": "22.5 – 35", "count": 1},
        {"value": "47.5 – 60", "count": 1},
    ]


def test_range_filters_gte_lte(project_context: ProjectContext) -> None:
    filtered = _facets(
        project_context,
        facets=("status",),
        filters=(ObjectFilter("leadTimeDays", "gte", "30"),),
    )
    assert filtered.total == 4

    inclusive = _facets(
        project_context,
        facets=("status",),
        filters=(ObjectFilter("leadTimeDays", "lte", "30"),),
    )
    assert inclusive.total == 3


def test_array_filters_eq_neq_in(project_context: ProjectContext) -> None:
    with _session() as session:
        objects = ObjectService(session)
        principal = project_context.principal
        for index, capabilities in enumerate(
            (["oem", "odm"], ["oem"], ["qa"]),
            start=7,
        ):
            objects.create_object(
                project_context.project_id,
                "Supplier",
                {
                    "supplierId": f"SUP-{index}",
                    "name": f"Supplier {index}",
                    "status": "active",
                    "riskTier": "low",
                    "leadTimeDays": 70,
                    "segment": "smb",
                    "capabilities": capabilities,
                },
                principal,
                idempotency_key=f"d5-facet-arr-{index}",
            )

    assert _total_with(project_context, "capabilities", "eq", "oem") == 2
    assert _total_with(project_context, "capabilities", "neq", "oem") == 1
    assert _total_with(project_context, "capabilities", "in", "oem,qa") == 3


def _total_with(
    project_context: ProjectContext,
    property_name: str,
    operator: str,
    value: str,
) -> int:
    result = _facets(
        project_context,
        facets=("status",),
        filters=(ObjectFilter(property_name, operator, value),),
    )
    return result.total


def test_array_facet_counts_elements(project_context: ProjectContext) -> None:
    with _session() as session:
        objects = ObjectService(session)
        principal = project_context.principal
        for index, capabilities in enumerate(
            (["oem", "odm"], ["oem"], ["qa", "oem"]),
            start=10,
        ):
            objects.create_object(
                project_context.project_id,
                "Supplier",
                {
                    "supplierId": f"SUP-{index}",
                    "name": f"Supplier {index}",
                    "status": "active",
                    "riskTier": "low",
                    "leadTimeDays": 80,
                    "segment": "smb",
                    "capabilities": capabilities,
                },
                principal,
                idempotency_key=f"d5-facet-arrf-{index}",
            )

    result = _facets(project_context, facets=("capabilities",))

    assert result.facets[0].kind == "array"
    assert [
        {"value": v.value, "count": v.count} for v in result.facets[0].values
    ] == [
        {"value": "oem", "count": 3},
        {"value": "odm", "count": 1},
        {"value": "qa", "count": 1},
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
    assert [
        {"value": v.value, "count": v.count} for v in result.facets[0].values
    ] == [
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
