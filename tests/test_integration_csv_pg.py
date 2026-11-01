"""D2 CSV connector and dataset quality acceptance tests.

The connector reads real files below a configured base path so path safety,
profiling metrics, preview, incremental sync, and tombstones are exercised end
to end against PostgreSQL-backed platform state.
"""

from __future__ import annotations

import csv
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the CSV connector suite",
)

_engine: Engine | None = (
    create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
)

_CSV_HEADER = [
    "supplier_id",
    "supplier_name",
    "country",
    "rating",
    "updated_at",
    "is_deleted",
    "note",
]


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the CSV connector suite")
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
        columns = set(
            connection.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'dataset_columns'"
                )
            ).scalars()
        )
    if not {
        "connections",
        "datasets",
        "dataset_columns",
        "object_mappings",
        "sync_runs",
    } <= tables:
        pytest.skip("integration migrations are not applied to ODP_TEST_DATABASE_URL")
    if not {"null_count", "distinct_count"} <= columns:
        pytest.skip("dataset quality migration is not applied to ODP_TEST_DATABASE_URL")


def _principal(tenant_id: uuid.UUID) -> Principal:
    return Principal(
        subject="d2-csv-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )


def _supplier_pack() -> dict[str, Any]:
    return {
        "apiVersion": "odp/v1alpha1",
        "kind": "OntologyPack",
        "metadata": {
            "name": "csv-supplier-test",
            "version": "0.1.0",
            "layer": "L1",
            "tenant": "*",
            "industry": "manufacturing",
        },
        "spec": {
            "objectTypes": [
                {
                    "apiName": "Supplier",
                    "displayName": "Supplier",
                    "pluralDisplayName": "Suppliers",
                    "status": "active",
                    "primaryKey": "supplierId",
                    "titleKey": "supplierName",
                    "properties": [
                        {
                            "apiName": "supplierId",
                            "displayName": "Supplier ID",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "supplierName",
                            "displayName": "Supplier name",
                            "dataType": {"type": "string"},
                            "required": True,
                        },
                        {
                            "apiName": "country",
                            "displayName": "Country",
                            "dataType": {"type": "string"},
                        },
                        {
                            "apiName": "rating",
                            "displayName": "Rating",
                            "dataType": {"type": "double"},
                        },
                        {
                            "apiName": "updatedAt",
                            "displayName": "Updated at",
                            "dataType": {"type": "timestamp"},
                        },
                    ],
                }
            ]
        },
    }


def _mapping_body(dataset_id: str) -> dict[str, Any]:
    return {
        "name": "CSV supplier sync",
        "objectType": "Supplier",
        "datasetId": dataset_id,
        "mode": "incremental",
        "keyColumn": "supplier_id",
        "watermarkColumn": "updated_at",
        "tombstoneColumn": "is_deleted",
        "properties": [
            {"propertyName": "supplierId", "columnName": "supplier_id"},
            {"propertyName": "supplierName", "columnName": "supplier_name"},
            {"propertyName": "country", "columnName": "country"},
            {"propertyName": "rating", "columnName": "rating"},
            {"propertyName": "updatedAt", "columnName": "updated_at"},
        ],
    }


def _supplier_rows() -> list[dict[str, str]]:
    return [
        {
            "supplier_id": "SUP-1",
            "supplier_name": "华东精工",
            "country": "CN",
            "rating": "4.6",
            "updated_at": "2026-01-01T00:00:00Z",
            "is_deleted": "false",
            "note": "preferred",
        },
        {
            "supplier_id": "SUP-2",
            "supplier_name": "Rheinmetall Parts",
            "country": "DE",
            "rating": "4.2",
            "updated_at": "2026-01-01T00:05:00Z",
            "is_deleted": "false",
            "note": "",
        },
        {
            "supplier_id": "SUP-3",
            "supplier_name": "Osaka Precision",
            "country": "JP",
            "rating": "4.8",
            "updated_at": "2026-01-01T00:10:00Z",
            "is_deleted": "false",
            "note": "watch",
        },
    ]


def _write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_CSV_HEADER)
        writer.writeheader()
        writer.writerows(rows)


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
class CsvContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    connection_id: str
    dataset_id: str
    mapping_id: str
    path: Path


@pytest.fixture()
def csv_context(tmp_path: Path) -> Iterator[CsvContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    path = tmp_path / "suppliers.csv"
    _write_csv(path, _supplier_rows())

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = _principal(tenant_id)

    with session_factory() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"d2-csv-{tenant_id.hex[:10]}", name="D2 CSV")
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"csv-{tenant_id.hex[:8]}",
                name="CSV Supplier",
            )
        )
        session.commit()

    with session_factory() as session:
        ontology = OntologyService(session)
        draft = ontology.import_pack(project_id, _supplier_pack(), None, owner)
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
                "name": "ERP CSV drop",
                "type": "csv",
                "config": {
                    "basePath": str(tmp_path),
                    "testPath": "suppliers.csv",
                },
            },
        )
        assert connection.status_code == 201, connection.text
        connection_id = connection.json()["id"]

        dataset = client.post(
            f"/api/v1/projects/{project_id}/datasets",
            json={
                "connectionId": connection_id,
                "name": "ERP suppliers",
                "kind": "file",
                "physicalRef": "suppliers.csv",
                "config": {},
            },
        )
        assert dataset.status_code == 201, dataset.text
        dataset_id = dataset.json()["id"]

        profile = client.post(
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/profile"
        )
        assert profile.status_code == 200, profile.text

        mapping = client.post(
            f"/api/v1/projects/{project_id}/object-mappings",
            json=_mapping_body(dataset_id),
        )
        assert mapping.status_code == 201, mapping.text
        mapping_id = mapping.json()["id"]

        yield CsvContext(
            client=client,
            tenant_id=tenant_id,
            project_id=project_id,
            connection_id=connection_id,
            dataset_id=dataset_id,
            mapping_id=mapping_id,
            path=path,
        )
    finally:
        client.close()
        app.dependency_overrides.clear()
        _cleanup_tenant(tenant_id)


def _sync(client: TestClient, project_id: uuid.UUID, mapping_id: str, mode: str) -> Any:
    return client.post(
        f"/api/v1/projects/{project_id}/object-mappings/{mapping_id}/sync",
        json={"mode": mode},
    )


def test_csv_connection_profile_preview_and_incremental_sync(
    csv_context: CsvContext,
) -> None:
    client = csv_context.client
    base = f"/api/v1/projects/{csv_context.project_id}"

    connection = client.get(f"{base}/connections/{csv_context.connection_id}")
    assert connection.status_code == 200, connection.text
    assert connection.json()["config"]["basePath"] == str(csv_context.path.parent)

    tested = client.post(
        f"{base}/connections/{csv_context.connection_id}/test"
    )
    assert tested.status_code == 200, tested.text
    assert tested.json()["status"] == "active"

    profiled = client.post(f"{base}/datasets/{csv_context.dataset_id}/profile")
    assert profiled.status_code == 200, profiled.text
    body = profiled.json()
    assert body["rowCount"] == 3
    columns = {column["name"]: column for column in body["columns"]}
    assert list(columns) == _CSV_HEADER
    assert columns["supplier_id"]["isPrimaryKey"] is True
    assert columns["supplier_id"]["nullCount"] == 0
    assert columns["supplier_id"]["distinctCount"] == 3
    assert columns["rating"]["dataType"] == "number"
    assert columns["updated_at"]["dataType"] == "timestamp"
    assert columns["is_deleted"]["dataType"] == "boolean"
    assert columns["note"]["nullCount"] == 1
    assert columns["note"]["distinctCount"] == 2
    assert columns["country"]["distinctCount"] == 3
    assert columns["supplier_name"]["sampleValues"][0] == "华东精工"

    preview = client.post(
        f"{base}/object-mappings/{csv_context.mapping_id}/preview",
        params={"limit": 10},
    )
    assert preview.status_code == 200, preview.text
    rows = preview.json()["rows"]
    assert [row["primaryKey"] for row in rows] == ["SUP-1", "SUP-2", "SUP-3"]
    assert rows[0]["data"]["supplierName"] == "华东精工"
    assert rows[0]["data"]["rating"] == 4.6

    synced = _sync(
        client,
        csv_context.project_id,
        csv_context.mapping_id,
        "incremental",
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["status"] == "succeeded"
    assert synced.json()["stats"]["read"] == 3
    assert synced.json()["stats"]["created"] == 3
    assert synced.json()["stats"]["errors"] == 0
    assert synced.json()["watermarkAfter"] == "2026-01-01T00:10:00+00:00"

    updated_rows = _supplier_rows()
    updated_rows[0]["supplier_name"] = "华东精工（更新）"
    updated_rows[0]["updated_at"] = "2026-01-02T00:00:00Z"
    updated_rows[2]["is_deleted"] = "true"
    updated_rows[2]["updated_at"] = "2026-01-02T00:01:00Z"
    updated_rows.append(
        {
            "supplier_id": "SUP-4",
            "supplier_name": "São Paulo Components",
            "country": "BR",
            "rating": "4.1",
            "updated_at": "2026-01-02T00:02:00Z",
            "is_deleted": "false",
            "note": "new",
        }
    )
    _write_csv(csv_context.path, updated_rows)

    incremental = _sync(
        client,
        csv_context.project_id,
        csv_context.mapping_id,
        "incremental",
    )
    assert incremental.status_code == 200, incremental.text
    assert incremental.json()["status"] == "succeeded"
    assert incremental.json()["watermarkBefore"] == "2026-01-01T00:10:00+00:00"
    assert incremental.json()["stats"]["read"] == 3
    assert incremental.json()["stats"]["created"] == 1
    assert incremental.json()["stats"]["updated"] == 1
    assert incremental.json()["stats"]["deleted"] == 1
    assert incremental.json()["watermarkAfter"] == "2026-01-02T00:02:00+00:00"

    updated = client.get(f"{base}/objects/Supplier/SUP-1")
    assert updated.status_code == 200, updated.text
    assert updated.json()["revision"] == 2
    assert updated.json()["data"]["supplierName"] == "华东精工（更新）"
    assert client.get(f"{base}/objects/Supplier/SUP-4").status_code == 200
    assert client.get(f"{base}/objects/Supplier").json()["total"] == 3


def test_csv_path_safety_and_missing_file_errors(csv_context: CsvContext) -> None:
    client = csv_context.client
    base = f"/api/v1/projects/{csv_context.project_id}"

    for ref in ("../secret.csv", "/etc/passwd", "nested/../../secret.csv"):
        rejected = client.post(
            f"{base}/datasets",
            json={
                "connectionId": csv_context.connection_id,
                "name": "Unsafe",
                "kind": "file",
                "physicalRef": ref,
                "config": {},
            },
        )
        assert rejected.status_code == 422, rejected.text
        assert (
            rejected.json()["error"]["details"][0]["code"]
            == "INVALID_PHYSICAL_REF"
        )

    wrong_kind = client.post(
        f"{base}/datasets",
        json={
            "connectionId": csv_context.connection_id,
            "name": "Wrong kind",
            "kind": "table",
            "physicalRef": "suppliers.csv",
            "config": {},
        },
    )
    assert wrong_kind.status_code == 422, wrong_kind.text
    assert wrong_kind.json()["error"]["details"][0]["code"] == "INVALID_DATASET_KIND"

    missing = client.post(
        f"{base}/datasets",
        json={
            "connectionId": csv_context.connection_id,
            "name": "Missing file",
            "kind": "file",
            "physicalRef": "missing.csv",
            "config": {},
        },
    )
    assert missing.status_code == 201, missing.text
    failed_profile = client.post(
        f"{base}/datasets/{missing.json()['id']}/profile"
    )
    assert failed_profile.status_code == 422, failed_profile.text
    assert failed_profile.json()["error"]["code"] == "DATASET_PROFILE_FAILED"
    assert "not found" in failed_profile.json()["error"]["details"][0]["reason"]
    dataset = client.get(f"{base}/datasets/{missing.json()['id']}")
    assert dataset.json()["status"] == "error"

    bad_connection = client.post(
        f"{base}/connections",
        json={
            "name": "Broken CSV",
            "type": "csv",
            "config": {
                "basePath": str(csv_context.path.parent),
                "testPath": "missing.csv",
            },
        },
    )
    assert bad_connection.status_code == 201, bad_connection.text
    failed_test = client.post(
        f"{base}/connections/{bad_connection.json()['id']}/test"
    )
    assert failed_test.status_code == 422, failed_test.text
    assert failed_test.json()["error"]["code"] == "CONNECTION_TEST_FAILED"
    assert "not found" in failed_test.json()["error"]["details"][0]["reason"]
