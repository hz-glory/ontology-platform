"""API contract for config-as-code object views (R3-1)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_view_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_view_service import ObjectViewNotFound

PROJECT_ID = uuid.uuid4()
CONFIG = {
    "apiName": "supplierInbox",
    "displayName": "供应商收件箱",
    "objectType": "Supplier",
    "kind": "inbox",
    "columns": ["supplierId", "name"],
    "filters": [],
    "actions": [],
    "linkTypes": [],
}


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def list_views(self, project_id: uuid.UUID, principal: Principal):
        return [dict(CONFIG)]

    def get_view(self, project_id: uuid.UUID, name: str, principal: Principal):
        if name != CONFIG["apiName"]:
            raise ObjectViewNotFound(name)
        return dict(CONFIG)


def test_list_and_get_object_view_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_object_view_service] = lambda: FakeService()

    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/object-views")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["apiName"] == "supplierInbox"

    detail = client.get(f"/api/v1/projects/{PROJECT_ID}/object-views/supplierInbox")
    assert detail.status_code == 200
    assert detail.json()["kind"] == "inbox"

    missing = client.get(f"/api/v1/projects/{PROJECT_ID}/object-views/missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "OBJECT_VIEW_NOT_FOUND"
