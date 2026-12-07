"""API contract for generated SDK downloads (R4-3)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_sdk_service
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
    def generate(self, project_id: uuid.UUID, principal: Principal, *, language: str) -> str:
        return f"// SDK {language} for {project_id}"

    def generate_package(
        self, project_id: uuid.UUID, principal: Principal, *, language: str
    ) -> tuple[str, bytes]:
        return f"odp-sdk-v1-{language}", b"PK-test-archive"


def test_sdk_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_sdk_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{PROJECT_ID}/sdk?language=python")
    assert response.status_code == 200
    assert "SDK python" in response.text

    invalid = client.get(f"/api/v1/projects/{PROJECT_ID}/sdk?language=ruby")
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "INVALID_REQUEST"

    package = client.get(f"/api/v1/projects/{PROJECT_ID}/sdk/package?language=typescript")
    assert package.status_code == 200
    assert package.headers["content-type"].startswith("application/zip")
    assert 'filename="odp-sdk-v1-typescript.zip"' in package.headers["content-disposition"]
    assert package.content == b"PK-test-archive"
