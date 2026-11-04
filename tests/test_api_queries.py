"""Query Type API endpoint tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_query_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import ActionParameterView
from odp_db.query_service import QueryContract, QueryResult


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="query-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _contract() -> QueryContract:
    return QueryContract(
        query_type="GetRefundSummary",
        display_name="Get refund summary",
        description="Read-only refund summary.",
        version=3,
        input_schema={
            "type": "object",
            "properties": {"refundId": {"type": "string"}},
            "required": ["refundId"],
            "additionalProperties": False,
        },
        inputs=(
            ActionParameterView(
                name="refundId",
                display_name="Refund ID",
                description=None,
                required=True,
                multiple=False,
                data_type={"type": "string"},
                schema={"type": "string"},
            ),
        ),
        output={
            "type": "struct",
            "fields": {
                "refundId": {"type": "string"},
                "status": {"type": "string"},
            },
        },
        projections={
            "rest": {
                "enabled": True,
                "method": "GET",
                "path": "/refunds/{refundId}/summary",
            }
        },
        language="sql",
        ref=None,
        has_inline_sql=True,
        query_config={"apiName": "GetRefundSummary"},
    )


def _result() -> QueryResult:
    return QueryResult(
        query_type="GetRefundSummary",
        display_name="Get refund summary",
        version=3,
        output={
            "type": "struct",
            "fields": {
                "refundId": {"type": "string"},
                "status": {"type": "string"},
            },
        },
        result={"refundId": "RF-1", "status": "approved"},
        row_count=1,
        truncated=False,
        duration_ms=7,
    )


def test_list_queries_endpoint_returns_contracts(client: TestClient) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def list_queries(
            self,
            requested_project_id: uuid.UUID,
            principal: Principal,
        ) -> tuple[QueryContract, ...]:
            calls.update(project_id=requested_project_id, principal=principal)
            return (_contract(),)

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_query_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{project_id}/queries")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["items"]) == 1
    item = payload["items"][0]
    assert item["queryType"] == "GetRefundSummary"
    assert item["sqlAvailable"] is True
    assert item["implementation"] == {"language": "sql", "ref": None}
    assert item["inputs"][0]["schema"] == {"type": "string"}
    assert calls["project_id"] == project_id


def test_contract_endpoint_returns_output_and_projection(client: TestClient) -> None:
    project_id = uuid.uuid4()

    class FakeService:
        def get_contract(
            self,
            requested_project_id: uuid.UUID,
            query_type: str,
            principal: Principal,
        ) -> QueryContract:
            assert query_type == "GetRefundSummary"
            return _contract()

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_query_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/queries/GetRefundSummary/contract"
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["version"] == 3
    assert payload["inputSchema"]["required"] == ["refundId"]
    assert payload["output"]["fields"]["status"] == {"type": "string"}
    assert payload["projections"]["rest"]["path"] == "/refunds/{refundId}/summary"


def test_run_endpoint_passes_parameters_and_limit(client: TestClient) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def run(
            self,
            requested_project_id: uuid.UUID,
            query_type: str,
            parameters: dict[str, Any],
            principal: Principal,
            *,
            limit: int | None = None,
        ) -> QueryResult:
            calls.update(
                project_id=requested_project_id,
                query_type=query_type,
                parameters=parameters,
                limit=limit,
                principal=principal,
            )
            return _result()

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_query_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/queries/GetRefundSummary/run?limit=1",
        json={"parameters": {"refundId": "RF-1"}},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["queryType"] == "GetRefundSummary"
    assert payload["outputType"] == "struct"
    assert payload["result"] == {"refundId": "RF-1", "status": "approved"}
    assert payload["rowCount"] == 1
    assert payload["truncated"] is False
    assert payload["durationMs"] == 7
    assert calls["query_type"] == "GetRefundSummary"
    assert calls["parameters"] == {"refundId": "RF-1"}
    assert calls["limit"] == 1


def test_query_routes_are_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    paths = schema["paths"]
    assert "/api/v1/projects/{project_id}/queries" in paths
    assert "/api/v1/projects/{project_id}/queries/{query_type}/contract" in paths
    assert "/api/v1/projects/{project_id}/queries/{query_type}/run" in paths
