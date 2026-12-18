"""API surface test for ontology A/B evaluation (E4)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_eval_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def run(self, project_id, principal):
        return {
            "projectId": str(project_id),
            "cases": [
                {
                    "id": "c1",
                    "question": "q",
                    "expectedPages": [],
                    "expectedConcepts": [],
                    "baseline": [],
                    "grounded": [],
                    "baselineScore": 0.0,
                    "groundedScore": 1.0,
                    "delta": 1.0,
                    "status": "improved",
                }
            ],
            "baselineScore": 0.0,
            "groundedScore": 1.0,
            "delta": 1.0,
            "improved": ["c1"],
            "regressed": [],
            "passed": True,
            "note": "note",
        }


def test_eval_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="eval-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_ontology_eval_service] = lambda: FakeService()
    response = client.post(f"/api/v1/projects/{PROJECT_ID}/ontology-eval", json={"cases": []})
    assert response.status_code == 200
    assert response.json()["groundedScore"] == 1.0
    assert response.json()["improved"] == ["c1"]


def test_new_route_is_published_in_openapi(client: TestClient) -> None:
    assert "/api/v1/projects/{project_id}/ontology-eval" in app.openapi()["paths"]
