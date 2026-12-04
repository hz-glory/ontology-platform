"""API contracts for fulfillment risk investigation."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_fulfillment_risk_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def overrides() -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
    )
    app.dependency_overrides[get_fulfillment_risk_service] = lambda: FakeService()


class FakeService:
    def list_risks(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"id": "risk-1", "primaryKey": "FR-1", "data": {"status": "detected"}}]

    def investigate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "salesOrder": {"primaryKey": "SO-1"},
            "customer": {"primaryKey": "CUS-1"},
            "lines": [],
            "productionOrders": [],
            "workOrders": [],
            "batches": [],
            "inspections": [],
            "defects": [],
            "fulfillment": {"productionOrderCount": 2},
            "risk": None,
            "timeline": [],
            "actions": [],
            "audits": [],
            "checklist": [{"step": "detect", "label": "履约风险识别", "done": False}],
            "closurePct": 0,
        }


def test_fulfillment_risk_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/fulfillment-risks")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["primaryKey"] == "FR-1"

    investigation = client.get(
        f"/api/v1/projects/{PROJECT_ID}/fulfillment-risks/investigate",
        params={"salesOrder": "SO-1"},
    )
    assert investigation.status_code == 200
    assert investigation.json()["customer"]["primaryKey"] == "CUS-1"


def test_investigation_requires_sales_order(client: TestClient) -> None:
    response = client.get(f"/api/v1/projects/{PROJECT_ID}/fulfillment-risks/investigate")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
