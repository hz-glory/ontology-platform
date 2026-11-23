"""PostgreSQL tests for webhook subscriptions and signed delivery (PRD §2.2 P1)."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ids import uuid7
from odp_db.models import (
    AuditEvent,
    OutboxEvent,
    Project,
    Tenant,
    WebhookDelivery,
    WebhookSubscription,
)
from odp_db.webhook_service import (
    SIGNATURE_HEADER,
    WebhookInvalid,
    WebhookService,
    mask_secret,
    sign_payload,
    topic_matches,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the webhook PostgreSQL tests",
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _cleanup(tenant_id: uuid.UUID) -> None:
    assert _engine is not None
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id}
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})


@pytest.fixture()
def ctx() -> Iterator[tuple[uuid.UUID, uuid.UUID, Principal]]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("webhook_subscriptions"):
            pytest.skip("webhook migrations are not applied to ODP_TEST_DATABASE_URL")
    tenant_id, project_id = uuid7(), uuid7()
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"wh-{tenant_id.hex[:10]}", name="Webhook Test"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"wh-{project_id.hex[:10]}",
                name="Webhook Project",
            )
        )
        session.commit()
    principal = Principal(
        subject="wh-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    try:
        yield tenant_id, project_id, principal
    finally:
        _cleanup(tenant_id)


def _event(
    session: Session,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    topic: str = "action.executed",
    payload: dict[str, Any] | None = None,
) -> OutboxEvent:
    event = OutboxEvent(
        id=uuid7(),
        tenant_id=tenant_id,
        project_id=project_id,
        topic=topic,
        payload=payload or {"executionId": str(uuid7())},
        status="pending",
        idempotency_key=f"wh-test-{uuid7()}",
    )
    session.add(event)
    session.flush()
    return event


def test_topic_matching() -> None:
    assert topic_matches("*", "anything.at.all")
    assert topic_matches("action.*", "action.executed")
    assert topic_matches("action.executed", "action.executed")
    assert not topic_matches("action.*", "object.created")
    assert not topic_matches("object.created", "object.created.v2")


def test_subscription_crud_validation_and_audit(
    ctx: tuple[uuid.UUID, uuid.UUID, Principal],
) -> None:
    tenant_id, project_id, principal = ctx
    with _session() as session:
        service = WebhookService(session)
        subscription, secret = service.create_subscription(
            tenant_id=tenant_id,
            name="ERP listener",
            url="https://erp.example.com/hooks/odp",
            topics=["action.*", "object.created"],
            project_id=project_id,
            principal=principal,
        )
        session.commit()
        assert secret.startswith("whsec_")
        assert mask_secret(secret).startswith(secret[:8])

        rows = service.list_subscriptions(tenant_id)
        assert len(rows) == 1
        assert rows[0].status == "active"
        assert rows[0].topics == ["action.*", "object.created"]
        assert secret.startswith("whsec_")

        for bad_url in (
            "http://localhost:8080/hook",
            "http://127.0.0.1/hook",
            "http://169.254.169.254/latest",
            "ftp://example.com/hook",
        ):
            with pytest.raises(WebhookInvalid):
                service.create_subscription(
                    tenant_id=tenant_id,
                    name="bad",
                    url=bad_url,
                    topics=["*"],
                    principal=principal,
                )
        with pytest.raises(WebhookInvalid):
            service.create_subscription(
                tenant_id=tenant_id,
                name="bad",
                url="https://erp.example.com/hook",
                topics=["not a topic!"],
                principal=principal,
            )

        revoked = service.revoke_subscription(tenant_id, subscription.id, principal)
        session.commit()
        assert revoked.status == "disabled"
        audits = (
            session.query(AuditEvent)
            .filter(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.resource_type == "webhook_subscription",
            )
            .all()
        )
        assert {row.event_type for row in audits} == {"webhook.created", "webhook.revoked"}


def test_fan_out_respects_topic_project_and_disabled(
    ctx: tuple[uuid.UUID, uuid.UUID, Principal],
) -> None:
    tenant_id, project_id, principal = ctx
    other_project_id = uuid7()
    with _session() as session:
        session.add(
            Project(
                id=other_project_id,
                tenant_id=tenant_id,
                slug=f"wh-other-{other_project_id.hex[:8]}",
                name="Other Project",
            )
        )
        session.flush()
        service = WebhookService(session)
        matching, _ = service.create_subscription(
            tenant_id=tenant_id,
            name="match",
            url="https://hooks.example.com/odp",
            topics=["action.*"],
            project_id=project_id,
            principal=principal,
        )
        other_project, _ = service.create_subscription(
            tenant_id=tenant_id,
            name="other",
            url="https://other.example.com/odp",
            topics=["*"],
            project_id=other_project_id,
            principal=principal,
        )
        session.flush()
        event = _event(session, tenant_id, project_id)
        _event(session, tenant_id, project_id, topic="object.created")
        session.commit()

    with _session() as session:
        service = WebhookService(session)
        created = service.fan_out_events()
        session.commit()
        assert created == 1
        deliveries = list(
            session.scalars(
                select(WebhookDelivery).where(WebhookDelivery.outbox_event_id == event.id)
            )
        )
        assert len(deliveries) == 1
        assert deliveries[0].subscription_id == matching.id

        # Second sweep is idempotent; disabled subscriptions are skipped.
        assert service.fan_out_events() == 0
        service.revoke_subscription(tenant_id, matching.id, principal)
        service.revoke_subscription(tenant_id, other_project.id, principal)
        _event(session, tenant_id, project_id, topic="action.executed")
        session.commit()
    with _session() as session:
        assert WebhookService(session).fan_out_events() == 0


def test_delivery_signs_body_and_retries(ctx: tuple[uuid.UUID, uuid.UUID, Principal]) -> None:
    tenant_id, project_id, principal = ctx
    with _session() as session:
        service = WebhookService(session)
        subscription, secret = service.create_subscription(
            tenant_id=tenant_id,
            name="signed",
            url="https://hooks.example.com/signed",
            topics=["*"],
            principal=principal,
        )
        event = _event(session, tenant_id, project_id)
        service.fan_out_events()
        session.commit()

    seen: list[tuple[str, bytes, dict[str, str]]] = []

    def fake_post(
        url: str,
        body: bytes,
        headers: dict[str, str],
        timeout: float,
    ) -> tuple[int, bytes]:
        seen.append((url, body, headers))
        return (500, b"retry") if len(seen) == 1 else (204, b"")

    with _session() as session:
        service = WebhookService(session)
        succeeded, failed = service.deliver_pending(post=fake_post)
        session.commit()
        assert (succeeded, failed) == (0, 0)  # first attempt failed, retried later
        assert len(seen) == 1
        url, body, headers = seen[0]
        assert url == "https://hooks.example.com/signed"
        assert headers[SIGNATURE_HEADER] == sign_payload(secret, body)
        assert headers["X-ODP-Topic"] == "action.executed"
        assert headers["X-ODP-Subscription-Id"] == str(subscription.id)
        assert json.loads(body)["eventId"] == str(event.id)

    with _session() as session:
        delivery = session.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.attempts == 1
        assert delivery.status == "pending"
        assert delivery.available_at > datetime.now(UTC)
        assert session.get(WebhookSubscription, subscription.id).failure_count == 1

        # Force the retry to be due now, then succeed.
        delivery.available_at = datetime.now(UTC)
        session.commit()
    with _session() as session:
        succeeded, failed = WebhookService(session).deliver_pending(post=fake_post)
        session.commit()
        assert (succeeded, failed) == (1, 0)
    with _session() as session:
        delivery = session.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status == "succeeded"
        assert delivery.response_status == 204
        assert session.get(WebhookSubscription, subscription.id).failure_count == 0


def test_permanent_failure_after_max_attempts(ctx: tuple[uuid.UUID, uuid.UUID, Principal]) -> None:
    tenant_id, project_id, principal = ctx
    with _session() as session:
        service = WebhookService(session)
        subscription, _ = service.create_subscription(
            tenant_id=tenant_id,
            name="failing",
            url="https://hooks.example.com/fail",
            topics=["*"],
            principal=principal,
        )
        _event(session, tenant_id, project_id)
        service.fan_out_events()
        session.commit()

    def always_fail(
        url: str, body: bytes, headers: dict[str, str], timeout: float
    ) -> tuple[int, bytes]:
        return (503, b"unavailable")

    for expected_attempts in range(1, 6):
        with _session() as session:
            service = WebhookService(session)
            delivery = session.scalar(select(WebhookDelivery))
            assert delivery is not None
            delivery.available_at = datetime.now(UTC)
            session.commit()
            service.deliver_pending(post=always_fail)
            session.commit()
            assert delivery.attempts == expected_attempts
    with _session() as session:
        delivery = session.scalar(select(WebhookDelivery))
        assert delivery is not None
        assert delivery.status == "failed"
        assert session.get(WebhookSubscription, subscription.id).failure_count == 5


def test_delivery_log_dlq_and_retry(ctx: tuple[uuid.UUID, uuid.UUID, Principal]) -> None:
    tenant_id, project_id, principal = ctx
    with _session() as session:
        service = WebhookService(session)
        subscription, _ = service.create_subscription(
            tenant_id=tenant_id,
            name="dlq-hook",
            url="https://hooks.example.com/dlq",
            topics=["*"],
            principal=principal,
        )
        _event(session, tenant_id, project_id, topic="action.executed")
        service.fan_out_events()
        session.commit()

    def always_fail(url: str, body: bytes, headers: dict[str, str], timeout: float):
        return (503, b"unavailable")

    for _ in range(5):
        with _session() as session:
            delivery = session.scalar(select(WebhookDelivery))
            assert delivery is not None
            delivery.available_at = datetime.now(UTC)
            session.commit()
            WebhookService(session).deliver_pending(post=always_fail)
            session.commit()

    with _session() as session:
        service = WebhookService(session)
        dead, total = service.list_deliveries(tenant_id, principal, dlq=True)
        assert total == 1
        assert len(dead) == 1
        assert dead[0].dlq is True
        assert dead[0].status == "failed"
        assert dead[0].attempts == 5
        assert dead[0].topic == "action.executed"
        assert dead[0].subscription_name == "dlq-hook"
        all_rows, all_total = service.list_deliveries(tenant_id, principal)
        assert all_total == 1

        retried = service.retry_delivery(tenant_id, dead[0].id, principal)
        assert retried.status == "pending"
        assert retried.attempts == 0
        assert retried.last_error is None
        session.commit()

    with _session() as session:
        service = WebhookService(session)
        pending, total = service.list_deliveries(tenant_id, principal, status="pending")
        assert total == 1
        assert pending[0].status == "pending"
        dead_again, dead_total = service.list_deliveries(tenant_id, principal, dlq=True)
        assert (dead_total, dead_again) == (0, ())
        audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.event_type == "webhook.delivery_retried",
                )
            )
        )
        assert len(audits) == 1
        with pytest.raises(WebhookInvalid):
            service.retry_delivery(tenant_id, pending[0].id, principal)
