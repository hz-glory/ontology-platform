"""API contract tests for audit retention endpoints (P1-9c)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_audit_retention_service, get_principal
from odp_api.main import app
from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role

TENANT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(*roles: Role) -> Principal:
    return Principal(
        subject="retention-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=TENANT_ID,
    )


class FakeService:
    def __init__(self) -> None:
        self.calls: dict[str, Any] = {}
        now = datetime.now(UTC)

        class Policy:
            tenant_id = TENANT_ID
            retention_days = 180
            legal_hold = False
            updated_by = "retention-api-test"
            configured = True
            created_at = now
            updated_at = now

        self.policy = Policy()

    def get_policy(self, tenant_id: uuid.UUID):
        return self.policy

    def upsert_policy(
        self, tenant_id: uuid.UUID, retention_days: int, legal_hold: bool, principal: Principal
    ):
        self.calls["upsert"] = (tenant_id, retention_days, legal_hold)
        self.policy.retention_days = retention_days
        self.policy.legal_hold = legal_hold
        return self.policy

    def preview(self, tenant_id: uuid.UUID) -> dict[str, object]:
        return {"expiredEvents": 7, "retentionDays": self.policy.retention_days}

    def prune(
        self, tenant_id: uuid.UUID, principal: Principal, *, dry_run: bool = False
    ) -> dict[str, object]:
        self.calls["prune"] = dry_run
        return {"deleted": 0 if dry_run else 7, "dryRun": dry_run}


def test_get_and_update_policy(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.OWNER)
    app.dependency_overrides[get_audit_retention_service] = lambda: service

    current = client.get(f"/api/v1/tenants/{TENANT_ID}/audit-retention")
    assert current.status_code == 200
    assert current.json()["retentionDays"] == 180

    updated = client.put(
        f"/api/v1/tenants/{TENANT_ID}/audit-retention",
        json={"retentionDays": 90, "legalHold": True},
    )
    assert updated.status_code == 200
    assert updated.json()["legalHold"] is True
    assert service.calls["upsert"] == (TENANT_ID, 90, True)


def test_preview_and_prune_dry_run(client: TestClient) -> None:
    service = FakeService()
    app.dependency_overrides[get_principal] = lambda: _principal(Role.ADMIN)
    app.dependency_overrides[get_audit_retention_service] = lambda: service

    preview = client.get(f"/api/v1/tenants/{TENANT_ID}/audit-retention/preview")
    assert preview.status_code == 200
    assert preview.json()["expiredEvents"] == 7

    dry = client.post(
        f"/api/v1/tenants/{TENANT_ID}/audit-retention/prune", json={"dryRun": True}
    )
    assert dry.status_code == 200
    assert dry.json()["deleted"] == 0
    assert service.calls["prune"] is True

    real = client.post(
        f"/api/v1/tenants/{TENANT_ID}/audit-retention/prune", json={"dryRun": False}
    )
    assert real.json()["deleted"] == 7
    assert service.calls["prune"] is False


def test_retention_requires_manager_role(client: TestClient) -> None:
    class Denied(FakeService):
        def get_policy(self, tenant_id):
            raise AuthorizationError("retention is admin-only")

    app.dependency_overrides[get_principal] = lambda: _principal(Role.VIEWER)
    app.dependency_overrides[get_audit_retention_service] = lambda: Denied()

    response = client.get(f"/api/v1/tenants/{TENANT_ID}/audit-retention")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
