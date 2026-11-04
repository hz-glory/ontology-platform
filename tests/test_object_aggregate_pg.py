"""D5 object aggregation acceptance tests (PostgreSQL)."""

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
from odp_db.object_service import (
    AggregateMetric,
    InvalidAggregateQuery,
    InvalidObjectQuery,
    ObjectFilter,
    ObjectService,
)
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL aggregate tests",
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
                slug=f"d5-agg-{tenant_id.hex[:12]}",
                name="D5 Aggregate Tenant",
            )
        )
        session.flush()
        session.add_all(
            [
                Project(
                    id=project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-agg-{project_id.hex[:12]}",
                    name="D5 Aggregate Project",
                ),
                Project(
                    id=other_project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-agg-{other_project_id.hex[:12]}",
                    name="D5 Aggregate Other Project",
                ),
            ]
        )
        session.commit()

    # Register cleanup before any work that can fail, so a setup error cannot
    # leave rows behind in the shared test database.
    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-aggregate-owner",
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
        for index, (lead_time, risk_tier, status) in enumerate(
            [
                (10, "low", "active"),
                (20, "medium", "active"),
                (30, "medium", "active"),
                (40, "high", "suspended"),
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
                },
                principal,
                idempotency_key=f"d5-agg-{index}",
            )

    # A supplier in another project must never be part of the aggregate.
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
                    "name": "Other Supplier",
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


def _aggregate(
    context: ProjectContext,
    *,
    filters: tuple[ObjectFilter, ...] = (),
    group_by: tuple[str, ...] = (),
    metrics: tuple[AggregateMetric, ...] = (AggregateMetric("count"),),
    limit: int = 100,
    offset: int = 0,
) -> Any:
    with _session() as session:
        return ObjectService(session).aggregate_objects(
            context.project_id,
            "Supplier",
            context.principal,
            filters=filters,
            group_by=group_by,
            metrics=metrics,
            limit=limit,
            offset=offset,
        )


def test_grouped_count_filters_and_excludes_other_projects(
    project_context: ProjectContext,
) -> None:
    result = _aggregate(
        project_context,
        filters=(ObjectFilter("status", "eq", "active"),),
        group_by=("riskTier",),
    )

    assert result.object_type == "Supplier"
    assert result.total == 3
    assert result.group_by == ("riskTier",)
    assert [row.to_dict() for row in result.rows] == [
        {"group": {"riskTier": "low"}, "metrics": {"count": 1}},
        {"group": {"riskTier": "medium"}, "metrics": {"count": 2}},
    ]


def test_ungrouped_numeric_metrics(project_context: ProjectContext) -> None:
    result = _aggregate(
        project_context,
        metrics=(
            AggregateMetric("count"),
            AggregateMetric("sum", "leadTimeDays"),
            AggregateMetric("avg", "leadTimeDays", "averageLeadTime"),
            AggregateMetric("min", "leadTimeDays"),
            AggregateMetric("max", "leadTimeDays"),
        ),
    )

    assert len(result.rows) == 1
    assert result.rows[0].metrics == {
        "count": 4,
        "sum_leadTimeDays": 100,
        "averageLeadTime": 25.0,
        "min_leadTimeDays": 10,
        "max_leadTimeDays": 40,
    }
    assert result.to_dict()["metrics"][1] == {
        "function": "sum",
        "property": "leadTimeDays",
        "alias": "sum_leadTimeDays",
    }


def test_grouped_numeric_metrics(project_context: ProjectContext) -> None:
    result = _aggregate(
        project_context,
        group_by=("riskTier",),
        metrics=(
            AggregateMetric("count"),
            AggregateMetric("sum", "leadTimeDays"),
            AggregateMetric("avg", "leadTimeDays"),
        ),
    )

    rows = [row.to_dict() for row in result.rows]
    assert rows == [
        {
            "group": {"riskTier": "high"},
            "metrics": {"count": 1, "sum_leadTimeDays": 40, "avg_leadTimeDays": 40.0},
        },
        {
            "group": {"riskTier": "low"},
            "metrics": {"count": 1, "sum_leadTimeDays": 10, "avg_leadTimeDays": 10.0},
        },
        {
            "group": {"riskTier": "medium"},
            "metrics": {"count": 2, "sum_leadTimeDays": 50, "avg_leadTimeDays": 25.0},
        },
    ]


def test_group_rows_can_be_paginated(project_context: ProjectContext) -> None:
    result = _aggregate(
        project_context,
        group_by=("riskTier",),
        limit=1,
        offset=1,
    )

    assert result.total == 4
    assert [row.group for row in result.rows] == [{"riskTier": "low"}]


def test_count_with_property_counts_non_null_values(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        ObjectService(session).create_object(
            project_context.project_id,
            "Supplier",
            {
                "supplierId": "SUP-NO-LEAD",
                "name": "Supplier Without Lead Time",
                "status": "active",
                "riskTier": "low",
            },
            project_context.principal,
            idempotency_key="d5-agg-no-lead",
        )

    result = _aggregate(
        project_context,
        metrics=(
            AggregateMetric("count"),
            AggregateMetric("count", "leadTimeDays", "withLeadTime"),
        ),
    )

    assert result.rows[0].metrics == {"count": 5, "withLeadTime": 4}


def test_unknown_group_property_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidObjectQuery):
        _aggregate(project_context, group_by=("missing",))


def test_sum_on_non_numeric_property_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidAggregateQuery) as excinfo:
        _aggregate(project_context, metrics=(AggregateMetric("sum", "status"),))

    assert excinfo.value.code == "INVALID_AGGREGATE"


def test_unknown_metric_property_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidObjectQuery):
        _aggregate(project_context, metrics=(AggregateMetric("avg", "missing"),))


def test_duplicate_aliases_are_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidObjectQuery):
        _aggregate(
            project_context,
            metrics=(
                AggregateMetric("count", alias="value"),
                AggregateMetric("sum", "leadTimeDays", "value"),
            ),
        )


def test_empty_metrics_are_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(InvalidObjectQuery):
        _aggregate(project_context, metrics=())


def test_complex_property_grouping_is_rejected(project_context: ProjectContext) -> None:
    # Money is a shared struct, so it must not be used as a grouping key.
    with pytest.raises(InvalidObjectQuery), _session() as session:
        ObjectService(session).aggregate_objects(
            project_context.project_id,
            "Order",
            project_context.principal,
            group_by=("totalAmount",),
            metrics=(AggregateMetric("count"),),
        )
