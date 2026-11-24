"""API contract tests for export job endpoints (P1-9b)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_export_service, get_principal
from odp_api.main import app
from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role
from odp_db.export_service import ExportArtifactMissing, ExportNotFound

TENANT_ID = uuid.uuid4()
PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="export-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=TENANT_ID,
    )


def _job(**overrides: Any) -> SimpleNamespace:
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "tenant_id": TENANT_ID,
        "project_id": PROJECT_ID,
        "scope": "project",
        "status": "queued",
        "requested_by": "export-api-test",
        "artifact_name": None,
        "stats_json": {},
        "error": None,
        "started_at": None,
        "finished_at": None,
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeService:
    def __init__(self, job: SimpleNamespace, *, project: SimpleNamespace | None = None) -> None:
        self.job = job
        self.project = project or SimpleNamespace(id=PROJECT_ID, tenant_id=TENANT_ID)
        self.session = SimpleNamespace(
            scalar=lambda _statement: self.project
        )

    def create_project_export(self, project_id: uuid.UUID, principal: Principal):
        return self.job

    def create_tenant_export(self, tenant_id: uuid.UUID, principal: Principal):
        return self.job

    def get_export(
        self, tenant_id: uuid.UUID, export_id: uuid.UUID, principal: Principal
    ):
        if self.job.tenant_id != tenant_id:
            raise ExportNotFound(export_id)
        return self.job

    def list_exports(self, tenant_id: uuid.UUID, principal: Principal):
        return [self.job]

    def artifact_path(self, job: SimpleNamespace) -> Path:
        raise ExportArtifactMissing(job.id)


def test_create_project_export_returns_accepted_job(client: TestClient) -> None:
    job = _job()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_export_service] = lambda: FakeService(job)

    response = client.post(f"/api/v1/projects/{PROJECT_ID}/export")

    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "queued"
    assert payload["scope"] == "project"
    assert payload["id"] == str(job.id)


def test_create_export_requires_manager_role(client: TestClient) -> None:
    class DeniedService(FakeService):
        def create_project_export(self, project_id, principal):
            raise AuthorizationError("export requires owner or admin")

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_export_service] = lambda: DeniedService(_job())

    response = client.post(f"/api/v1/projects/{PROJECT_ID}/export")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_tenant_exports_status_and_list(client: TestClient) -> None:
    job = _job(scope="tenant", project_id=None, status="completed")
    app.dependency_overrides[get_principal] = lambda: _principal(Role.ADMIN)
    app.dependency_overrides[get_export_service] = lambda: FakeService(job)

    listed = client.get(f"/api/v1/tenants/{TENANT_ID}/exports")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["scope"] == "tenant"

    status = client.get(f"/api/v1/tenants/{TENANT_ID}/exports/{job.id}")
    assert status.status_code == 200
    assert status.json()["status"] == "completed"


def test_project_export_download_requires_artifact(client: TestClient) -> None:
    job = _job(status="completed", artifact_name="missing.zip")
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_export_service] = lambda: FakeService(job)

    response = client.get(
        f"/api/v1/projects/{PROJECT_ID}/exports/{job.id}/download"
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "EXPORT_ARTIFACT_MISSING"


def test_project_export_rejects_foreign_project_job(client: TestClient) -> None:
    job = _job(project_id=uuid.uuid4())
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_export_service] = lambda: FakeService(job)

    response = client.get(f"/api/v1/projects/{PROJECT_ID}/exports/{job.id}")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "EXPORT_NOT_FOUND"
