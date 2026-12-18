"""API surface test for ontology health (E3)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_health_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def report(self, project_id, principal):
        return {
            "projectId": str(project_id),
            "publishedVersion": 2,
            "summary": {"certifiedPages": 1, "draftPages": 0, "semanticConcepts": 0, "retrievals": 3, "feedback": 1},
            "pages": [
                {
                    "apiName": "revenueDefinition",
                    "displayName": "Revenue",
                    "status": "certified",
                    "citations": 3,
                    "useful": 1,
                    "notUseful": 0,
                }
            ],
            "suggestions": [],
            "note": "usage is not correctness",
        }


def test_health_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="health-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_ontology_health_service] = lambda: FakeService()
    response = client.get(f"/api/v1/projects/{PROJECT_ID}/ontology-health")
    assert response.status_code == 200
    assert response.json()["summary"]["retrievals"] == 3
    assert response.json()["pages"][0]["citations"] == 3


def test_new_route_is_published_in_openapi(client: TestClient) -> None:
    assert "/api/v1/projects/{project_id}/ontology-health" in app.openapi()["paths"]
