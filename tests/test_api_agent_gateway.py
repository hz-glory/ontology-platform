"""API surface test for the governed agent gateway (E6)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_agent_gateway_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

PROJECT_ID = uuid.UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
CLIENT_ID = uuid.UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeGateway:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def register(self, project_id, name, allowed_tools, principal):
        self.calls["register"] = (name, allowed_tools)
        return {
            "clientId": str(CLIENT_ID),
            "name": name,
            "secret": "secret-value-123",
            "allowedTools": allowed_tools,
            "status": "active",
        }

    def list_clients(self, project_id, principal):
        return [
            {
                "clientId": str(CLIENT_ID),
                "name": "external",
                "allowedTools": ["list_object_types"],
                "status": "active",
                "createdBy": "owner",
                "lastUsedAt": None,
                "calls": 2,
                "byTool": {"list_object_types": 2},
            }
        ]

    def invoke(self, project_id, client_id, secret, tool, arguments):
        self.calls["invoke"] = (client_id, secret, tool, arguments)
        return {"items": []}


def test_gateway_endpoints(client: TestClient) -> None:
    service = FakeGateway()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="gateway-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_agent_gateway_service] = lambda: service
    base = f"/api/v1/projects/{PROJECT_ID}/agent-gateway"
    registered = client.post(
        f"{base}/clients",
        json={"name": "external", "allowed_tools": ["list_object_types"]},
    )
    assert registered.status_code == 200 and registered.json()["secret"] == "secret-value-123"
    listed = client.get(f"{base}/clients")
    assert listed.status_code == 200 and listed.json()["items"][0]["calls"] == 2
    invoked = client.post(
        f"{base}/invoke",
        json={
            "client_id": str(CLIENT_ID),
            "secret": "secret-value-123",
            "tool": "list_object_types",
            "arguments": {},
        },
    )
    assert invoked.status_code == 200 and service.calls["invoke"][2] == "list_object_types"


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/projects/{project_id}/agent-gateway/clients" in paths
