"""API contracts for quality incident investigation."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_quality_incident_service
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
    app.dependency_overrides[get_quality_incident_service] = lambda: FakeService()


class FakeService:
    def list_incidents(self, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
        return [{"id": "inc-1", "primaryKey": "INC-1", "data": {"status": "open"}}]

    def investigate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {
            "inspection": {"primaryKey": "QI-1"},
            "defects": [],
            "batch": {"primaryKey": "BAT-1"},
            "workOrder": None,
            "machine": None,
            "incident": None,
            "attachments": [],
            "timeline": [],
            "actions": [],
            "audits": [],
            "checklist": [{"step": "detect", "label": "失败检验记录", "done": True}],
            "closurePct": 17,
        }


def test_quality_incident_endpoints(client: TestClient) -> None:
    listed = client.get(f"/api/v1/projects/{PROJECT_ID}/quality-incidents")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["primaryKey"] == "INC-1"

    investigation = client.get(
        f"/api/v1/projects/{PROJECT_ID}/quality-incidents/investigate",
        params={"inspection": "QI-1"},
    )
    assert investigation.status_code == 200
    assert investigation.json()["batch"]["primaryKey"] == "BAT-1"
    assert investigation.json()["closurePct"] == 17


def test_investigation_requires_inspection_parameter(client: TestClient) -> None:
    response = client.get(f"/api/v1/projects/{PROJECT_ID}/quality-incidents/investigate")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
