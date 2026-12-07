"""API contract for protected publish-proposal reviews."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.uuid4()
PROPOSAL_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeOntologyService:
    def approve_protected_proposal(
        self, proposal_id: uuid.UUID, principal: Principal
    ) -> dict[str, object]:
        return {
            "proposalId": str(proposal_id),
            "reviewed": ["ordersProtected"],
            "reviewer": principal.subject,
        }


def test_protected_proposal_review_endpoint(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_ontology_service] = lambda: FakeOntologyService()

    response = client.post(
        f"/api/v1/projects/{PROJECT_ID}/ontology/publish-proposals/{PROPOSAL_ID}/protected-review"
    )
    assert response.status_code == 200
    assert response.json()["reviewed"] == ["ordersProtected"]
