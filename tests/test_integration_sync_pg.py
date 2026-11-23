"""D1 dataset mapping and object-sync acceptance tests."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.integration_service import (
    IntegrationService,
    SyncFailed,
    run_sync_job,
)
from odp_db.models import JobQueue, ObjectMapping, Project, SyncRun, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the integration sync suite",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class SyncContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner: Principal
    connection_id: str
    dataset_id: str
    mapping_id: str
    source_schema: str
    session_factory: sessionmaker[Session]


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the integration sync suite")
    return _engine


def _require_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        tables = set(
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
        "property_mappings",
        "link_mappings",
        "sync_runs",
        "sync_errors",
    }
    if not required <= tables:
        pytest.skip("D1 migrations are not applied to ODP_TEST_DATABASE_URL")


def _principal(tenant_id: uuid.UUID) -> Principal:
    return Principal(
        subject="d1-sync-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )


def _manufacturing_pack() -> dict[str, Any]:
    return {
        "apiVersion": "odp/v1alpha1",
        "kind": "OntologyPack",
        "metadata": {
            "name": "manufacturing-sync-test",
            "version": "0.1.0",
            "layer": "L1",
            "tenant": "*",
            "industry": "manufacturing",
        },
        "spec": {
            "objectTypes": [
                {
                    "apiName": "Machine",
                    "displayName": "Machine",
                    "pluralDisplayName": "Machines",
                    "status": "active",
                    "primaryKey": "machineId",
                    "titleKey": "name",
                    "properties": [
                        {
                            "apiName": "machineId",
                            "displayName": "Machine ID",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "name",
                            "displayName": "Name",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "status",
                            "displayName": "Status",
                            "dataType": {"type": "string"},
                        },
                    ],
                },
                {
                    "apiName": "WorkOrder",
                    "displayName": "Work order",
                    "pluralDisplayName": "Work orders",
                    "status": "active",
                    "primaryKey": "workOrderId",
                    "titleKey": "workOrderNo",
                    "properties": [
                        {
                            "apiName": "workOrderId",
                            "displayName": "Work order ID",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "workOrderNo",
                            "displayName": "Work order number",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "status",
                            "displayName": "Status",
                            "dataType": {
                                "type": "enum",
                                "values": ["planned", "released", "in_progress", "completed"],
                            },
                            "required": True,
                        },
                        {
                            "apiName": "machineId",
                            "displayName": "Machine",
                            "dataType": {"type": "string"},
                        },
                        {
                            "apiName": "plannedStart",
                            "displayName": "Planned start",
                            "dataType": {"type": "timestamp"},
                        },
                        {
                            "apiName": "actualMinutes",
                            "displayName": "Actual minutes",
                            "dataType": {"type": "integer"},
                        },
                        {
                            "apiName": "updatedAt",
                            "displayName": "Updated at",
                            "dataType": {"type": "timestamp"},
                        },
                    ],
                },
            ],
            "linkTypes": [
                {
                    "apiName": "WorkOrderMachine",
                    "displayName": "Machine",
                    "status": "active",
                    "from": "WorkOrder",
                    "to": "Machine",
                    "cardinality": "many_to_one",
                    "foreignKey": {
                        "fromProperty": "machineId",
                        "toProperty": "machineId",
                    },
                }
            ],
            "actionTypes": [
                {
                    "apiName": "ReleaseWorkOrder",
                    "displayName": "Release work order",
                    "description": "Release a planned work order to the shop floor.",
                    "status": "active",
                    "parameters": [
                        {
                            "name": "workOrder",
                            "displayName": "Work order",
                            "dataType": {"type": "objectRef", "objectType": "WorkOrder"},
                            "required": True,
                        }
                    ],
                    "rules": [
                        {
                            "type": "modifyObject",
                            "object": "$workOrder",
                            "assignments": {"status": "released"},
                        }
                    ],
                    "permissions": {
                        "execute": {"roles": ["owner"]},
                        "read": {"roles": ["owner"]},
                    },
                }
            ],
        },
    }


def _create_source_schema(schema: str) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        connection.execute(
            text(
                f"""
                CREATE TABLE "{schema}".work_order (
                    wo_id text PRIMARY KEY,
                    wo_no text NOT NULL,
                    status text NOT NULL,
                    machine_id text,
                    planned_start timestamptz,
                    actual_minutes integer,
                    updated_at timestamptz NOT NULL,
                    is_deleted boolean NOT NULL DEFAULT false
                )
                """
            )
        )
        connection.execute(
            text(
                f"""
                INSERT INTO "{schema}".work_order
                    (wo_id, wo_no, status, machine_id, planned_start, actual_minutes, updated_at)
                VALUES
                    ('WO-1', 'MO-1001', '10', 'M-1', '2026-01-01T08:00:00Z', 30, '2026-01-01T00:00:00Z'),
                    ('WO-2', 'MO-1002', '20', 'M-2', '2026-01-01T09:00:00Z', 45, '2026-01-01T00:05:00Z'),
                    ('WO-3', 'MO-1003', '30', 'M-1', '2026-01-01T10:00:00Z', 60, '2026-01-01T00:10:00Z'),
                    ('WO-4', 'MO-1004', '40', 'M-2', '2026-01-01T11:00:00Z', 15, '2026-01-01T00:15:00Z')
                """
            )
        )
        connection.execute(
            text(
                f"""
                CREATE TABLE "{schema}".supplier_profile (
                    supplier_id text NOT NULL,
                    supplier_name text,
                    country text,
                    rating numeric(4, 2),
                    updated_at timestamptz
                )
                """
            )
        )
        connection.execute(
            text(
                f"""
                INSERT INTO "{schema}".supplier_profile
                    (supplier_id, supplier_name, country, rating, updated_at)
                VALUES
                    ('SUP-1', '华东精工', 'CN', 4.6, '2026-01-01T00:00:00Z'),
                    ('SUP-2', 'Rheinmetall Parts', 'DE', 4.2, '2026-01-01T00:05:00Z'),
                    ('SUP-3', 'Osaka Precision', NULL, 4.8, '2026-01-01T00:10:00Z')
                """
            )
        )


def _drop_source_schema(schema: str) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))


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


def _mapping_body(dataset_id: str) -> dict[str, Any]:
    return {
        "name": "MES work order sync",
        "objectType": "WorkOrder",
        "datasetId": dataset_id,
        "mode": "incremental",
        "keyColumn": "wo_id",
        "watermarkColumn": "updated_at",
        "tombstoneColumn": "is_deleted",
        "properties": [
            {"propertyName": "workOrderId", "columnName": "wo_id"},
            {"propertyName": "workOrderNo", "columnName": "wo_no"},
            {
                "propertyName": "status",
                "columnName": "status",
                "transform": {
                    "kind": "enum",
                    "mapping": {
                        "10": "planned",
                        "20": "released",
                        "30": "in_progress",
                        "40": "completed",
                    },
                },
            },
            {"propertyName": "machineId", "columnName": "machine_id"},
            {"propertyName": "plannedStart", "columnName": "planned_start"},
            {"propertyName": "actualMinutes", "columnName": "actual_minutes"},
            {"propertyName": "updatedAt", "columnName": "updated_at"},
        ],
        "links": [
            {
                "linkType": "WorkOrderMachine",
                "fromProperty": "machineId",
                "toProperty": "machineId",
            }
        ],
    }


@pytest.fixture()
def sync_context() -> Iterator[SyncContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = _principal(tenant_id)
    source_schema = f"mes_{tenant_id.hex[:8]}"
    _create_source_schema(source_schema)

    with session_factory() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"d1-{tenant_id.hex[:10]}", name="D1 Sync")
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"manufacturing-{tenant_id.hex[:8]}",
                name="Manufacturing Sync",
            )
        )
        session.commit()

    with session_factory() as session:
        ontology = OntologyService(session)
        draft = ontology.import_pack(project_id, _manufacturing_pack(), None, owner)
        ontology.publish(project_id, draft.revision, owner)

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: owner
    client = TestClient(app)
    try:
        connection = client.post(
            f"/api/v1/projects/{project_id}/connections",
            json={
                "name": "MES",
                "type": "postgresql",
                "config": {"dsn": DATABASE_URL},
            },
        )
        assert connection.status_code == 201, connection.text
        connection_id = connection.json()["id"]

        tested = client.post(
            f"/api/v1/projects/{project_id}/connections/{connection_id}/test"
        )
        assert tested.status_code == 200, tested.text
        assert tested.json()["status"] == "active"

        dataset = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            json={
                "connectionId": connection_id,
                "name": "MES work orders",
                "kind": "table",
                "physicalRef": f"{source_schema}.work_order",
            },
        )
        assert dataset.status_code == 201, dataset.text
        dataset_id = dataset.json()["id"]

        profiled = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/profile"
        )
        assert profiled.status_code == 200, profiled.text
        assert profiled.json()["rowCount"] == 4
        assert profiled.json()["columns"]

        mapping = client.post(
            f"/api/v1/projects/{project_id}/object-mappings",
            json=_mapping_body(dataset_id),
        )
        assert mapping.status_code == 201, mapping.text
        mapping_id = mapping.json()["id"]

        for machine_id, name in (("M-1", "Press 1"), ("M-2", "Press 2")):
            created = client.post(
                f"/api/v1/projects/{project_id}/objects/Machine",
                headers={"Idempotency-Key": f"machine-{machine_id}"},
                json={"data": {"machineId": machine_id, "name": name, "status": "running"}},
            )
            assert created.status_code == 201, created.text

        yield SyncContext(
            client=client,
            tenant_id=tenant_id,
            project_id=project_id,
            owner=owner,
            connection_id=connection_id,
            dataset_id=dataset_id,
            mapping_id=mapping_id,
            source_schema=source_schema,
            session_factory=session_factory,
        )
    finally:
        client.close()
        app.dependency_overrides.clear()
        _drop_source_schema(source_schema)
        _cleanup_tenant(tenant_id)


def _sync(client: TestClient, project_id: uuid.UUID, mapping_id: str, mode: str) -> Any:
    return client.post(
        f"/api/v1/projects/{project_id}/object-mappings/{mapping_id}/sync",
        json={"mode": mode},
    )


def test_connection_dataset_mapping_preview_and_idempotent_sync(
    sync_context: SyncContext,
) -> None:
    client = sync_context.client
    project_id = sync_context.project_id
    base = f"/api/v1/projects/{project_id}"

    connection = client.get(f"{base}/connections/{sync_context.connection_id}")
    assert connection.status_code == 200, connection.text
    assert connection.json()["config"]["dsn"] == "***"

    dataset = client.get(f"{base}/datasets/{sync_context.dataset_id}")
    assert dataset.status_code == 200, dataset.text
    assert dataset.json()["rowCount"] == 4
    assert {column["name"] for column in dataset.json()["columns"]} >= {
        "wo_id",
        "wo_no",
        "status",
        "updated_at",
        "is_deleted",
    }
    columns = {column["name"]: column for column in dataset.json()["columns"]}
    assert columns["wo_id"]["isPrimaryKey"] is True
    assert columns["wo_id"]["nullCount"] == 0
    assert columns["wo_id"]["distinctCount"] == 4
    assert columns["machine_id"]["distinctCount"] == 2

    validation = client.post(
        f"{base}/object-mappings/{sync_context.mapping_id}/validate"
    )
    assert validation.status_code == 200, validation.text
    assert validation.json()["ok"] is True

    preview = client.post(
        f"{base}/object-mappings/{sync_context.mapping_id}/preview",
        params={"limit": 4},
    )
    assert preview.status_code == 200, preview.text
    rows = preview.json()["rows"]
    assert len(rows) == 4
    assert rows[0]["data"]["status"] == "planned"
    assert rows[0]["primaryKey"] == "WO-1"
    assert all(not row["issues"] for row in rows)

    first = _sync(client, project_id, sync_context.mapping_id, "incremental")
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "succeeded"
    assert first.json()["stats"]["read"] == 4
    assert first.json()["stats"]["created"] == 4
    assert first.json()["stats"]["errors"] == 0
    assert first.json()["watermarkAfter"] == "2026-01-01T00:15:00+00:00"

    objects = client.get(f"{base}/objects/WorkOrder")
    assert objects.status_code == 200, objects.text
    assert objects.json()["total"] == 4
    created = client.get(f"{base}/objects/WorkOrder/WO-1")
    assert created.json()["data"]["status"] == "planned"
    assert created.json()["revision"] == 1

    links = client.get(f"{base}/objects/WorkOrder/WO-1/links/WorkOrderMachine")
    assert links.status_code == 200, links.text
    assert links.json()["total"] == 1
    assert links.json()["links"][0]["object"]["primaryKey"] == "M-1"

    second = _sync(client, project_id, sync_context.mapping_id, "full")
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "succeeded"
    assert second.json()["stats"]["created"] == 0
    assert second.json()["stats"]["updated"] == 0
    assert second.json()["stats"]["skipped"] == 4

    unchanged = client.get(f"{base}/objects/WorkOrder/WO-1")
    assert unchanged.json()["revision"] == 1

    runs = client.get(f"{base}/object-mappings/{sync_context.mapping_id}/runs")
    assert runs.status_code == 200, runs.text
    assert runs.json()["total"] == 2


def test_incremental_watermark_tombstone_and_row_errors(sync_context: SyncContext) -> None:
    client = sync_context.client
    project_id = sync_context.project_id
    base = f"/api/v1/projects/{project_id}"
    first = _sync(client, project_id, sync_context.mapping_id, "incremental")
    assert first.status_code == 200, first.text
    watermark = first.json()["watermarkAfter"]

    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(
            text(
                f"""
                UPDATE "{sync_context.source_schema}".work_order
                SET status = '20', updated_at = '2026-01-02T00:00:00Z'
                WHERE wo_id = 'WO-1'
                """
            )
        )
        connection.execute(
            text(
                f"""
                INSERT INTO "{sync_context.source_schema}".work_order
                    (wo_id, wo_no, status, machine_id, planned_start, actual_minutes, updated_at)
                VALUES ('WO-5', 'MO-1005', '10', 'M-1',
                        '2026-01-02T08:00:00Z', 20, '2026-01-02T00:01:00Z')
                """
            )
        )

    second = _sync(client, project_id, sync_context.mapping_id, "incremental")
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "succeeded"
    assert second.json()["stats"]["read"] == 2
    assert second.json()["stats"]["created"] == 1
    assert second.json()["stats"]["updated"] == 1
    assert second.json()["watermarkBefore"] == watermark
    assert second.json()["watermarkAfter"] == "2026-01-02T00:01:00+00:00"

    changed = client.get(f"{base}/objects/WorkOrder/WO-1")
    assert changed.json()["revision"] == 2
    assert changed.json()["data"]["status"] == "released"

    with engine.begin() as connection:
        connection.execute(
            text(
                f"""
                UPDATE "{sync_context.source_schema}".work_order
                SET is_deleted = true, updated_at = '2026-01-03T00:00:00Z'
                WHERE wo_id = 'WO-2'
                """
            )
        )
    deleted = _sync(client, project_id, sync_context.mapping_id, "incremental")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["stats"]["deleted"] == 1
    assert client.get(f"{base}/objects/WorkOrder").json()["total"] == 4
    assert client.get(f"{base}/objects/WorkOrder/WO-2").status_code == 404

    watermark_before_error = deleted.json()["watermarkAfter"]
    with engine.begin() as connection:
        connection.execute(
            text(
                f"""
                UPDATE "{sync_context.source_schema}".work_order
                SET status = '99', updated_at = '2026-01-04T00:00:00Z'
                WHERE wo_id = 'WO-3'
                """
            )
        )
    partial = _sync(client, project_id, sync_context.mapping_id, "incremental")
    assert partial.status_code == 200, partial.text
    assert partial.json()["status"] == "partial"
    assert partial.json()["stats"]["errors"] == 1
    assert partial.json()["watermarkAfter"] is None
    assert partial.json()["watermarkBefore"] == watermark_before_error

    mapping = client.get(f"{base}/object-mappings/{sync_context.mapping_id}")
    assert mapping.json()["lastWatermark"] == watermark_before_error

    errors = client.get(f"{base}/sync-runs/{partial.json()['id']}/errors")
    assert errors.status_code == 200, errors.text
    assert errors.json()["items"][0]["code"] == "UNMAPPED_ENUM"
    assert errors.json()["items"][0]["rowNumber"] == 1
    assert client.get(f"{base}/objects/WorkOrder/WO-3").json()["data"]["status"] == "in_progress"


def test_mapping_validation_reports_actionable_issues(sync_context: SyncContext) -> None:
    client = sync_context.client
    project_id = sync_context.project_id
    base = f"/api/v1/projects/{project_id}"

    bad_key = client.put(
        f"{base}/object-mappings/{sync_context.mapping_id}",
        json={**_mapping_body(sync_context.dataset_id), "keyColumn": "wo_no"},
    )
    assert bad_key.status_code == 422, bad_key.text
    details = bad_key.json()["error"]["details"]
    assert any(issue["code"] == "KEY_COLUMN_MISMATCH" for issue in details)

    unprofiled = client.post(
        f"{base}/datasets",
        json={
            "connectionId": sync_context.connection_id,
            "name": "Machines",
            "kind": "table",
            "physicalRef": f"{sync_context.source_schema}.work_order",
        },
    )
    assert unprofiled.status_code == 201, unprofiled.text
    machine_mapping = client.post(
        f"{base}/object-mappings",
        json={
            "objectType": "Machine",
            "datasetId": unprofiled.json()["id"],
            "mode": "full",
            "keyColumn": "wo_id",
            "properties": [
                {"propertyName": "machineId", "columnName": "wo_id"},
                {"propertyName": "name", "columnName": "wo_no"},
            ],
        },
    )
    assert machine_mapping.status_code == 422, machine_mapping.text
    codes = {issue["code"] for issue in machine_mapping.json()["error"]["details"]}
    assert "DATASET_NOT_PROFILED" in codes


def _enable_schedule(
    sync_context: SyncContext,
    schedule: str = "hourly",
) -> dict[str, Any]:
    client = sync_context.client
    body = {
        **_mapping_body(sync_context.dataset_id),
        "schedule": schedule,
        "scheduleEnabled": True,
    }
    response = client.put(
        f"/api/v1/projects/{sync_context.project_id}/object-mappings/{sync_context.mapping_id}",
        json=body,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _force_due_and_queue(sync_context: SyncContext) -> uuid.UUID:
    with sync_context.session_factory() as session:
        session.execute(
            update(ObjectMapping)
            .where(ObjectMapping.id == uuid.UUID(sync_context.mapping_id))
            .values(next_run_at=datetime.now(UTC) - timedelta(minutes=5))
        )
        session.commit()
        queued = IntegrationService(session).schedule_due()
        assert len(queued) == 1
        # A second tick in the same interval must not enqueue a duplicate.
        assert IntegrationService(session).schedule_due() == []
        return queued[0]


def test_mapping_schedule_advances_and_queues_once(sync_context: SyncContext) -> None:
    mapping = _enable_schedule(sync_context)
    assert mapping["schedule"] == "hourly"
    assert mapping["scheduleEnabled"] is True
    assert mapping["nextRunAt"] is not None

    job_id = _force_due_and_queue(sync_context)

    with sync_context.session_factory() as session:
        job = session.get(JobQueue, job_id)
        assert job is not None
        assert job.type == "sync_mapping"
        assert job.status == "pending"
        assert job.payload["mappingId"] == sync_context.mapping_id
        assert job.payload["jobId"] == str(job_id)

    refreshed = sync_context.client.get(
        f"/api/v1/projects/{sync_context.project_id}/object-mappings/{sync_context.mapping_id}"
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["scheduleEnabled"] is True
    assert refreshed.json()["nextRunAt"] is not None


def test_scheduled_run_retries_after_source_failure(sync_context: SyncContext) -> None:
    _enable_schedule(sync_context, "daily")
    job_id = _force_due_and_queue(sync_context)
    base = f"/api/v1/projects/{sync_context.project_id}"

    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(
            text(
                f'ALTER TABLE "{sync_context.source_schema}".work_order '
                "RENAME TO work_order_offline"
            )
        )
    try:
        with sync_context.session_factory() as session:
            job = session.get(JobQueue, job_id)
            assert job is not None
            payload = dict(job.payload)
            with pytest.raises(SyncFailed):
                run_sync_job(payload, session)
            job = session.get(JobQueue, job_id)
            assert job is not None
            job.attempts = 1
            session.commit()
            with pytest.raises(SyncFailed):
                run_sync_job(payload, session)
    finally:
        with engine.begin() as connection:
            connection.execute(
                text(
                    f'ALTER TABLE "{sync_context.source_schema}".work_order_offline '
                    "RENAME TO work_order"
                )
            )

    runs = sync_context.client.get(
        f"{base}/object-mappings/{sync_context.mapping_id}/runs"
    ).json()["items"]
    assert len(runs) == 2
    first, second = runs[1], runs[0]
    assert first["status"] == "failed"
    assert first["trigger"] == "scheduled"
    assert first["attempt"] == 1
    assert second["status"] == "failed"
    assert second["trigger"] == "retry"
    assert second["attempt"] == 2
    assert second["retryOf"] == first["id"]

    with sync_context.session_factory() as session:
        job = session.get(JobQueue, job_id)
        assert job is not None
        payload = dict(job.payload)
        job.attempts = 2
        session.commit()
        run_sync_job(payload, session)

    runs = sync_context.client.get(
        f"{base}/object-mappings/{sync_context.mapping_id}/runs"
    ).json()["items"]
    assert len(runs) == 3
    recovered = runs[0]
    assert recovered["status"] == "succeeded"
    assert recovered["trigger"] == "retry"
    assert recovered["attempt"] == 3
    assert recovered["stats"]["created"] == 4
    assert recovered["retryOf"] == second["id"]
    assert recovered["jobId"] == str(job_id)


def test_tenant_sync_failure_view(sync_context: SyncContext) -> None:
    with sync_context.session_factory() as session:
        mapping = session.get(ObjectMapping, uuid.UUID(sync_context.mapping_id))
        assert mapping is not None
        session.add(
            SyncRun(
                tenant_id=mapping.tenant_id,
                project_id=mapping.project_id,
                mapping_id=mapping.id,
                mode=mapping.mode,
                status="failed",
                stats_json={"created": 0, "updated": 0},
                error="ERP endpoint returned HTTP 503",
                trigger_type="manual",
                attempt=2,
                started_at=datetime.now(UTC),
                finished_at=datetime.now(UTC),
            )
        )
        session.commit()

    response = sync_context.client.get(
        f"/api/v1/tenants/{sync_context.tenant_id}/sync-failures"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] >= 1
    item = next(
        row for row in payload["items"] if row["error"] == "ERP endpoint returned HTTP 503"
    )
    assert item["mappingId"] == sync_context.mapping_id
    assert item["projectId"] == str(sync_context.project_id)
    assert item["mappingName"]
    assert item["connectionName"]
    assert item["objectType"]
    assert item["attempt"] == 2

    scoped = sync_context.client.get(
        f"/api/v1/tenants/{sync_context.tenant_id}/sync-failures"
        f"?projectId={sync_context.project_id}&mappingId={sync_context.mapping_id}"
    )
    assert scoped.status_code == 200, scoped.text
    assert scoped.json()["total"] >= 1


def test_manual_sync_is_rejected_while_a_run_is_active(
    sync_context: SyncContext,
) -> None:
    with sync_context.session_factory() as session:
        mapping = session.get(ObjectMapping, uuid.UUID(sync_context.mapping_id))
        assert mapping is not None
        session.add(
            SyncRun(
                tenant_id=mapping.tenant_id,
                project_id=mapping.project_id,
                mapping_id=mapping.id,
                mode="incremental",
                status="running",
                stats_json={},
                trigger_type="manual",
                attempt=1,
            )
        )
        session.commit()

    response = _sync(
        sync_context.client,
        sync_context.project_id,
        sync_context.mapping_id,
        "incremental",
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "SYNC_ALREADY_RUNNING"


def test_lineage_traces_connection_dataset_object_type_and_actions(
    sync_context: SyncContext,
) -> None:
    client = sync_context.client
    project_id = sync_context.project_id
    base = f"/api/v1/projects/{project_id}"

    extra = client.post(
        f"{base}/datasets",
        json={
            "connectionId": sync_context.connection_id,
            "name": "MES machine snapshot",
            "kind": "table",
            "physicalRef": f"{sync_context.source_schema}.work_order",
        },
    )
    assert extra.status_code == 201, extra.text

    synced = _sync(client, project_id, sync_context.mapping_id, "full")
    assert synced.status_code == 200, synced.text
    assert synced.json()["stats"]["created"] == 4

    response = client.get(f"{base}/lineage")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == {
        "connections": 1,
        "datasets": 2,
        "mappedObjectTypes": 1,
        "unmappedObjectTypes": 1,
        "objectTypes": 2,
        "actionTypes": 1,
    }

    connection = body["connections"][0]
    assert connection["name"] == "MES"
    assert connection["type"] == "postgresql"
    assert connection["datasets"][0]["name"] == "MES machine snapshot"
    assert connection["datasets"][0]["objectTypes"] == []

    dataset = connection["datasets"][1]
    assert dataset["name"] == "MES work orders"
    assert dataset["physicalRef"] == f"{sync_context.source_schema}.work_order"
    assert dataset["rowCount"] == 4
    assert dataset["columnCount"] == 8
    assert len(dataset["objectTypes"]) == 1

    object_type = dataset["objectTypes"][0]
    assert object_type["apiName"] == "WorkOrder"
    assert object_type["displayName"] == "Work order"
    assert object_type["primaryKey"] == "workOrderId"
    assert object_type["mappingId"] == sync_context.mapping_id
    assert object_type["objectCount"] == 4
    assert object_type["propertyCount"] == 7
    assert object_type["linkCount"] == 1
    assert object_type["lastRunStatus"] == "succeeded"
    assert object_type["lastSyncedAt"] is not None
    assert [action["apiName"] for action in object_type["actionTypes"]] == [
        "ReleaseWorkOrder"
    ]
    assert object_type["actionTypes"][0]["targetObjectType"] == "WorkOrder"

    assert [item["apiName"] for item in body["unmappedObjectTypes"]] == ["Machine"]


def test_profile_reports_quality_metrics_and_suggests_primary_key(
    sync_context: SyncContext,
) -> None:
    client = sync_context.client
    project_id = sync_context.project_id
    base = f"/api/v1/projects/{project_id}"

    dataset = client.post(
        f"{base}/datasets",
        json={
            "connectionId": sync_context.connection_id,
            "name": "Supplier profile snapshot",
            "kind": "table",
            "physicalRef": f"{sync_context.source_schema}.supplier_profile",
        },
    )
    assert dataset.status_code == 201, dataset.text

    profiled = client.post(f"{base}/datasets/{dataset.json()['id']}/profile")
    assert profiled.status_code == 200, profiled.text
    body = profiled.json()
    assert body["rowCount"] == 3
    columns = {column["name"]: column for column in body["columns"]}
    assert columns["supplier_id"]["isPrimaryKey"] is True
    assert columns["supplier_id"]["nullCount"] == 0
    assert columns["supplier_id"]["distinctCount"] == 3
    assert columns["country"]["nullCount"] == 1
    assert columns["country"]["distinctCount"] == 2
    assert columns["rating"]["distinctCount"] == 3
    assert columns["supplier_name"]["distinctCount"] == 3
