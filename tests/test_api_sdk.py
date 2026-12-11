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
    def generate(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: str,
        version: int | None = None,
    ) -> str:
        return f"// SDK {language} v{version or 1} for {project_id}"

    def generate_package(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: str,
        version: int | None = None,
    ) -> tuple[str, bytes]:
        return f"odp-sdk-v{version or 1}-{language}", b"PK-test-archive"

    def list_versions(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, object]]:
        return [{"version": 1, "sdkVersion": "0.1.1"}]

    def distribution_manifest(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: str,
        version: int | None = None,
    ) -> dict[str, object]:
        return {"name": "odp-osdk", "registry": language, "sdkVersion": "0.1.1"}

    def create_subscription(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        version: int,
        channel: str,
    ) -> dict[str, object]:
        return {"id": "sub-1", "version": version, "channel": channel}

    def list_subscriptions(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, object]]:
        return [{"id": "sub-1", "version": 1, "channel": "customer-prod"}]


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

    versions = client.get(f"/api/v1/projects/{PROJECT_ID}/sdk/versions")
    assert versions.status_code == 200
    assert versions.json()["items"][0]["version"] == 1

    distribution = client.get(
        f"/api/v1/projects/{PROJECT_ID}/sdk/distribution?language=python&version=1"
    )
    assert distribution.status_code == 200
    assert distribution.json()["registry"] == "python"

    subscription = client.post(
        f"/api/v1/projects/{PROJECT_ID}/sdk/subscriptions",
        json={"version": 1, "channel": "customer-prod"},
    )
    assert subscription.status_code == 200
    assert subscription.json()["channel"] == "customer-prod"

    subscriptions = client.get(f"/api/v1/projects/{PROJECT_ID}/sdk/subscriptions")
    assert subscriptions.status_code == 200
    assert subscriptions.json()["items"][0]["id"] == "sub-1"
