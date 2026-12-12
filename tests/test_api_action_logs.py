"""API contract for the Action Execution Log object projection."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_action_log_object_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()
EXECUTION_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def contract(
        self, project_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        return {"apiName": "ActionExecutionLog", "primaryKey": "executionId"}

    def list_records(self, project_id: uuid.UUID, principal: Principal, **kwargs: Any) -> dict[str, Any]:
        return {
            "objectType": "ActionExecutionLog",
            "items": [{"primaryKey": str(EXECUTION_ID), "data": {"status": "succeeded"}}],
            "total": 1,
        }

    def get(
        self, project_id: uuid.UUID, execution_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        return {"primaryKey": str(execution_id), "data": {"actionType": "Approve"}}

    def aggregate(
        self, project_id: uuid.UUID, principal: Principal, **kwargs: Any
    ) -> dict[str, Any]:
        return {"rows": [{"group": {"actionType": "Approve"}, "metrics": {"value": 3}}]}


def test_action_log_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_action_log_object_service] = lambda: FakeService()

    contract = client.get(f"/api/v1/projects/{PROJECT_ID}/action-logs/contract")
    assert contract.status_code == 200
    assert contract.json()["apiName"] == "ActionExecutionLog"

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/action-logs?limit=10")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    detail = client.get(f"/api/v1/projects/{PROJECT_ID}/action-logs/{EXECUTION_ID}")
    assert detail.status_code == 200
    assert detail.json()["data"]["actionType"] == "Approve"

    aggregated = client.post(
        f"/api/v1/projects/{PROJECT_ID}/action-logs/aggregate",
        json={"groupBy": ["actionType"], "function": "count"},
    )
    assert aggregated.status_code == 200
    assert aggregated.json()["rows"][0]["metrics"]["value"] == 3
