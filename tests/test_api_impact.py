"""API contract for publish-time impact analysis (R4-1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_impact_service, get_principal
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
    def analyze(self, project_id: uuid.UUID, principal: Principal) -> dict[str, object]:
        return {
            "objectTypes": {"Order": ["promisedDeliveryDate"]},
            "affected": {"actions": [], "views": [], "automations": [], "syncs": []},
        }


def test_impact_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_impact_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{PROJECT_ID}/ontology/impact")
    assert response.status_code == 200
    assert "promisedDeliveryDate" in response.json()["objectTypes"]["Order"]
