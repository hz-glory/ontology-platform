"""API surface tests for tenant custom domains."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_tenant_domain_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

TENANT_ID = uuid.UUID("66666666-6666-6666-6666-666666666666")
DOMAIN_ID = uuid.UUID("77777777-7777-7777-7777-777777777777")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def _view(self) -> dict[str, Any]:
        return {
            "id": str(DOMAIN_ID),
            "domain": "odp.example.com",
            "status": "pending",
            "verificationToken": "a" * 32,
            "verifiedAt": None,
            "createdBy": "owner",
        }

    def list_domains(self, tenant_id, principal):
        return (self._view(),)

    def add_domain(self, tenant_id, domain, principal):
        self.calls["add"] = domain
        return self._view()

    def verify_domain(self, tenant_id, domain_id, token, principal):
        self.calls["verify"] = (domain_id, token)
        return {**self._view(), "status": "verified", "verificationToken": None}


def test_domain_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="domain-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=TENANT_ID,
    )
    app.dependency_overrides[get_tenant_domain_service] = lambda: service
    base = f"/api/v1/tenants/{TENANT_ID}/domains"
    listed = client.get(base)
    assert listed.status_code == 200 and listed.json()["items"][0]["domain"] == "odp.example.com"
    added = client.post(base, json={"domain": "odp.example.com"})
    assert added.status_code == 200 and service.calls["add"] == "odp.example.com"
    verified = client.post(f"{base}/{DOMAIN_ID}/verify", json={"token": "a" * 32})
    assert verified.status_code == 200 and verified.json()["status"] == "verified"
    assert service.calls["verify"][0] == DOMAIN_ID


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/tenants/{tenant_id}/domains" in paths
