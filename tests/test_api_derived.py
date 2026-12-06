"""API contract for materialized derived refresh (R1 v2)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_derived_materialization_service, get_principal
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
    def refresh_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
    ) -> dict[str, object]:
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "revision": 4,
            "values": {"supplierLeadTime": 15.0},
        }


def test_derived_refresh_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_derived_materialization_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/derived/refresh"
        "?objectType=Supplier&primaryKey=S-1"
    )
    assert response.status_code == 200
    assert response.json()["values"]["supplierLeadTime"] == 15.0
