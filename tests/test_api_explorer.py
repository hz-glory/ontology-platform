"""API contract for config-generated object explorer panels."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_object_explorer_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def list_panels(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        return [
            {"apiName": "ordersByStatus", "panelType": "chart"},
            {"apiName": "orderStatusByTier", "panelType": "pivot"},
        ]

    def chart(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        return {"apiName": name, "points": [{"label": "draft", "value": 3}]}

    def pivot(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        return {
            "apiName": name,
            "rowKeys": ["draft"],
            "columnKeys": ["low"],
            "cells": {"draft": {"low": 2}},
        }

    def compare(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        return {"apiName": name, "summary": {"added": 1, "removed": 0, "changed": 0}}


def test_explorer_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_object_explorer_service] = lambda: FakeService()

    panels = client.get(f"/api/v1/projects/{PROJECT_ID}/explorer/panels")
    assert panels.status_code == 200
    assert panels.json()["items"][0]["apiName"] == "ordersByStatus"

    chart = client.get(f"/api/v1/projects/{PROJECT_ID}/explorer/charts/ordersByStatus")
    assert chart.status_code == 200
    assert chart.json()["points"][0]["value"] == 3

    pivot = client.get(f"/api/v1/projects/{PROJECT_ID}/explorer/pivots/orderStatusByTier")
    assert pivot.status_code == 200
    assert pivot.json()["cells"]["draft"]["low"] == 2

    compare = client.get(f"/api/v1/projects/{PROJECT_ID}/explorer/compare/orderSetDiff")
    assert compare.status_code == 200
    assert compare.json()["summary"]["added"] == 1
