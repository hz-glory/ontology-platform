"""D5-T7 project KPI acceptance tests (PostgreSQL)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.kpi_service import KpiNotFound, KpiService
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL KPI tests",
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


def _record(
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    object_type: str,
    primary_key: str,
    data: dict[str, Any],
    *,
    deleted: bool = False,
) -> ObjectRecord:
    return ObjectRecord(
        tenant_id=tenant_id,
        project_id=project_id,
        object_type=object_type,
        primary_key=primary_key,
        title=primary_key,
        data=data,
        revision=1,
        deleted_at=datetime(2026, 1, 1, tzinfo=UTC) if deleted else None,
    )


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
                slug=f"d5-kpi-{tenant_id.hex[:12]}",
                name="D5 KPI Tenant",
            )
        )
        session.flush()
        session.add_all(
            [
                Project(
                    id=project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-kpi-{project_id.hex[:12]}",
                    name="D5 KPI Project",
                ),
                Project(
                    id=other_project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-kpi-{other_project_id.hex[:12]}",
                    name="D5 KPI Other Project",
                ),
            ]
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-kpi-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )

    with _session() as session:
        service = OntologyService(session)
        installed = service.install_template(project_id, "discrete-manufacturing", principal)
        service.publish(project_id, installed.draft.revision, principal)

    with _session() as session:
        session.add_all(
            [
                _record(
                    tenant_id,
                    project_id,
                    "SalesOrder",
                    "SO-1",
                    {
                        "status": "closed",
                        "requestedDate": "2026-01-10",
                        "updatedAt": "2026-01-09T10:00:00Z",
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "SalesOrder",
                    "SO-2",
                    {
                        "status": "closed",
                        "requestedDate": "2026-01-10",
                        "updatedAt": "2026-01-11T10:00:00Z",
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "SalesOrder",
                    "SO-3",
                    {
                        "status": "shipped",
                        "requestedDate": "2026-01-12",
                        "updatedAt": "2026-01-11T10:00:00Z",
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "SalesOrder",
                    "SO-4",
                    {
                        "status": "closed",
                        "requestedDate": "2026-01-10",
                        "updatedAt": "2026-01-10T10:00:00Z",
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "SalesOrder",
                    "SO-5",
                    {
                        "status": "cancelled",
                        "requestedDate": "2026-01-10",
                        "updatedAt": "2026-01-09T10:00:00Z",
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "WorkOrder",
                    "WO-1",
                    {
                        "status": "completed",
                        "plannedStart": "2026-01-01T00:00:00Z",
                        "plannedEnd": "2026-01-01T01:00:00Z",
                        "actualStart": "2026-01-01T00:00:00Z",
                        "actualEnd": "2026-01-01T01:00:00Z",
                        "plannedQuantity": 100,
                        "completedQuantity": 80,
                        "scrapQuantity": 10,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "WorkOrder",
                    "WO-2",
                    {
                        "status": "completed",
                        "plannedStart": "2026-01-01T00:00:00Z",
                        "plannedEnd": "2026-01-01T02:00:00Z",
                        "actualStart": "2026-01-01T00:00:00Z",
                        "actualEnd": "2026-01-01T02:00:00Z",
                        "plannedQuantity": 100,
                        "completedQuantity": 80,
                        "scrapQuantity": 10,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "WorkOrder",
                    "WO-3",
                    {
                        "status": "cancelled",
                        "plannedStart": "2026-01-01T00:00:00Z",
                        "plannedEnd": "2026-01-01T10:00:00Z",
                        "plannedQuantity": 100,
                        "completedQuantity": 0,
                        "scrapQuantity": 100,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "DowntimeEvent",
                    "DT-1",
                    {
                        "category": "unplanned",
                        "durationMinutes": 18,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "DowntimeEvent",
                    "DT-2",
                    {
                        "category": "planned",
                        "durationMinutes": 999,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "ProductionReport",
                    "RPT-1",
                    {
                        "goodQuantity": 90,
                        "scrapQuantity": 10,
                    },
                ),
                _record(
                    tenant_id,
                    project_id,
                    "QualityInspection",
                    "QI-1",
                    {"defectCount": 1, "sampleSize": 100},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "QualityInspection",
                    "QI-2",
                    {"defectCount": 4, "sampleSize": 100},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "InventoryBalance",
                    "INV-1",
                    {"onHandQuantity": 100, "availableQuantity": 60},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "InventoryBalance",
                    "INV-2",
                    {"onHandQuantity": 100, "availableQuantity": 80},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "InventoryBalance",
                    "INV-ARCHIVED",
                    {"onHandQuantity": 1000, "availableQuantity": 0},
                    deleted=True,
                ),
                _record(
                    tenant_id,
                    project_id,
                    "PurchaseOrderLine",
                    "POL-1",
                    {"quantity": 100, "receivedQuantity": 50},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "PurchaseOrderLine",
                    "POL-2",
                    {"quantity": 100, "receivedQuantity": 100},
                ),
                _record(
                    tenant_id,
                    project_id,
                    "PurchaseOrderLine",
                    "POL-ARCHIVED",
                    {"quantity": 1000, "receivedQuantity": 0},
                    deleted=True,
                ),
            ]
        )
        # Another project must not contribute to the first project's KPIs.
        session.add(
            _record(
                tenant_id,
                other_project_id,
                "SalesOrder",
                "SO-OTHER",
                {
                    "status": "closed",
                    "requestedDate": "2026-01-10",
                    "updatedAt": "2026-01-09T10:00:00Z",
                },
            )
        )
        session.commit()

    yield ProjectContext(
        tenant_id=tenant_id,
        project_id=project_id,
        other_project_id=other_project_id,
        principal=principal,
    )


def _kpis(context: ProjectContext, *, project_id: uuid.UUID | None = None) -> dict[str, Any]:
    with _session() as session:
        values = KpiService(session).list_kpis(
            project_id or context.project_id,
            context.principal,
        )
    return {value.definition.api_name: value for value in values}


def test_kpi_catalog_returns_expected_values(project_context: ProjectContext) -> None:
    values = _kpis(project_context)

    assert list(values) == [
        "otif",
        "oee",
        "defect_rate",
        "inventory_availability",
        "supplier_fill_rate",
    ]

    otif = values["otif"].to_dict()
    assert otif["value"] == 0.5
    assert otif["numerator"] == 2
    assert otif["denominator"] == 4
    assert otif["available"] is True
    assert otif["status"] == "off_target"

    oee = values["oee"].to_dict()
    assert oee["value"] == pytest.approx(0.729)
    assert oee["breakdown"] == {
        "availability": 0.9,
        "performance": 0.9,
        "quality": 0.9,
    }
    assert oee["sampleSize"] == 2
    assert oee["status"] == "off_target"

    defect = values["defect_rate"].to_dict()
    assert defect["value"] == 0.025
    assert defect["numerator"] == 5
    assert defect["denominator"] == 200
    assert defect["status"] == "off_target"

    inventory = values["inventory_availability"].to_dict()
    assert inventory["value"] == 0.7
    assert inventory["sampleSize"] == 2
    assert inventory["status"] == "off_target"

    supplier = values["supplier_fill_rate"].to_dict()
    assert supplier["value"] == 0.75
    assert supplier["numerator"] == 150
    assert supplier["denominator"] == 200
    assert supplier["sampleSize"] == 2
    assert supplier["status"] == "off_target"


def test_kpi_get_returns_one_definition(project_context: ProjectContext) -> None:
    with _session() as session:
        value = KpiService(session).get_kpi(
            project_context.project_id,
            "defect_rate",
            project_context.principal,
        )

    assert value.definition.api_name == "defect_rate"
    assert value.value == 0.025


def test_unknown_kpi_is_rejected(project_context: ProjectContext) -> None:
    with _session() as session, pytest.raises(KpiNotFound) as excinfo:
        KpiService(session).get_kpi(
            project_context.project_id,
            "missing",
            project_context.principal,
        )

    assert excinfo.value.code == "KPI_NOT_FOUND"


def test_project_without_published_ontology_returns_unavailable(
    project_context: ProjectContext,
) -> None:
    values = _kpis(project_context, project_id=project_context.other_project_id)

    assert len(values) == 5
    assert all(value.available is False for value in values.values())
    assert all(
        value.to_dict()["reason"] == "ontology is not published"
        for value in values.values()
    )
    assert all(value.to_dict()["status"] == "unavailable" for value in values.values())


def test_kpis_exclude_archived_objects_and_other_projects(
    project_context: ProjectContext,
) -> None:
    values = _kpis(project_context)

    assert values["inventory_availability"].value == 0.7
    assert values["otif"].denominator == 4
    assert values["supplier_fill_rate"].denominator == 200


def test_kpi_without_data_returns_no_data(project_context: ProjectContext) -> None:
    with _session() as session:
        session.query(ObjectRecord).filter(
            ObjectRecord.project_id == project_context.project_id,
            ObjectRecord.object_type == "QualityInspection",
        ).delete(synchronize_session=False)
        session.commit()

    values = _kpis(project_context)
    defect = values["defect_rate"].to_dict()

    assert defect["available"] is True
    assert defect["value"] is None
    assert defect["status"] == "no_data"
    assert defect["reason"] == "no data"
