"""API contract for time-series points (R4-5a)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_timeseries_service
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
    def points(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        property_name: str,
        principal: Principal,
        *,
        from_at: str | None = None,
        to_at: str | None = None,
        limit: int = 1000,
    ) -> dict[str, Any]:
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "property": property_name,
            "points": [{"at": "2026-01-01T00:00:00Z", "value": 10}],
            "count": 1,
        }


def test_timeseries_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_timeseries_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{PROJECT_ID}/objects/Order/O-1/timeseries/throughput?from=2026-01-01T00:00:00Z"
    )
    assert response.status_code == 200
    assert response.json()["points"][0]["value"] == 10
