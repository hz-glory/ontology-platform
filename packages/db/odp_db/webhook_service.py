"""Webhook subscriptions and signed event delivery (PRD §2.2 P1).

Subscriptions are tenant-scoped and topic-filtered. The worker fans newly
written outbox events out to matching subscriptions (``fan_out_events``) and
posts pending deliveries with a per-subscription HMAC-SHA256 signature
(``deliver_pending``). All payloads are JSON; no raw SQL or arbitrary proxies.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_core.ids import uuid7
from odp_db.models import (
    AuditEvent,
    OutboxEvent,
    Project,
    WebhookDelivery,
    WebhookSubscription,
)

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
SIGNATURE_HEADER = "X-ODP-Signature"


class WebhookServiceError(Exception):
    code = "WEBHOOK_ERROR"
    status_code = 400

    def __init__(self, message: str, *, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class WebhookInvalid(WebhookServiceError):
    pass


class WebhookNotFound(WebhookServiceError):
    status_code = 404

    def __init__(self, subscription_id: uuid.UUID) -> None:
        super().__init__(
            "webhook subscription not found",
            details=[{"webhookSubscriptionId": str(subscription_id)}],
        )


class WebhookDeliveryNotFound(WebhookServiceError):
    status_code = 404

    def __init__(self, delivery_id: uuid.UUID) -> None:
        super().__init__(
            "webhook delivery not found",
            details=[{"webhookDeliveryId": str(delivery_id)}],
        )


@dataclass(frozen=True, slots=True)
class WebhookDeliveryView:
    id: uuid.UUID
    subscription_id: uuid.UUID
    subscription_name: str
    outbox_event_id: uuid.UUID
    topic: str
    status: str
    attempts: int
    response_status: int | None
    last_error: str | None
    available_at: datetime
    created_at: datetime
    updated_at: datetime

    @property
    def dlq(self) -> bool:
        return self.status == "failed"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "subscriptionId": str(self.subscription_id),
            "subscriptionName": self.subscription_name,
            "outboxEventId": str(self.outbox_event_id),
            "topic": self.topic,
            "status": self.status,
            "attempts": self.attempts,
            "responseStatus": self.response_status,
            "lastError": self.last_error,
            "availableAt": _iso(self.available_at),
            "createdAt": _iso(self.created_at),
            "updatedAt": _iso(self.updated_at),
            "dlq": self.dlq,
        }


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat() if value.tzinfo else value.replace(tzinfo=UTC).isoformat()


def mask_secret(secret: str) -> str:
    return f"{secret[:8]}…{secret[-4:]}" if len(secret) > 12 else "…"


def topic_matches(pattern: str, topic: str) -> bool:
    """Exact, namespace prefix (``action.*``), or all (``*``) topic matching."""

    if pattern == "*":
        return True
    if pattern.endswith(".*"):
        return topic == pattern[:-2] or topic.startswith(pattern[:-1])
    return pattern == topic


def _validate_url(raw: str) -> str:
    url = raw.strip()
    parsed = urlparse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WebhookInvalid("webhook url must be http(s) with a host", details=[{"field": "url"}])
    if parsed.username or parsed.password:
        raise WebhookInvalid("webhook url must not contain credentials", details=[{"field": "url"}])
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise WebhookInvalid("webhook url must not target localhost", details=[{"field": "url"}])
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return url
    if address.is_loopback or address.is_link_local or address.is_private or address.is_reserved:
        raise WebhookInvalid(
            "webhook url must not target a private or link-local address",
            details=[{"field": "url"}],
        )
    return url


def _validate_topics(topics: list[str]) -> list[str]:
    if not topics:
        raise WebhookInvalid("at least one topic is required", details=[{"field": "topics"}])
    cleaned: list[str] = []
    for topic in topics:
        if not isinstance(topic, str) or not topic.strip():
            raise WebhookInvalid("topics must be non-empty strings", details=[{"field": "topics"}])
        value = topic.strip()
        if value != "*" and not all(
            part == "*" or (part and part.replace("_", "").isalnum())
            for part in value.split(".")
        ):
            raise WebhookInvalid(
                f"invalid topic pattern: {value}", details=[{"field": "topics", "value": value}]
            )
        if value not in cleaned:
            cleaned.append(value)
    return cleaned


def sign_payload(secret: str, body: bytes) -> str:
    """Return the ``sha256=<hex>`` signature for one delivery body."""

    return f"sha256={hmac.new(secret.encode('utf-8'), body, hashlib.sha256).hexdigest()}"


def _delivery_body(event: OutboxEvent) -> dict[str, Any]:
    return {
        "type": "webhook.event",
        "eventId": str(event.id),
        "topic": event.topic,
        "tenantId": str(event.tenant_id),
        "projectId": str(event.project_id),
        "createdAt": event.created_at.isoformat() if event.created_at else None,
        "payload": event.payload,
    }


def _post_signed(
    url: str,
    body: bytes,
    headers: dict[str, str],
    timeout_seconds: float,
) -> tuple[int, bytes]:
    """One HTTP POST; replaceable in tests."""

    request = urlrequest.Request(url, data=body, headers=headers, method="POST")
    try:
        with urlrequest.urlopen(request, timeout=timeout_seconds) as response:
            return int(response.status), response.read(4096)
    except urlerror.HTTPError as exc:
        return int(exc.code), exc.read(4096)


class WebhookService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # -- management ---------------------------------------------------------

    def create_subscription(
        self,
        *,
        tenant_id: uuid.UUID,
        name: str,
        url: str,
        topics: list[str],
        principal: Principal,
        project_id: uuid.UUID | None = None,
    ) -> tuple[WebhookSubscription, str]:
        require_role(principal, MANAGER_ROLES)
        clean_name = name.strip()
        if not clean_name:
            raise WebhookInvalid("name is required", details=[{"field": "name"}])
        clean_url = _validate_url(url)
        clean_topics = _validate_topics(topics)
        if project_id is not None:
            project = self.session.get(Project, project_id)
            if project is None or project.tenant_id != tenant_id:
                raise WebhookNotFound(project_id)

        secret = f"whsec_{secrets.token_urlsafe(32)}"
        subscription = WebhookSubscription(
            id=uuid7(),
            tenant_id=tenant_id,
            project_id=project_id,
            name=clean_name,
            url=clean_url,
            secret=secret,
            topics=clean_topics,
            status="active",
            created_by_user_id=principal.actor_id,
            failure_count=0,
        )
        self.session.add(subscription)
        self.session.flush()
        self._audit(
            tenant_id,
            project_id,
            principal,
            event_type="webhook.created",
            resource_id=subscription.id,
            after={
                "name": clean_name,
                "url": clean_url,
                "topics": clean_topics,
                "secretPrefix": mask_secret(secret),
            },
        )
        return subscription, secret

    def list_subscriptions(self, tenant_id: uuid.UUID) -> list[WebhookSubscription]:
        return list(
            self.session.scalars(
                select(WebhookSubscription)
                .where(WebhookSubscription.tenant_id == tenant_id)
                .order_by(WebhookSubscription.created_at.desc())
            )
        )

    def revoke_subscription(
        self,
        tenant_id: uuid.UUID,
        subscription_id: uuid.UUID,
        principal: Principal,
    ) -> WebhookSubscription:
        require_role(principal, MANAGER_ROLES)
        subscription = self.session.scalar(
            select(WebhookSubscription).where(
                WebhookSubscription.id == subscription_id,
                WebhookSubscription.tenant_id == tenant_id,
            )
        )
        if subscription is None:
            raise WebhookNotFound(subscription_id)
        if subscription.status == "active":
            subscription.status = "disabled"
            self._audit(
                tenant_id,
                subscription.project_id,
                principal,
                event_type="webhook.revoked",
                resource_id=subscription.id,
                after={"name": subscription.name},
            )
        return subscription

    # -- delivery log / DLQ -------------------------------------------------

    def list_deliveries(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        subscription_id: uuid.UUID | None = None,
        status: str | None = None,
        dlq: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[tuple[WebhookDeliveryView, ...], int]:
        require_role(principal, MANAGER_ROLES)
        statement = (
            select(WebhookDelivery, WebhookSubscription, OutboxEvent)
            .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
            .join(OutboxEvent, WebhookDelivery.outbox_event_id == OutboxEvent.id)
            .where(WebhookSubscription.tenant_id == tenant_id)
        )
        if subscription_id is not None:
            statement = statement.where(WebhookDelivery.subscription_id == subscription_id)
        if dlq:
            statement = statement.where(WebhookDelivery.status == "failed")
        elif status:
            statement = statement.where(WebhookDelivery.status == status)
        rows = self.session.execute(
            statement.order_by(WebhookDelivery.created_at.desc(), WebhookDelivery.id.desc())
        ).all()
        views = tuple(
            WebhookDeliveryView(
                id=delivery.id,
                subscription_id=subscription.id,
                subscription_name=subscription.name,
                outbox_event_id=event.id,
                topic=event.topic,
                status=delivery.status,
                attempts=delivery.attempts,
                response_status=delivery.response_status,
                last_error=delivery.last_error,
                available_at=delivery.available_at,
                created_at=delivery.created_at,
                updated_at=delivery.updated_at,
            )
            for delivery, subscription, event in rows
        )
        return views[offset : offset + limit], len(views)

    def retry_delivery(
        self,
        tenant_id: uuid.UUID,
        delivery_id: uuid.UUID,
        principal: Principal,
    ) -> WebhookDeliveryView:
        require_role(principal, MANAGER_ROLES)
        row = self.session.execute(
            select(WebhookDelivery, WebhookSubscription, OutboxEvent)
            .join(WebhookSubscription, WebhookDelivery.subscription_id == WebhookSubscription.id)
            .join(OutboxEvent, WebhookDelivery.outbox_event_id == OutboxEvent.id)
            .where(
                WebhookDelivery.id == delivery_id,
                WebhookSubscription.tenant_id == tenant_id,
            )
        ).one_or_none()
        if row is None:
            raise WebhookDeliveryNotFound(delivery_id)
        delivery, subscription, event = row
        if delivery.status != "failed":
            raise WebhookInvalid("only failed webhook deliveries can be retried")
        if subscription.status != "active":
            raise WebhookInvalid("subscription must be active before retrying")
        now = datetime.now(UTC)
        delivery.status = "pending"
        delivery.attempts = 0
        delivery.last_error = None
        delivery.response_status = None
        delivery.available_at = now
        delivery.updated_at = now
        self._audit(
            tenant_id,
            subscription.project_id,
            principal,
            event_type="webhook.delivery_retried",
            resource_id=delivery.id,
            after={
                "subscriptionId": str(subscription.id),
                "outboxEventId": str(event.id),
                "topic": event.topic,
            },
        )
        self.session.flush()
        return WebhookDeliveryView(
            id=delivery.id,
            subscription_id=subscription.id,
            subscription_name=subscription.name,
            outbox_event_id=event.id,
            topic=event.topic,
            status=delivery.status,
            attempts=delivery.attempts,
            response_status=delivery.response_status,
            last_error=delivery.last_error,
            available_at=delivery.available_at,
            created_at=delivery.created_at,
            updated_at=delivery.updated_at,
        )

    # -- worker sweep -------------------------------------------------------

    def fan_out_events(self, *, limit: int = 100) -> int:
        """Create one delivery row per matching active subscription."""

        events = list(
            self.session.scalars(
                select(OutboxEvent)
                .where(OutboxEvent.webhook_fanned_at.is_(None))
                .order_by(OutboxEvent.created_at, OutboxEvent.id)
                .limit(limit)
            )
        )
        if not events:
            return 0
        subscriptions = list(
            self.session.scalars(
                select(WebhookSubscription).where(WebhookSubscription.status == "active")
            )
        )
        created = 0
        now = datetime.now(UTC)
        for event in events:
            for subscription in subscriptions:
                if subscription.tenant_id != event.tenant_id:
                    continue
                if subscription.project_id is not None and subscription.project_id != event.project_id:
                    continue
                if not any(topic_matches(pattern, event.topic) for pattern in subscription.topics):
                    continue
                existing = self.session.scalar(
                    select(WebhookDelivery.id).where(
                        WebhookDelivery.subscription_id == subscription.id,
                        WebhookDelivery.outbox_event_id == event.id,
                    )
                )
                if existing is not None:
                    continue
                self.session.add(
                    WebhookDelivery(
                        id=uuid7(),
                        subscription_id=subscription.id,
                        outbox_event_id=event.id,
                        status="pending",
                        attempts=0,
                    )
                )
                created += 1
            event.webhook_fanned_at = now
        self.session.flush()
        return created

    def deliver_pending(
        self,
        *,
        limit: int = 20,
        timeout_seconds: float = 5.0,
        post: Callable[[str, bytes, dict[str, str], float], tuple[int, bytes]] = _post_signed,
    ) -> tuple[int, int]:
        """Post due deliveries; return ``(succeeded, failed_permanently)``."""

        rows = list(
            self.session.scalars(
                select(WebhookDelivery)
                .where(
                    WebhookDelivery.status == "pending",
                    WebhookDelivery.available_at <= datetime.now(UTC),
                )
                .order_by(WebhookDelivery.available_at)
                .limit(limit)
            )
        )
        succeeded = failed = 0
        for delivery in rows:
            subscription = self.session.get(WebhookSubscription, delivery.subscription_id)
            event = self.session.get(OutboxEvent, delivery.outbox_event_id)
            if subscription is None or event is None or subscription.status != "active":
                delivery.status = "failed"
                delivery.last_error = "subscription disabled or event removed"
                failed += 1
                continue
            body = json.dumps(_delivery_body(event), ensure_ascii=False, sort_keys=True).encode("utf-8")
            headers = {
                "Content-Type": "application/json",
                "User-Agent": "odp-webhook/0.1",
                "X-ODP-Event-Id": str(event.id),
                "X-ODP-Topic": event.topic,
                "X-ODP-Subscription-Id": str(subscription.id),
                "Idempotency-Key": f"{subscription.id}:{event.id}",
                SIGNATURE_HEADER: sign_payload(subscription.secret, body),
            }
            delivery.attempts += 1
            try:
                status, _response = post(subscription.url, body, headers, timeout_seconds)
                delivery.response_status = status
                if 200 <= status < 300:
                    delivery.status = "succeeded"
                    delivery.last_error = None
                    subscription.last_delivered_at = datetime.now(UTC)
                    subscription.failure_count = 0
                    succeeded += 1
                else:
                    raise RuntimeError(f"webhook responded HTTP {status}")
            except Exception as exc:
                delivery.last_error = str(exc)[:2048]
                subscription.failure_count += 1
                if delivery.attempts >= MAX_ATTEMPTS:
                    delivery.status = "failed"
                    failed += 1
                else:
                    delay = min(300, 2 ** delivery.attempts)
                    delivery.available_at = datetime.now(UTC) + timedelta(seconds=delay)
            delivery.updated_at = datetime.now(UTC)
        self.session.flush()
        return succeeded, failed

    def _audit(
        self,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID | None,
        principal: Principal,
        *,
        event_type: str,
        resource_id: uuid.UUID,
        after: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=project_id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                grant_id=principal.grant_id,
                event_type=event_type,
                resource_type="webhook_subscription",
                resource_id=str(resource_id),
                before=None,
                after=after,
                event_metadata=None,
            )
        )
