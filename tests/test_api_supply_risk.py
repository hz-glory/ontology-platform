"""API contracts for supply risk investigation."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_supply_risk_service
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
    app.dependency_overrides[get_supply_risk_service] = lambda: FakeService()


class FakeService:
    def list_incidents(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"id": "inc-1", "primaryKey": "SRI-1", "data": {"status": "open"}}]

    def investigate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "purchaseOrder": {"primaryKey": "PO-1"},
            "supplier": {"primaryKey": "SUP-1"},
            "lines": [],
            "materials": [],
            "inventory": [],
            "products": [],
            "productionOrders": [],
            "salesOrders": [],
            "scorecard": {"purchaseOrderCount": 3},
            "incident": None,
            "delayDays": 21,
            "timeline": [],
            "actions": [],
            "audits": [],
            "checklist": [{"step": "detect", "label": "延迟风险识别", "done": True}],
            "closurePct": 20,
        }


def test_supply_risk_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/supply-risk-incidents")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["primaryKey"] == "SRI-1"

    investigation = client.get(
        f"/api/v1/projects/{PROJECT_ID}/supply-risk-incidents/investigate",
        params={"purchaseOrder": "PO-1"},
    )
    assert investigation.status_code == 200
    assert investigation.json()["supplier"]["primaryKey"] == "SUP-1"
    assert investigation.json()["closurePct"] == 20


def test_investigation_requires_purchase_order(client: TestClient) -> None:
    response = client.get(f"/api/v1/projects/{PROJECT_ID}/supply-risk-incidents/investigate")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
