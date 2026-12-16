"""API surface tests for object history endpoints (D8)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_history_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_history_service import ObjectSnapshot

PROJECT_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _snapshot(revision: int) -> ObjectSnapshot:
    return ObjectSnapshot(
        revision=revision,
        event_type="object.updated",
        actor_type="development",
        actor_id=None,
        created_at=datetime(2026, 12, 16, 10, 0, tzinfo=UTC),
        data={"reason": "old"},
        title="RF-1",
        deleted_at=None,
    )


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def list_snapshots(self, project_id, object_type, primary_key, principal, **kwargs):
        self.calls["list"] = kwargs
        return 1, (_snapshot(1),)

    def snapshot_at(self, project_id, object_type, primary_key, principal, **kwargs):
        self.calls["at"] = kwargs
        return {
            "snapshot": _snapshot(1).to_dict(),
            "currentRevision": 3,
            "changes": [{"path": "reason", "changeType": "changed"}],
        }

    def export(self, project_id, object_type, primary_key, principal, **kwargs):
        self.calls["export"] = kwargs
        return "revision,eventType\n1,object.updated\n" if kwargs["format"] == "csv" else "[]"


def test_history_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="history-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_object_history_service] = lambda: service
    base = f"/api/v1/projects/{PROJECT_ID}/objects/Refund/RF-1/history"

    listed = client.get(base)
    assert listed.status_code == 200 and listed.json()["total"] == 1
    assert listed.json()["items"][0]["revision"] == 1
    snap = client.get(f"{base}/snapshot", params={"revision": 1})
    assert snap.status_code == 200
    assert snap.json()["currentRevision"] == 3
    exported = client.get(f"{base}/export", params={"format": "csv"})
    assert exported.status_code == 200
    assert "text/csv" in exported.headers["content-type"]
    assert service.calls["export"]["format"] == "csv"


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/history" in paths
