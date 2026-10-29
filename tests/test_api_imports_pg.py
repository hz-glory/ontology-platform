from __future__ import annotations

import csv
import io
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_import_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.storage import LocalObjectStorage
from odp_db.import_service import ImportService
from odp_db.models import Project, Tenant
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL import API tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

ORDER_COLUMNS = [
    "orderId",
    "orderNumber",
    "status",
    "supplierId",
    "totalAmount",
    "createdAt",
]


@dataclass(frozen=True, slots=True)
class ImportApiContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal
    storage: LocalObjectStorage
    session_factory: sessionmaker[Session]


def _engine_or_skip() -> Engine:
    if _engine is None:
        pytest.skip("set ODP_TEST_DATABASE_URL to run PostgreSQL import API tests")
    return _engine


def _require_import_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        if not inspect(connection).has_table("import_jobs"):
            pytest.skip("import migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(
            text(
                "DELETE FROM job_queue WHERE payload->>'importJobId' IN "
                "(SELECT id::text FROM import_jobs WHERE tenant_id = :tenant_id)"
            ),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )


@pytest.fixture()
def import_api(tmp_path: Path) -> Iterator[ImportApiContext]:
    _require_import_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
        class_=Session,
    )
    tenant_id = uuid.uuid4()
    with session_factory() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"imp-api-{uuid.uuid4().hex[:10]}",
                name="Import API Test Tenant",
            )
        )
        session.flush()
        project = Project(
            tenant_id=tenant_id,
            slug="retail-supply-chain",
            name="Import API Test Project",
        )
        session.add(project)
        session.flush()
        project_id = project.id
        session.commit()

    principal = Principal(
        subject="import-api-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    storage = LocalObjectStorage(tmp_path / "imports")

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    def override_import_service() -> Iterator[ImportService]:
        session = session_factory()
        try:
            yield ImportService(session, storage=storage)
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: principal
    app.dependency_overrides[get_import_service] = override_import_service
    client = TestClient(app)
    try:
        install = client.post(
            f"/api/v1/projects/{project_id}/ontology/install-template",
            json={"template": "retail-supply-chain"},
        )
        assert install.status_code == 200, install.text
        revision = install.json()["draft"]["revision"]
        publish = client.post(
            f"/api/v1/projects/{project_id}/ontology/draft/publish",
            headers={"If-Match": f'"{revision}"'},
        )
        assert publish.status_code == 200, publish.text

        yield ImportApiContext(
            client=client,
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
            storage=storage,
            session_factory=session_factory,
        )
    finally:
        client.close()
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_principal, None)
        app.dependency_overrides.pop(get_import_service, None)
        _cleanup_tenant(tenant_id)


def _csv(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=ORDER_COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


def _order(primary_key: str, number: str, *, status: str = "draft") -> dict[str, str]:
    return {
        "orderId": primary_key,
        "orderNumber": number,
        "status": status,
        "supplierId": "",
        "totalAmount": '{"amount": "120.00", "currency": "CNY"}',
        "createdAt": "2026-10-29T10:00:00Z",
    }


def _mapping() -> str:
    import json

    return json.dumps({column: column for column in ORDER_COLUMNS})


def _upload(context: ImportApiContext, content: bytes) -> dict[str, str]:
    return {
        "files": {"file": ("orders.csv", content, "text/csv")},
        "data": {"objectType": "Order", "mapping": _mapping()},
    }


def test_multipart_preview_create_execute_and_download(import_api: ImportApiContext) -> None:
    base = f"/api/v1/projects/{import_api.project_id}/imports"
    content = _csv(
        [
            _order("O-1", "ORD-1001"),
            _order("O-2", "ORD-1002", status="nope"),
        ]
    )
    upload = _upload(import_api, content)

    preview = import_api.client.post(f"{base}/preview", **upload)
    assert preview.status_code == 200, preview.text
    preview_payload = preview.json()
    assert preview_payload["totalRows"] == 2
    assert preview_payload["mapping"]["orderId"] == "orderId"
    assert preview_payload["rows"][0]["values"]["orderId"] == "O-1"
    assert any(
        issue["code"] == "INVALID_ENUM" for issue in preview_payload["rows"][1]["issues"]
    )

    created = import_api.client.post(base, **upload)
    assert created.status_code == 202, created.text
    payload = created.json()
    assert payload["status"] == "queued"
    assert payload["objectType"] == "Order"
    assert payload["rowCount"] == 2
    import_id = payload["id"]

    with import_api.session_factory() as session:
        ImportService(session, storage=import_api.storage).run_import(uuid.UUID(import_id))

    detail = import_api.client.get(f"{base}/{import_id}")
    assert detail.status_code == 200, detail.text
    job = detail.json()
    assert job["status"] == "partial"
    assert job["stats"]["created"] == 1
    assert job["stats"]["failed"] == 1
    assert job["errorCount"] == 1
    assert job["errors"][0]["rowNumber"] == 2
    assert job["errors"][0]["lineNumber"] == 3
    assert job["filePurgedAt"] is None

    report = import_api.client.get(f"{base}/{import_id}/errors.csv")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/csv")
    assert "INVALID_ENUM" in report.text

    other_project = import_api.client.get(f"{base.replace(str(import_api.project_id), str(uuid.uuid4()))}/{import_id}")
    assert other_project.status_code == 404
    assert other_project.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_cancel_queued_import_and_invalid_mapping(import_api: ImportApiContext) -> None:
    base = f"/api/v1/projects/{import_api.project_id}/imports"
    upload = _upload(import_api, _csv([_order("O-1", "ORD-1001")]))

    invalid = import_api.client.post(
        f"{base}/preview",
        files=upload["files"],
        data={"objectType": "Order", "mapping": '{"orderId": "orderId"}'},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "IMPORT_MAPPING_INVALID"

    created = import_api.client.post(base, **upload)
    assert created.status_code == 202, created.text
    import_id = created.json()["id"]

    cancelled = import_api.client.post(f"{base}/{import_id}/cancel")
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    conflict = import_api.client.post(f"{base}/{import_id}/cancel")
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IMPORT_NOT_CANCELLABLE"


def test_non_csv_upload_is_rejected(import_api: ImportApiContext) -> None:
    base = f"/api/v1/projects/{import_api.project_id}/imports/preview"

    response = import_api.client.post(
        base,
        files={"file": ("orders.txt", b"orderId\nO-1\n", "text/plain")},
        data={"objectType": "Order", "mapping": _mapping()},
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IMPORT_INVALID_FILE"
