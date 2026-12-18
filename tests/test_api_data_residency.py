"""API surface tests for data residency endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_data_residency_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

TENANT_ID = uuid.UUID("88888888-8888-8888-8888-888888888888")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def report(self, tenant_id, principal):
        return {
            "tenantId": str(tenant_id),
            "tenantRegion": "cn-hangzhou",
            "deploymentRegion": "eu-central",
            "override": False,
            "compliant": False,
        }

    def configure(self, tenant_id, *, data_region, override, principal):
        self.calls["configure"] = (data_region, override)
        return {**self.report(tenant_id, principal), "tenantRegion": data_region, "override": override}


def test_data_residency_endpoints(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="residency-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=TENANT_ID,
    )
    app.dependency_overrides[get_data_residency_service] = lambda: service
    base = f"/api/v1/tenants/{TENANT_ID}/data-residency"
    report = client.get(base)
    assert report.status_code == 200 and report.json()["compliant"] is False
    updated = client.put(base, json={"data_region": "cn-hangzhou", "override": True})
    assert updated.status_code == 200 and updated.json()["override"] is True
    assert service.calls["configure"] == ("cn-hangzhou", True)


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/tenants/{tenant_id}/data-residency" in paths
