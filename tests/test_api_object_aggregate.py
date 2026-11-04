"""Object aggregation API endpoint tests."""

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
    AggregateMetric,
    ObjectAggregateResult,
    ObjectAggregateRow,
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
        subject="aggregate-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def test_aggregate_endpoint_passes_filters_groups_and_metrics(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def aggregate_objects(
            self,
            requested_project_id: uuid.UUID,
            object_type: str,
            principal: Principal,
            *,
            filters: tuple[ObjectFilter, ...],
            group_by: tuple[str, ...],
            metrics: tuple[AggregateMetric, ...],
            limit: int,
            offset: int,
        ) -> ObjectAggregateResult:
            calls.update(
                project_id=requested_project_id,
                object_type=object_type,
                principal=principal,
                filters=filters,
                group_by=group_by,
                metrics=metrics,
                limit=limit,
                offset=offset,
            )
            return ObjectAggregateResult(
                object_type=object_type,
                total=4,
                group_by=group_by,
                metrics=metrics,
                rows=(
                    ObjectAggregateRow(
                        group={"riskTier": "low"},
                        metrics={"count": 1, "averageLeadTime": 10.0},
                    ),
                ),
                limit=limit,
                offset=offset,
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_object_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier/aggregate",
        json={
            "filters": [
                {"property": "status", "operator": "eq", "value": "active"}
            ],
            "groupBy": ["riskTier"],
            "metrics": [
                {"function": "count"},
                {
                    "function": "avg",
                    "property": "leadTimeDays",
                    "alias": "averageLeadTime",
                },
            ],
            "limit": 10,
            "offset": 0,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["objectType"] == "Supplier"
    assert payload["total"] == 4
    assert payload["groupBy"] == ["riskTier"]
    assert payload["metrics"] == [
        {"function": "count", "property": None, "alias": "count"},
        {
            "function": "avg",
            "property": "leadTimeDays",
            "alias": "averageLeadTime",
        },
    ]
    assert payload["rows"] == [
        {
            "group": {"riskTier": "low"},
            "metrics": {"count": 1, "averageLeadTime": 10.0},
        }
    ]
    assert calls["object_type"] == "Supplier"
    assert calls["filters"] == (ObjectFilter("status", "eq", "active"),)
    assert calls["group_by"] == ("riskTier",)
    assert calls["metrics"] == (
        AggregateMetric("count", None, None),
        AggregateMetric("avg", "leadTimeDays", "averageLeadTime"),
    )
    assert calls["limit"] == 10
    assert calls["offset"] == 0


def test_aggregate_endpoint_validates_body(client: TestClient) -> None:
    project_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = _principal

    response = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier/aggregate",
        json={"metrics": [{"function": "median", "property": "leadTimeDays"}]},
    )

    assert response.status_code == 400
    payload = response.json()
    assert payload["error"]["code"] == "INVALID_REQUEST"


def test_aggregate_route_is_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    path = "/api/v1/projects/{project_id}/objects/{object_type}/aggregate"
    assert path in schema["paths"]
    assert "post" in schema["paths"][path]
