"""API surface tests for usage metering and quotas."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_usage_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role

TENANT_ID = uuid.UUID("55555555-5555-5555-5555-555555555555")


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeUsageService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}

    def report(self, tenant_id, principal):
        return {
            "tenantId": str(tenant_id),
            "period": "2026-12",
            "metrics": [
                {"metric": "object_writes", "used": 3, "limit": 10, "percent": 30.0}
            ],
        }

    def get_quota_view(self, tenant_id, principal):
        return {
            "tenantId": str(tenant_id),
            "limits": {"object_writes": 10},
            "enforcement": True,
            "updatedBy": "owner",
            "updatedAt": "2026-12-17T00:00:00+00:00",
        }

    def set_quota(self, tenant_id, limits, principal, *, enforcement=True):
        self.calls["quota"] = (limits, enforcement)
        return {**self.get_quota_view(tenant_id, principal), "limits": limits}


def test_usage_endpoints(client: TestClient) -> None:
    service = FakeUsageService()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="usage-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=TENANT_ID,
    )
    app.dependency_overrides[get_usage_service] = lambda: service
    report = client.get(f"/api/v1/tenants/{TENANT_ID}/usage")
    assert report.status_code == 200
    assert report.json()["metrics"][0]["used"] == 3
    quota = client.get(f"/api/v1/tenants/{TENANT_ID}/usage-quota")
    assert quota.status_code == 200 and quota.json()["enforcement"] is True
    updated = client.put(
        f"/api/v1/tenants/{TENANT_ID}/usage-quota",
        json={"limits": {"object_writes": 5}, "enforcement": False},
    )
    assert updated.status_code == 200 and updated.json()["limits"]["object_writes"] == 5
    assert service.calls["quota"] == ({"object_writes": 5}, False)


def test_new_routes_are_published_in_openapi(client: TestClient) -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/tenants/{tenant_id}/usage" in paths
