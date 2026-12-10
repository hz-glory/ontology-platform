"""API contract for read-only multi-source views."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_multi_source_view_service, get_principal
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
    def list_views(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        return [{"apiName": "customerGolden", "objectType": "CustomerCrm"}]

    def records(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        limit: int = 50,
    ) -> dict[str, Any]:
        return {"apiName": name, "items": [{"data": {"tier": "gold"}}]}

    def write_back(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        return {"apiName": name, "created": 1, "updated": 0, "skipped": 0}


def test_multi_source_view_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_multi_source_view_service] = lambda: FakeService()

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/multi-source-views")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["apiName"] == "customerGolden"

    records = client.get(
        f"/api/v1/projects/{PROJECT_ID}/multi-source-views/customerGolden/records"
    )
    assert records.status_code == 200
    assert records.json()["items"][0]["data"]["tier"] == "gold"

    written = client.post(
        f"/api/v1/projects/{PROJECT_ID}/multi-source-views/customerGolden/write-back"
    )
    assert written.status_code == 200
    assert written.json()["created"] == 1
