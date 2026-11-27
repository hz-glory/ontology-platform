"""API contract for event timelines (R4-5b)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_event_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def timeline(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        from_at: str | None = None,
        to_at: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "events": [{"at": "2026-01-03T00:00:00Z", "primaryKey": "R-1"}],
        }


def test_timeline_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_event_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{PROJECT_ID}/objects/Order/O-1/timeline")
    assert response.status_code == 200
    assert response.json()["events"][0]["primaryKey"] == "R-1"
