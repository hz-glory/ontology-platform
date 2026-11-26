"""D5-T3 derived property acceptance tests (PostgreSQL)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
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
    ObjectSort,
    ObjectValidationFailed,
)
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL derived property tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

_DERIVED_PROPERTIES = [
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
        "apiName": "leadTimeMonths",
        "displayName": "Lead time (months)",
        "dataType": {"type": "double"},
        "derived": {"language": "cel", "expression": "leadTimeWeeks / 4.0"},
    },
    {
        "apiName": "nameLength",
        "displayName": "Name length",
        "dataType": {"type": "integer"},
        "derived": {"language": "cel", "expression": "size(name)"},
    },
    {
        "apiName": "queryWeeks",
        "displayName": "Query weeks",
        "dataType": {"type": "double"},
        "derived": {"language": "cel", "expression": "leadTimeDays / 7.0"},
    },
]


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


@pytest.fixture()
def project_context(request: pytest.FixtureRequest) -> Iterator[ProjectContext]:
    _require_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"d5-derived-{tenant_id.hex[:12]}",
                name="D5 Derived Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"d5-derived-{project_id.hex[:12]}",
                name="D5 Derived Project",
            )
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-derived-owner",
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
        supplier["properties"].extend(copy.deepcopy(_DERIVED_PROPERTIES))
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)

    yield ProjectContext(
        tenant_id=tenant_id,
        project_id=project_id,
        principal=principal,
    )


def _create(
    context: ProjectContext,
    primary_key: str,
    *,
    lead_time_days: int | None = 14,
) -> Any:
    data: dict[str, Any] = {
        "supplierId": primary_key,
        "name": f"Supplier {primary_key}",
        "status": "active",
        "riskTier": "low",
    }
    if lead_time_days is not None:
        data["leadTimeDays"] = lead_time_days
    with _session() as session:
        return ObjectService(session).create_object(
            context.project_id,
            "Supplier",
            data,
            context.principal,
            idempotency_key=f"d5-derived-{primary_key}",
        )


def test_reads_merge_derived_properties_and_chain_in_order(
    project_context: ProjectContext,
) -> None:
    created = _create(project_context, "SUP-1", lead_time_days=14)
    assert created.data["leadTimeWeeks"] == 2.0
    assert created.data["leadTimeMonths"] == 0.5
    assert created.data["nameLength"] == len("Supplier SUP-1")

    with _session() as session:
        fetched = ObjectService(session).get_object(
            project_context.project_id,
            "Supplier",
            "SUP-1",
            project_context.principal,
        )
        page = ObjectService(session).list_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
        )

    assert fetched.data["leadTimeWeeks"] == 2.0
    assert fetched.data["leadTimeMonths"] == 0.5
    assert page.items[0].data["leadTimeWeeks"] == 2.0
    assert page.items[0].data["nameLength"] == len("Supplier SUP-1")


def test_missing_inputs_produce_null_derived_values(
    project_context: ProjectContext,
) -> None:
    created = _create(project_context, "SUP-NULL", lead_time_days=None)

    assert created.data["leadTimeWeeks"] is None
    assert created.data["leadTimeMonths"] is None
    assert created.data["nameLength"] == len("Supplier SUP-NULL")


def test_derived_values_are_not_persisted(project_context: ProjectContext) -> None:
    _create(project_context, "SUP-STORED")

    with _session() as session:
        stored = session.scalars(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Supplier",
                ObjectRecord.primary_key == "SUP-STORED",
            )
        ).one()

    assert set(stored.data) == {"supplierId", "name", "status", "riskTier", "leadTimeDays"}


def test_updates_strip_derived_values_from_stored_data(
    project_context: ProjectContext,
) -> None:
    _create(project_context, "SUP-UPDATE")
    with _session() as session:
        record = session.scalars(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.primary_key == "SUP-UPDATE",
            )
        ).one()
        record.data = {**record.data, "leadTimeWeeks": 999.0}
        session.commit()
        revision = record.revision

    with _session() as session:
        updated = ObjectService(session).update_object(
            project_context.project_id,
            "Supplier",
            "SUP-UPDATE",
            {"leadTimeDays": 21},
            revision,
            project_context.principal,
            idempotency_key="d5-derived-update",
        )

    assert updated.data["leadTimeWeeks"] == 3.0
    with _session() as session:
        stored = session.scalars(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.primary_key == "SUP-UPDATE",
            )
        ).one()
    assert "leadTimeWeeks" not in stored.data


def test_writes_to_derived_properties_are_rejected(
    project_context: ProjectContext,
) -> None:
    with pytest.raises(ObjectValidationFailed) as create_error, _session() as session:
        ObjectService(session).create_object(
            project_context.project_id,
            "Supplier",
            {
                "supplierId": "SUP-WRITE",
                "name": "Supplier Writable",
                "status": "active",
                "riskTier": "low",
                "leadTimeDays": 7,
                "leadTimeWeeks": 1.0,
            },
            project_context.principal,
            idempotency_key="d5-derived-write",
        )
    assert [issue.code for issue in create_error.value.issues] == [
        "DERIVED_PROPERTY_READ_ONLY"
    ]

    created = _create(project_context, "SUP-PATCH")
    with pytest.raises(ObjectValidationFailed) as update_error, _session() as session:
        ObjectService(session).update_object(
            project_context.project_id,
            "Supplier",
            "SUP-PATCH",
            {"leadTimeWeeks": 2.0},
            created.revision,
            project_context.principal,
            idempotency_key="d5-derived-patch",
        )
    assert [issue.code for issue in update_error.value.issues] == [
        "DERIVED_PROPERTY_READ_ONLY"
    ]


def test_filtering_and_sorting_on_derived_properties_are_rejected(
    project_context: ProjectContext,
) -> None:
    _create(project_context, "SUP-QUERY")

    with pytest.raises(
        InvalidObjectQuery, match="filtering is not supported"
    ), _session() as session:
        ObjectService(session).list_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            filters=(ObjectFilter("leadTimeWeeks", "gt", 1.0),),
        )

    with pytest.raises(
        InvalidObjectQuery, match="sorting is not supported"
    ), _session() as session:
        ObjectService(session).list_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            sorts=(ObjectSort("leadTimeWeeks", "desc"),),
        )


def test_queryable_derived_property_filter_sort_and_export(
    project_context: ProjectContext,
) -> None:
    _create(project_context, "SUP-Q1", lead_time_days=14)
    _create(project_context, "SUP-Q2", lead_time_days=28)

    with _session() as session:
        service = ObjectService(session)
        filtered = service.list_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            filters=(ObjectFilter("queryWeeks", "gte", "3"),),
        )
        assert [item.primary_key for item in filtered.items] == ["SUP-Q2"]
        assert filtered.total == 1

        sorted_page = service.list_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            sorts=(ObjectSort("queryWeeks", "desc"),),
        )
        assert [item.primary_key for item in sorted_page.items] == ["SUP-Q2", "SUP-Q1"]

        csv = "".join(
            service.iter_export(
                project_context.project_id,
                "Supplier",
                project_context.principal,
                columns=("queryWeeks",),
            )
        )
        assert "queryWeeks" in csv
        assert "2.0" in csv and "4.0" in csv


def test_queryable_derived_facets_and_aggregates(
    project_context: ProjectContext,
) -> None:
    _create(project_context, "SUP-F1", lead_time_days=14)
    _create(project_context, "SUP-F2", lead_time_days=28)

    with _session() as session:
        service = ObjectService(session)
        facets = service.facet_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            facets=("queryWeeks",),
        )
        assert facets.total == 2
        assert len(facets.facets) == 1
        assert facets.facets[0].property == "queryWeeks"
        assert facets.facets[0].kind == "range"
        assert sum(value.count for value in facets.facets[0].values) == 2

        aggregate = service.aggregate_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            group_by=("queryWeeks",),
            metrics=(AggregateMetric("sum", "queryWeeks"),),
        )
        assert aggregate.total == 2
        assert sum(row.metrics["sum_queryWeeks"] for row in aggregate.rows) == pytest.approx(6.0)


def test_grouping_and_aggregating_derived_properties_are_rejected(
    project_context: ProjectContext,
) -> None:
    _create(project_context, "SUP-AGG")

    with pytest.raises(
        InvalidAggregateQuery, match="group-by is not supported"
    ), _session() as session:
        ObjectService(session).aggregate_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            group_by=("leadTimeWeeks",),
            metrics=(AggregateMetric("count"),),
        )

    with pytest.raises(
        InvalidAggregateQuery, match="aggregation is not supported"
    ), _session() as session:
        ObjectService(session).aggregate_objects(
            project_context.project_id,
            "Supplier",
            project_context.principal,
            metrics=(AggregateMetric("max", "leadTimeWeeks"),),
        )
