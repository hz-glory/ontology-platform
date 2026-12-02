from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_ontology_service, get_principal
from odp_api.main import app
from odp_core.auth import AuthenticationError, Principal
from odp_core.enums import ActorType, Role
from odp_db.ontology_service import DraftNotFound


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=uuid.uuid4(),
    )


def test_templates_endpoint_lists_builtin_template(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.get("/api/v1/templates")

    assert response.status_code == 200
    templates = {item["name"]: item for item in response.json()["templates"]}
    assert templates["retail-supply-chain"]["counts"]["objectTypes"] == 6
    assert templates["discrete-manufacturing"]["counts"]["objectTypes"] == 32
    assert templates["discrete-manufacturing"]["counts"]["linkTypes"] == 48
    assert templates["discrete-manufacturing"]["counts"]["actionTypes"] == 15


def test_authentication_error_uses_envelope(client: TestClient) -> None:
    def reject() -> Principal:
        raise AuthenticationError("authentication required")

    app.dependency_overrides[get_principal] = reject

    response = client.get("/api/v1/templates", headers={"X-Request-Id": "req_auth"})

    assert response.status_code == 401
    assert response.headers["X-Request-Id"] == "req_auth"
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"
    assert response.json()["error"]["requestId"] == "req_auth"


def test_authorization_error_uses_envelope(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal()

    response = client.get("/api/v1/templates")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    required_roles = response.json()["error"]["details"][0]["requiredRoles"]
    assert set(required_roles) == {role.value for role in Role}


def test_invalid_uuid_uses_request_validation_envelope(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.get("/api/v1/projects/not-a-uuid/ontology/draft")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert response.json()["error"]["details"][0]["path"] == "path.project_id"


def test_domain_not_found_uses_envelope(client: TestClient) -> None:
    project_id = uuid.uuid4()

    class MissingDraftService:
        def get_draft(self, requested_project_id: uuid.UUID, principal: Principal) -> None:
            raise DraftNotFound(requested_project_id)

    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_ontology_service] = lambda: MissingDraftService()

    response = client.get(f"/api/v1/projects/{project_id}/ontology/draft")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DRAFT_NOT_FOUND"
    assert response.json()["error"]["details"] == [{"projectId": str(project_id)}]


def test_if_match_is_required_for_draft_mutation(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.put(f"/api/v1/projects/{uuid.uuid4()}/ontology/draft", json={})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IF_MATCH_REQUIRED"


def test_unknown_route_uses_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_dev_context_requires_development_principal(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)

    response = client.get("/api/v1/dev/context/acme/retail-supply-chain")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DEV_CONTEXT_UNAVAILABLE"


def test_openapi_lists_ontology_routes_and_error_envelope(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    spec = response.json()
    assert "/api/v1/projects/{project_id}/ontology/draft" in spec["paths"]
    assert "/api/v1/projects/{project_id}/object-types" in spec["paths"]
    assert "ErrorEnvelope" in spec["components"]["schemas"]
