"""API contract for object attachments."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_attachment_service, get_principal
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
    def list(self, project_id: uuid.UUID, object_type: str, primary_key: str, principal: Principal) -> list[dict[str, Any]]:
        return [{"id": "a-1", "filename": "evidence.txt"}]

    def upload(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {"id": "a-1", "filename": "evidence.txt"}

    def download(self, project_id: uuid.UUID, attachment_id: uuid.UUID, principal: Principal) -> tuple[Any, Any]:
        raise AssertionError("not used")

    def delete(self, *args: Any, **kwargs: Any) -> None:
        return None


def test_attachment_list_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test", actor_type=ActorType.DEVELOPMENT, roles=frozenset({Role.VIEWER})
    )
    app.dependency_overrides[get_attachment_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{PROJECT_ID}/objects/Order/O-1/attachments"
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["filename"] == "evidence.txt"
