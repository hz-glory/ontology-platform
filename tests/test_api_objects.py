from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_service import (
    HumanSessionRequired,
    ObjectAuditView,
    ObjectFilter,
    ObjectLinkPage,
    ObjectLinkView,
    ObjectPage,
    ObjectRevisionConflict,
    ObjectSort,
    ObjectSummary,
    ObjectView,
)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=uuid.uuid4(),
    )


def _view(**overrides: Any) -> ObjectView:
    now = datetime(2026, 10, 28, 10, 0, tzinfo=UTC)
    values: dict[str, Any] = {
        "id": uuid.uuid4(),
        "object_type": "Order",
        "primary_key": "O-1",
        "title": "ORD-1001",
        "data": {"orderId": "O-1", "orderNumber": "ORD-1001"},
        "revision": 1,
        "deleted_at": None,
        "created_at": now,
        "updated_at": now,
    }
    values.update(overrides)
    return ObjectView(**values)


def test_object_response_exposes_masked_fields(client: TestClient) -> None:
    class FakeService:
        def get_object(self, *args: Any, **kwargs: Any) -> ObjectView:
            return _view(masked_fields=("totalAmount",))

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1")

    assert response.status_code == 200
    assert response.json()["maskedFields"] == ["totalAmount"]


def test_create_requires_idempotency_key(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order",
        json={"data": {"orderId": "O-1"}},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_create_returns_object_and_etag(client: TestClient) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def create_object(
            self,
            requested_project_id: uuid.UUID,
            object_type: str,
            data: dict[str, Any],
            principal: Principal,
            *,
            idempotency_key: str,
        ) -> ObjectView:
            calls.update(
                project_id=requested_project_id,
                object_type=object_type,
                data=data,
                idempotency_key=idempotency_key,
            )
            return _view()

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/objects/Order",
        json={"data": {"orderId": "O-1"}},
        headers={"Idempotency-Key": "idem-1"},
    )

    assert response.status_code == 201
    assert response.headers["ETag"] == '"1"'
    payload = response.json()
    assert payload["objectType"] == "Order"
    assert payload["primaryKey"] == "O-1"
    assert payload["revision"] == 1
    assert calls == {
        "project_id": project_id,
        "object_type": "Order",
        "data": {"orderId": "O-1"},
        "idempotency_key": "idem-1",
    }


def test_update_requires_if_match_before_service_call(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.patch(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1",
        json={"data": {"status": "submitted"}},
        headers={"Idempotency-Key": "idem-2"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IF_MATCH_REQUIRED"


def test_update_maps_revision_conflict(client: TestClient) -> None:
    class ConflictService:
        def update_object(self, *args: Any, **kwargs: Any) -> ObjectView:
            raise ObjectRevisionConflict(1, 2)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_object_service] = lambda: ConflictService()

    response = client.patch(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1",
        json={"data": {"status": "submitted"}},
        headers={"If-Match": '"1"', "Idempotency-Key": "idem-3"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "VERSION_CONFLICT"
    assert response.json()["error"]["details"] == [{"expectedRevision": 1, "actualRevision": 2}]


def test_archive_rejects_non_human_principal(client: TestClient) -> None:
    class RejectService:
        def archive_object(self, *args: Any, **kwargs: Any) -> ObjectView:
            raise HumanSessionRequired()

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_object_service] = lambda: RejectService()

    response = client.delete(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1",
        headers={"If-Match": '"1"', "Idempotency-Key": "idem-4"},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "HUMAN_SESSION_REQUIRED"


def test_list_objects_forwards_pagination_search_filters_and_sort(client: TestClient) -> None:
    captured: dict[str, Any] = {}
    item = _view()

    class FakeService:
        def list_objects(self, *args: Any, **kwargs: Any) -> ObjectPage:
            captured["args"] = args
            captured["kwargs"] = kwargs
            return ObjectPage(items=(item,), total=1, limit=10, offset=5)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order",
        params=[
            ("limit", "10"),
            ("offset", "5"),
            ("q", "ORD"),
            ("filter", "status:eq:draft"),
            ("sort", "orderNumber:asc"),
        ],
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["items"][0]["title"] == "ORD-1001"
    assert captured["kwargs"] == {
        "limit": 10,
        "offset": 5,
        "query": "ORD",
        "filters": (ObjectFilter("status", "eq", "draft"),),
        "sorts": (ObjectSort("orderNumber", "asc"),),
        "include_archived": False,
    }


def test_restore_endpoint_forwards_revision_and_idempotency(client: TestClient) -> None:
    captured: dict[str, Any] = {}
    view = _view(revision=4)

    class FakeService:
        def restore_object(self, *args: Any, **kwargs: Any) -> ObjectView:
            captured["args"] = args
            captured["kwargs"] = kwargs
            return view

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1/restore",
        headers={"If-Match": '"3"', "Idempotency-Key": "restore-key"},
    )

    assert response.status_code == 200
    assert response.json()["revision"] == 4
    assert response.headers["etag"] == '"4"'
    assert captured["args"][3] == 3
    assert captured["kwargs"]["idempotency_key"] == "restore-key"


def test_list_objects_can_include_archived(client: TestClient) -> None:
    captured: dict[str, Any] = {}

    class FakeService:
        def list_objects(self, *args: Any, **kwargs: Any) -> ObjectPage:
            captured.update(kwargs)
            item = _view(deleted_at=datetime(2026, 11, 24, tzinfo=UTC))
            return ObjectPage(items=(item,), total=1, limit=50, offset=0)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order",
        params={"includeArchived": "true"},
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["deletedAt"] is not None
    assert captured["include_archived"] is True


def test_list_objects_rejects_malformed_filter(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: object()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order",
        params={"filter": "status-draft"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_FILTER"


def test_list_links_forwards_direction(client: TestClient) -> None:
    captured: dict[str, Any] = {}

    class FakeService:
        def list_links(self, *args: Any, **kwargs: Any) -> ObjectLinkPage:
            captured["kwargs"] = kwargs
            return ObjectLinkPage(links=(), total=0, limit=50, offset=0)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1/links/OrderSupplier",
        params={"direction": "incoming"},
    )

    assert response.status_code == 200
    assert captured["kwargs"]["direction"] == "incoming"


def test_list_object_audit_returns_timeline(client: TestClient) -> None:
    now = datetime(2026, 10, 28, 10, 0, tzinfo=UTC)
    event = ObjectAuditView(
        id=uuid.uuid4(),
        event_type="object.updated",
        actor_type="development",
        actor_id=uuid.uuid4(),
        before={"status": "draft"},
        after={"status": "submitted"},
        event_metadata={"objectType": "Order", "primaryKey": "O-1"},
        created_at=now,
    )

    class FakeService:
        def list_object_audit(self, *args: Any, **kwargs: Any) -> tuple[ObjectAuditView, ...]:
            assert kwargs == {"limit": 50}
            return (event,)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1/audit",
    )

    assert response.status_code == 200
    payload = response.json()["events"][0]
    assert payload["eventType"] == "object.updated"
    assert payload["actorType"] == "development"
    assert payload["metadata"]["primaryKey"] == "O-1"
    assert payload["before"]["status"] == "draft"


def test_list_links_returns_direction_and_summary(client: TestClient) -> None:
    related = ObjectSummary(
        id=uuid.uuid4(),
        object_type="Supplier",
        primary_key="S-1",
        title="Acme Supply",
        revision=3,
    )
    link = ObjectLinkView(
        link_id=uuid.uuid4(),
        link_type="OrderSupplier",
        direction="outgoing",
        object=related,
    )

    class FakeService:
        def list_links(self, *args: Any, **kwargs: Any) -> ObjectLinkPage:
            return ObjectLinkPage(links=(link,), total=1, limit=50, offset=0)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{uuid.uuid4()}/objects/Order/O-1/links/OrderSupplier")

    assert response.status_code == 200
    payload = response.json()["links"][0]
    assert payload["direction"] == "outgoing"
    assert payload["object"]["objectType"] == "Supplier"


def test_openapi_lists_object_routes(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/v1/projects/{project_id}/objects/{object_type}" in paths
    assert "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}" in paths
    assert (
        "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/links/{link_type}"
        in paths
    )
    assert "/api/v1/projects/{project_id}/objects/{object_type}/{primary_key}/audit" in paths
