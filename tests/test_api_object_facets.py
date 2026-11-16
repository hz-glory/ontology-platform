"""Object facet API endpoint tests."""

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
from odp_db.object_service import (
    ObjectFacet,
    ObjectFacetResult,
    ObjectFacetValue,
    ObjectFilter,
)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="facet-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def test_facet_endpoint_forwards_query_filters_and_properties(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def facet_objects(
            self,
            requested_project_id: uuid.UUID,
            object_type: str,
            principal: Principal,
            *,
            query: str | None,
            filters: tuple[ObjectFilter, ...],
            facets: tuple[str, ...],
            limit: int,
        ) -> ObjectFacetResult:
            calls.update(
                project_id=requested_project_id,
                object_type=object_type,
                principal=principal,
                query=query,
                filters=filters,
                facets=facets,
                limit=limit,
            )
            return ObjectFacetResult(
                object_type=object_type,
                total=6,
                facets=(
                    ObjectFacet(
                        property="status",
                        kind="scalar",
                        values=(
                            ObjectFacetValue("active", 4),
                            ObjectFacetValue("suspended", 2),
                        ),
                    ),
                ),
                limit=limit,
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier/facets",
        json={
            "query": "Supplier",
            "filters": [
                {"property": "status", "operator": "eq", "value": "active"}
            ],
            "facets": ["status"],
            "limit": 5,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectType"] == "Supplier"
    assert payload["total"] == 6
    assert payload["limit"] == 5
    assert payload["facets"] == [
        {
            "property": "status",
            "kind": "scalar",
            "values": [
                {
                    "value": "active",
                    "count": 4,
                    "lower": None,
                    "upper": None,
                    "upperInclusive": False,
                },
                {
                    "value": "suspended",
                    "count": 2,
                    "lower": None,
                    "upper": None,
                    "upperInclusive": False,
                },
            ],
        }
    ]
    assert calls["object_type"] == "Supplier"
    assert calls["query"] == "Supplier"
    assert calls["filters"] == (ObjectFilter("status", "eq", "active"),)
    assert calls["facets"] == ("status",)
    assert calls["limit"] == 5


def test_facet_endpoint_validates_body(client: TestClient) -> None:
    project_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = _principal

    response = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier/facets",
        json={"facets": ["status"], "limit": 0},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_facet_route_is_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    path = "/api/v1/projects/{project_id}/objects/{object_type}/facets"
    assert path in schema["paths"]
    assert "post" in schema["paths"][path]
