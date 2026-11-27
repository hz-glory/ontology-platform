"""API contract for overlay endpoints (R4-6)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_overlay_service, get_principal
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
    def plan(
        self, project_id: uuid.UUID, overlay: dict[str, Any], principal: Principal
    ) -> dict[str, Any]:
        return {"steps": [{"op": "add"}], "count": 1}

    def apply(
        self, project_id: uuid.UUID, overlay: dict[str, Any], principal: Principal
    ) -> dict[str, Any]:
        return {"status": "draft_updated", "revision": 3}


def test_overlay_endpoints(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_overlay_service] = lambda: FakeService()

    body = {"overlay": {"apiVersion": "odp/v1alpha1", "kind": "OntologyOverlay"}}
    planned = client.post(f"/api/v1/projects/{PROJECT_ID}/ontology/overlay/plan", json=body)
    assert planned.status_code == 200
    assert planned.json()["count"] == 1

    applied = client.post(f"/api/v1/projects/{PROJECT_ID}/ontology/overlay/apply", json=body)
    assert applied.status_code == 200
    assert applied.json()["revision"] == 3
