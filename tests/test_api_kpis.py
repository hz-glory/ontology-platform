"""Project KPI API endpoint tests."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_kpi_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.kpi_service import KPI_DEFINITIONS, KpiValue


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="kpi-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _definition(api_name: str) -> Any:
    return next(item for item in KPI_DEFINITIONS if item.api_name == api_name)


class FakeKpiService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def list_kpis(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[KpiValue, ...]:
        self.calls["list"] = {"project_id": project_id, "principal": principal}
        return (
            KpiValue(
                definition=_definition("otif"),
                value=0.5,
                numerator=2,
                denominator=4,
                sample_size=4,
                available=True,
            ),
            KpiValue(
                definition=_definition("oee"),
                value=0.729,
                numerator=0.729,
                denominator=1.0,
                sample_size=2,
                available=True,
                breakdown={
                    "availability": 0.9,
                    "performance": 0.9,
                    "quality": 0.9,
                },
            ),
        )

    def get_kpi(
        self,
        project_id: uuid.UUID,
        api_name: str,
        principal: Principal,
    ) -> KpiValue:
        self.calls["get"] = {
            "project_id": project_id,
            "api_name": api_name,
            "principal": principal,
        }
        return KpiValue(
            definition=_definition("defect_rate"),
            value=0.025,
            numerator=5,
            denominator=200,
            sample_size=2,
            available=True,
        )


def test_kpi_list_endpoint_returns_camel_case_payload(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeKpiService()
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_kpi_service] = lambda: service

    response = client.get(f"/api/v1/projects/{project_id}/kpis")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert [item["apiName"] for item in payload["kpis"]] == ["otif", "oee"]
    otif = payload["kpis"][0]
    assert otif["displayName"] == "订单按时交付率"
    assert otif["value"] == 0.5
    assert otif["target"] == 0.95
    assert otif["direction"] == "higher"
    assert otif["status"] == "off_target"
    assert otif["objectTypes"] == ["SalesOrder"]
    assert payload["kpis"][1]["breakdown"]["availability"] == 0.9
    assert service.calls["list"]["project_id"] == project_id


def test_kpi_detail_endpoint_forwards_api_name(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeKpiService()
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_kpi_service] = lambda: service

    response = client.get(f"/api/v1/projects/{project_id}/kpis/defect_rate")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["apiName"] == "defect_rate"
    assert payload["value"] == 0.025
    assert payload["status"] == "off_target"
    assert service.calls["get"]["api_name"] == "defect_rate"


def test_kpi_routes_are_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    list_path = "/api/v1/projects/{project_id}/kpis"
    detail_path = "/api/v1/projects/{project_id}/kpis/{api_name}"
    assert list_path in schema["paths"]
    assert detail_path in schema["paths"]
    assert "get" in schema["paths"][list_path]
    assert "get" in schema["paths"][detail_path]
