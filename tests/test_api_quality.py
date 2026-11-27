"""API contract for data-quality assessment (R4-4a)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_quality_service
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
    def assess(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 10_000
    ) -> dict[str, object]:
        return {"rules": ["validStatus"], "violations": [], "scanned": 3}


def test_quality_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_quality_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{PROJECT_ID}/quality")
    assert response.status_code == 200
    assert response.json()["scanned"] == 3
