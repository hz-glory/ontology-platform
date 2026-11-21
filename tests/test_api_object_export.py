"""Object list CSV export route (P0-6)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.object_service import ObjectFilter, ObjectSort


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="export-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def test_object_export_streams_csv_with_active_query(client: TestClient) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def iter_export(
            self,
            requested_project_id: uuid.UUID,
            object_type: str,
            principal: Principal,
            *,
            query: str | None = None,
            filters: tuple[ObjectFilter, ...] = (),
            sorts: tuple[ObjectSort, ...] = (),
            columns: tuple[str, ...] = (),
        ):
            calls.update(
                project_id=requested_project_id,
                object_type=object_type,
                query=query,
                filters=filters,
                sorts=sorts,
                columns=columns,
            )
            return iter(["primaryKey,orderNumber\n", "O-1,ORD-1001\n"])

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/objects/Order/export.csv",
        params=[
            ("q", "needle"),
            ("filter", "status:eq:submitted"),
            ("sort", "orderNumber:desc"),
            ("cols", "orderNumber,status"),
        ],
    )

    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    assert response.text == "primaryKey,orderNumber\nO-1,ORD-1001\n"
    assert calls["project_id"] == project_id
    assert calls["object_type"] == "Order"
    assert calls["query"] == "needle"
    assert calls["filters"] == (ObjectFilter("status", "eq", "submitted"),)
    assert calls["sorts"] == (ObjectSort("orderNumber", "desc"),)
    assert calls["columns"] == ("orderNumber", "status")
