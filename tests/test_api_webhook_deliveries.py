from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_principal, get_webhook_service
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.session import get_session
from odp_db.webhook_service import WebhookDeliveryView

TENANT_ID = uuid.uuid4()


class DummySession:
    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="owner@example.com",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=TENANT_ID,
        is_development=True,
    )
    app.dependency_overrides[get_session] = lambda: DummySession()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _view() -> WebhookDeliveryView:
    now = datetime.now(UTC)
    return WebhookDeliveryView(
        id=uuid.uuid4(),
        subscription_id=uuid.uuid4(),
        subscription_name="payments",
        outbox_event_id=uuid.uuid4(),
        topic="action.executed",
        status="failed",
        attempts=5,
        response_status=503,
        last_error="HTTP 503",
        available_at=now,
        created_at=now,
        updated_at=now,
    )


def test_list_webhook_deliveries_endpoint(client: TestClient) -> None:
    view = _view()
    calls: dict[str, object] = {}

    class FakeService:
        session = DummySession()

        def list_deliveries(self, tenant_id, principal, **kwargs):
            calls.update(kwargs)
            return (view,), 1

    app.dependency_overrides[get_webhook_service] = lambda: FakeService()
    response = client.get(
        f"/api/v1/tenants/{TENANT_ID}/webhook-deliveries?dlq=true&limit=20"
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 1
    assert payload["items"][0]["dlq"] is True
    assert payload["items"][0]["subscriptionName"] == "payments"
    assert calls["dlq"] is True
    assert calls["limit"] == 20


def test_retry_webhook_delivery_endpoint(client: TestClient) -> None:
    view = _view()
    calls: dict[str, object] = {}

    class FakeService:
        session = DummySession()

        def retry_delivery(self, tenant_id, delivery_id, principal):
            calls["delivery_id"] = delivery_id
            return view

    app.dependency_overrides[get_webhook_service] = lambda: FakeService()
    response = client.post(
        f"/api/v1/tenants/{TENANT_ID}/webhook-deliveries/{view.id}/retry"
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"  # fake returns the pre-retry view
    assert calls["delivery_id"] == view.id
