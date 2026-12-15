"""API surface tests for fine-grained resource versions (D7)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_resource_version_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.resource_version_service import ResourceVersionEntry

PROJECT_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def list_versions(self, project_id, kind, api_name, principal):
        self.calls["list"] = (project_id, kind, api_name)
        return (
            ResourceVersionEntry(
                version=2,
                revision=3,
                status="published",
                published_at=datetime(2026, 12, 16, tzinfo=UTC),
                found=True,
                config={"apiName": api_name},
            ),
        )

    def diff_versions(self, project_id, kind, api_name, from_version, to_version, principal):
        self.calls["diff"] = (from_version, to_version)
        return {
            "kind": kind,
            "apiName": api_name,
            "fromVersion": from_version,
            "toVersion": to_version,
            "changes": [{"path": "effects[0].title", "changeType": "changed"}],
            "before": {"apiName": api_name},
            "after": {"apiName": api_name},
        }

    def rollback(self, project_id, kind, api_name, version, expected_revision, principal):
        self.calls["rollback"] = (version, expected_revision)
        return {
            "kind": kind,
            "apiName": api_name,
            "rolledBackFromVersion": version,
            "draftVersion": 3,
            "revision": 4,
            "resource": {"apiName": api_name},
        }


def test_resource_version_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="rv-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_resource_version_service] = lambda: service
    base = f"/api/v1/projects/{PROJECT_ID}/resource-versions/automations/refundWatch"

    listed = client.get(base)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["version"] == 2
    diffed = client.post(f"{base}/diff", json={"from_version": 1, "to_version": 2})
    assert diffed.status_code == 200
    assert diffed.json()["changes"][0]["changeType"] == "changed"
    rolled = client.post(f"{base}/rollback", json={"version": 1, "expected_revision": 3})
    assert rolled.status_code == 200
    assert rolled.json()["revision"] == 4
    assert service.calls["rollback"] == (1, 3)


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/resource-versions/{kind}/{api_name}" in paths
