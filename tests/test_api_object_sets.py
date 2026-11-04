"""Saved object set API endpoint tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_set_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_service import ObjectPage, ObjectView
from odp_db.object_set_service import ObjectSetRun, ObjectSetView


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="object-set-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _view(project_id: uuid.UUID) -> ObjectSetView:
    now = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
    return ObjectSetView(
        id=uuid.uuid4(),
        project_id=project_id,
        api_name="active_suppliers",
        display_name="Active suppliers",
        description="Saved view",
        object_type="Supplier",
        definition={
            "query": "",
            "filters": [{"property": "status", "operator": "eq", "value": "active"}],
            "sorts": [{"property": "leadTimeDays", "direction": "desc"}],
            "columns": ["status", "leadTimeDays"],
        },
        revision=1,
        created_by="tester",
        updated_by="tester",
        created_at=now,
        updated_at=now,
    )


def _object_view(project_id: uuid.UUID) -> ObjectView:
    now = datetime(2026, 11, 4, 12, 0, tzinfo=UTC)
    return ObjectView(
        id=uuid.uuid4(),
        object_type="Supplier",
        primary_key="SUP-1",
        title="Supplier 1",
        data={"supplierId": "SUP-1", "name": "Supplier 1", "status": "active"},
        revision=1,
        deleted_at=None,
        created_at=now,
        updated_at=now,
    )


def test_list_object_sets_filters_by_object_type(client: TestClient) -> None:
    project_id = uuid.uuid4()
    view = _view(project_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def list_object_sets(
            self,
            requested_project_id: uuid.UUID,
            principal: Principal,
            *,
            object_type: str | None = None,
        ) -> tuple[ObjectSetView, ...]:
            calls.update(
                project_id=requested_project_id,
                principal=principal,
                object_type=object_type,
            )
            return (view,)

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/object-sets",
        params={"objectType": "Supplier"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["items"][0]["apiName"] == "active_suppliers"
    assert payload["items"][0]["definition"]["filters"] == [
        {"property": "status", "operator": "eq", "value": "active"}
    ]
    assert payload["items"][0]["objectType"] == "Supplier"
    assert calls["project_id"] == project_id
    assert calls["object_type"] == "Supplier"


def test_create_object_set_forwards_definition_and_sets_etag(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    view = _view(project_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def create_object_set(
            self,
            requested_project_id: uuid.UUID,
            *,
            api_name: str | None,
            display_name: str,
            description: str | None,
            object_type: str,
            definition: dict[str, Any],
            principal: Principal,
        ) -> ObjectSetView:
            calls.update(
                project_id=requested_project_id,
                api_name=api_name,
                display_name=display_name,
                description=description,
                object_type=object_type,
                definition=definition,
                principal=principal,
            )
            return view

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/object-sets",
        json={
            "apiName": "active_suppliers",
            "displayName": "Active suppliers",
            "description": "Saved view",
            "objectType": "Supplier",
            "definition": {
                "query": "",
                "filters": [
                    {"property": "status", "operator": "eq", "value": "active"}
                ],
                "sorts": [{"property": "leadTimeDays", "direction": "desc"}],
                "columns": ["status", "leadTimeDays"],
            },
        },
    )

    assert response.status_code == 201, response.text
    assert response.headers["ETag"] == '"1"'
    payload = response.json()
    assert payload["apiName"] == "active_suppliers"
    assert calls["api_name"] == "active_suppliers"
    assert calls["display_name"] == "Active suppliers"
    assert calls["object_type"] == "Supplier"
    assert calls["definition"]["filters"] == [
        {"property": "status", "operator": "eq", "value": "active"}
    ]


def test_get_object_set_sets_etag(client: TestClient) -> None:
    project_id = uuid.uuid4()
    view = _view(project_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def get_object_set(
            self,
            requested_project_id: uuid.UUID,
            object_set_id: uuid.UUID,
            principal: Principal,
        ) -> ObjectSetView:
            calls.update(
                project_id=requested_project_id,
                object_set_id=object_set_id,
                principal=principal,
            )
            return view

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{project_id}/object-sets/{view.id}")

    assert response.status_code == 200, response.text
    assert response.headers["ETag"] == '"1"'
    assert calls["object_set_id"] == view.id


def test_update_object_set_requires_if_match_and_forwards_revision(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    view = _view(project_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def update_object_set(
            self,
            requested_project_id: uuid.UUID,
            object_set_id: uuid.UUID,
            *,
            display_name: str,
            description: str | None,
            object_type: str,
            definition: dict[str, Any],
            expected_revision: int,
            principal: Principal,
        ) -> ObjectSetView:
            calls.update(
                project_id=requested_project_id,
                object_set_id=object_set_id,
                display_name=display_name,
                description=description,
                object_type=object_type,
                definition=definition,
                expected_revision=expected_revision,
                principal=principal,
            )
            return view

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    missing = client.put(
        f"/api/v1/projects/{project_id}/object-sets/{view.id}",
        json={
            "displayName": "Active suppliers",
            "objectType": "Supplier",
            "definition": {"query": "", "filters": [], "sorts": [], "columns": []},
        },
    )
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "IF_MATCH_REQUIRED"

    response = client.put(
        f"/api/v1/projects/{project_id}/object-sets/{view.id}",
        headers={"If-Match": '"3"'},
        json={
            "displayName": "Active suppliers",
            "description": None,
            "objectType": "Supplier",
            "definition": {
                "query": "supplier",
                "filters": [],
                "sorts": [],
                "columns": ["status"],
            },
        },
    )

    assert response.status_code == 200, response.text
    assert response.headers["ETag"] == '"1"'
    assert calls["project_id"] == project_id
    assert calls["object_set_id"] == view.id
    assert calls["expected_revision"] == 3
    assert calls["display_name"] == "Active suppliers"
    assert calls["definition"]["query"] == "supplier"
    assert calls["definition"]["columns"] == ["status"]


def test_delete_object_set_returns_204_and_forwards_revision(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    object_set_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def delete_object_set(
            self,
            requested_project_id: uuid.UUID,
            requested_object_set_id: uuid.UUID,
            *,
            expected_revision: int,
            principal: Principal,
        ) -> None:
            calls.update(
                project_id=requested_project_id,
                object_set_id=requested_object_set_id,
                expected_revision=expected_revision,
                principal=principal,
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    response = client.delete(
        f"/api/v1/projects/{project_id}/object-sets/{object_set_id}",
        headers={"If-Match": '"2"'},
    )

    assert response.status_code == 204
    assert calls["project_id"] == project_id
    assert calls["object_set_id"] == object_set_id
    assert calls["expected_revision"] == 2


def test_run_object_set_forwards_pagination_and_returns_objects(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    view = _view(project_id)
    item = _object_view(project_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def run_object_set(
            self,
            requested_project_id: uuid.UUID,
            object_set_id: uuid.UUID,
            principal: Principal,
            *,
            limit: int,
            offset: int,
        ) -> ObjectSetRun:
            calls.update(
                project_id=requested_project_id,
                object_set_id=object_set_id,
                principal=principal,
                limit=limit,
                offset=offset,
            )
            return ObjectSetRun(
                object_set=view,
                page=ObjectPage(
                    items=(item,),
                    total=7,
                    limit=limit,
                    offset=offset,
                ),
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_set_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/object-sets/{view.id}/run",
        params={"limit": 10, "offset": 3},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectSet"]["apiName"] == "active_suppliers"
    assert payload["total"] == 7
    assert payload["limit"] == 10
    assert payload["offset"] == 3
    assert payload["items"][0]["primaryKey"] == "SUP-1"
    assert calls["limit"] == 10
    assert calls["offset"] == 3


def test_run_object_set_validates_page_size(client: TestClient) -> None:
    project_id = uuid.uuid4()
    object_set_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = _principal

    response = client.get(
        f"/api/v1/projects/{project_id}/object-sets/{object_set_id}/run",
        params={"limit": 0},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_create_object_set_validates_operator(client: TestClient) -> None:
    project_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = _principal

    response = client.post(
        f"/api/v1/projects/{project_id}/object-sets",
        json={
            "displayName": "Bad",
            "objectType": "Supplier",
            "definition": {
                "filters": [{"property": "status", "operator": "like", "value": "x"}]
            },
        },
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_object_set_routes_are_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    paths = schema["paths"]
    base = "/api/v1/projects/{project_id}/object-sets"
    assert "get" in paths[base]
    assert "post" in paths[base]
    assert "get" in paths[f"{base}/{{object_set_id}}"]
    assert "put" in paths[f"{base}/{{object_set_id}}"]
    assert "delete" in paths[f"{base}/{{object_set_id}}"]
    assert "get" in paths[f"{base}/{{object_set_id}}/run"]
