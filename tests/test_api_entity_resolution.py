"""API contract for entity resolution (R4-4b)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_entity_resolution_service, get_principal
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
    def list_rules(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, object]]:
        return [{"apiName": "supplierDedupe", "objectType": "Supplier"}]

    def find_duplicates(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, object]:
        return {"apiName": name, "duplicates": []}

    def merge(
        self,
        project_id: uuid.UUID,
        name: str,
        survivor: str,
        duplicates: list[str],
        principal: Principal,
    ) -> dict[str, object]:
        return {"apiName": name, "survivor": survivor, "merged": len(duplicates)}

    def auto_merge(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, object]:
        return {"apiName": name, "evaluated": 2, "merged": 1, "skipped": 1}


def test_entity_resolution_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_entity_resolution_service] = lambda: FakeService()

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/entity-resolution")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["apiName"] == "supplierDedupe"

    duplicates = client.get(
        f"/api/v1/projects/{PROJECT_ID}/entity-resolution/supplierDedupe/duplicates"
    )
    assert duplicates.status_code == 200

    merged = client.post(
        f"/api/v1/projects/{PROJECT_ID}/entity-resolution/supplierDedupe/merge",
        json={"survivor": "S-1", "duplicates": ["S-2"]},
    )
    assert merged.status_code == 200
    assert merged.json()["merged"] == 1

    auto = client.post(
        f"/api/v1/projects/{PROJECT_ID}/entity-resolution/supplierDedupe/auto-merge"
    )
    assert auto.status_code == 200
    assert auto.json()["merged"] == 1
