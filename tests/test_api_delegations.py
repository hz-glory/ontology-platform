from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import (
    get_approval_delegation_service,
    get_principal,
)
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.approval_delegation_service import (
    ApprovalDelegationError,
    DelegationView,
)
from odp_db.session import get_session

TENANT_ID = uuid.uuid4()


class DummySession:
    def commit(self) -> None:
        return None


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="owner@example.com",
        actor_type=ActorType.USER,
        roles=frozenset({Role.OWNER}),
        tenant_id=TENANT_ID,
        actor_id=uuid.uuid4(),
    )
    app.dependency_overrides[get_session] = lambda: DummySession()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _view() -> DelegationView:
    now = datetime.now(UTC)
    return DelegationView(
        id=uuid.uuid4(),
        tenant_id=TENANT_ID,
        from_user_id=uuid.uuid4(),
        from_email="owner@example.com",
        from_display_name="Owner",
        to_user_id=uuid.uuid4(),
        to_email="delegate@example.com",
        to_display_name="Delegate",
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=2),
        reason="on leave",
        revoked_at=None,
        created_at=now,
    )


def test_list_delegations_endpoint(client: TestClient) -> None:
    view = _view()

    class FakeService:
        def list_delegations(self, principal: Principal, tenant_id: uuid.UUID):
            assert tenant_id == TENANT_ID
            return [view]

    app.dependency_overrides[get_approval_delegation_service] = lambda: FakeService()
    response = client.get(f"/api/v1/tenants/{TENANT_ID}/approval-delegations")

    assert response.status_code == 200, response.text
    payload = response.json()[0]
    assert payload["fromEmail"] == "owner@example.com"
    assert payload["toEmail"] == "delegate@example.com"
    assert payload["active"] is True
    assert payload["reason"] == "on leave"


def test_create_delegation_endpoint(client: TestClient) -> None:
    view = _view()
    calls: dict[str, object] = {}

    class FakeService:
        def create_delegation(self, principal: Principal, tenant_id: uuid.UUID, **kwargs):
            calls.update(kwargs)
            return view

    app.dependency_overrides[get_approval_delegation_service] = lambda: FakeService()
    response = client.post(
        f"/api/v1/tenants/{TENANT_ID}/approval-delegations",
        json={
            "toUserId": str(view.to_user_id),
            "endsAt": view.ends_at.isoformat(),
            "reason": "on leave",
        },
    )

    assert response.status_code == 201, response.text
    assert response.json()["toEmail"] == "delegate@example.com"
    assert calls["to_user_id"] == uuid.UUID(str(view.to_user_id))
    assert calls["reason"] == "on leave"


def test_revoke_delegation_endpoint(client: TestClient) -> None:
    class FakeService:
        def revoke_delegation(
            self, principal: Principal, tenant_id: uuid.UUID, delegation_id: uuid.UUID
        ) -> None:
            assert delegation_id == view.id

    view = _view()
    app.dependency_overrides[get_approval_delegation_service] = lambda: FakeService()
    response = client.delete(
        f"/api/v1/tenants/{TENANT_ID}/approval-delegations/{view.id}"
    )
    assert response.status_code == 204, response.text


def test_delegation_errors_are_mapped(client: TestClient) -> None:
    class FakeService:
        def list_delegations(self, principal: Principal, tenant_id: uuid.UUID):
            raise ApprovalDelegationError(
                "delegations require a real user session",
                code="APPROVAL_DELEGATION_REAL_USER_REQUIRED",
                status_code=403,
            )

    app.dependency_overrides[get_approval_delegation_service] = lambda: FakeService()
    response = client.get(f"/api/v1/tenants/{TENANT_ID}/approval-delegations")
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "APPROVAL_DELEGATION_REAL_USER_REQUIRED"
