"""API contract for function registry and invocation (R2-1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_function_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.functions import FunctionContract
from odp_db.function_service import FunctionCallFailed

PROJECT_ID = uuid.uuid4()
CONTRACT = FunctionContract(
    api_name="doubleValue",
    display_name="翻倍",
    expression="amount * 2",
    parameters=("amount",),
)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def list_functions(self, project_id: uuid.UUID, principal: Principal):
        return (CONTRACT,)

    def call(
        self,
        project_id: uuid.UUID,
        name: str,
        inputs: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        if name != CONTRACT.api_name:
            raise FunctionCallFailed("function not found")
        return {
            "function": name,
            "version": 1,
            "value": inputs.get("amount", 0) * 2,
            "durationMs": 1,
        }


def test_list_and_call_function_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_function_service] = lambda: FakeService()

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/functions")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["apiName"] == "doubleValue"

    called = client.post(
        f"/api/v1/projects/{PROJECT_ID}/functions/doubleValue/call",
        json={"inputs": {"amount": 21}},
    )
    assert called.status_code == 200
    assert called.json()["value"] == 42

    missing = client.post(
        f"/api/v1/projects/{PROJECT_ID}/functions/missing/call",
        json={"inputs": {}},
    )
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "FUNCTION_CALL_FAILED"
