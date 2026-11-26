"""API contract for read-only scenario previews (R3-3)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_scenario_service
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
    def preview(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        object_type: str,
        action_type: str,
        parameters: Any,
        filters: Any,
        limit: int,
    ) -> dict[str, Any]:
        return {
            "objectType": object_type,
            "actionType": action_type,
            "matched": 1,
            "scenarios": [
                {"primaryKey": "RF-1", "title": "REF-1001", "impact": {"objects": []}}
            ],
        }


def test_scenario_preview_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_scenario_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{PROJECT_ID}/scenarios/preview",
        json={
            "objectType": "Refund",
            "actionType": "ApproveRefundFast",
            "parameters": {"reason": "scenario"},
            "filters": ["status:eq:pending"],
        },
    )
    assert response.status_code == 200
    assert response.json()["matched"] == 1
    assert response.json()["scenarios"][0]["primaryKey"] == "RF-1"
