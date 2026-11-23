"""D4 outbox delivery acceptance tests.

A local HTTP server plays the role of an external MES/ERP webhook so retry,
dead-letter, HMAC signing, replay, and API inspection run end to end.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.settings import Settings
from odp_db import outbox_service as outbox_module
from odp_db.models import Connection, OutboxEvent, Project, Tenant
from odp_db.outbox_service import OutboxService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the outbox delivery suite",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass
class WebhookState:
    status: int = 200
    requests: list[dict[str, Any]] = field(default_factory=list)


class _WebhookHandler(BaseHTTPRequestHandler):
    server: _WebhookServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        try:
            body: Any = json.loads(raw) if raw else None
        except ValueError:
            body = raw.decode("utf-8", errors="replace")
        self.server.state.requests.append(
            {
                "path": self.path,
                "body": body,
                "headers": {key.lower(): value for key, value in self.headers.items()},
            }
        )
        payload = json.dumps({"ok": self.server.state.status < 300}).encode("utf-8")
        self.send_response(self.server.state.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class _WebhookServer(ThreadingHTTPServer):
    state: WebhookState

    def __init__(self, address: tuple[str, int], state: WebhookState) -> None:
        super().__init__(address, _WebhookHandler)
        self.state = state


@dataclass(frozen=True, slots=True)
class OutboxContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal
    session_factory: sessionmaker[Session]
    state: WebhookState
    base_url: str


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the outbox delivery suite")
    return _engine


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        if not inspect(connection).has_table("outbox_events"):
            pytest.skip("outbox migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    with _engine_or_skip().begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


@pytest.fixture()
def outbox_context() -> Iterator[OutboxContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    state = WebhookState()
    server = _WebhookServer(("127.0.0.1", 0), state)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    base_url = f"http://{host}:{port}"

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="d4-outbox-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )

    with session_factory() as session:
        session.add(Tenant(id=tenant_id, slug=f"d4-outbox-{tenant_id.hex[:10]}", name="D4 Outbox"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"outbox-{tenant_id.hex[:8]}",
                name="Outbox Test",
            )
        )
        session.commit()

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: principal

    try:
        with TestClient(app) as client:
            yield OutboxContext(
                client=client,
                tenant_id=tenant_id,
                project_id=project_id,
                principal=principal,
                session_factory=session_factory,
                state=state,
                base_url=base_url,
            )
    finally:
        app.dependency_overrides.clear()
        server.shutdown()
        server.server_close()
        _cleanup_tenant(tenant_id)


def _add_event(
    context: OutboxContext,
    *,
    payload: dict[str, Any],
    topic: str = "mes.production.released",
    idempotency_key: str | None = None,
    status: str = "pending",
) -> uuid.UUID:
    with context.session_factory() as session:
        event = OutboxEvent(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            topic=topic,
            payload=payload,
            status=status,
            idempotency_key=idempotency_key or uuid.uuid4().hex,
        )
        session.add(event)
        session.commit()
        return event.id


def _webhook_payload(
    context: OutboxContext,
    *,
    path: str = "/hooks/mes",
    body: dict[str, Any] | None = None,
    retry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "webhook",
        "delivery": "outbox",
        "url": f"{context.base_url}{path}",
        "payload": body or {"workOrderId": "WO-00001", "status": "released"},
    }
    if retry is not None:
        payload["retry"] = retry
    return payload


def _read_event(context: OutboxContext, event_id: uuid.UUID) -> OutboxEvent:
    with context.session_factory() as session:
        event = session.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
        assert event is not None
        return event


def _add_postgres_connection(context: OutboxContext) -> uuid.UUID:
    assert DATABASE_URL is not None
    with context.session_factory() as session:
        connection = Connection(
            tenant_id=context.tenant_id,
            project_id=context.project_id,
            name=f"erp-writeback-{uuid.uuid4().hex[:8]}",
            type="postgresql",
            config_json={"dsn": DATABASE_URL},
            status="active",
        )
        session.add(connection)
        session.commit()
        return connection.id


def _postgres_payload(
    connection_id: uuid.UUID,
    table: str,
    *,
    operation: str = "upsert",
    keys: list[str] | None = None,
    values: dict[str, Any] | None = None,
    retry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "postgres",
        "delivery": "outbox",
        "connectionId": str(connection_id),
        "operation": operation,
        "schema": "public",
        "table": table,
        "keys": keys or ["id"],
        "idempotencyColumn": "idempotency_key",
        "values": values or {"id": "PO-1", "status": "released"},
    }
    if retry is not None:
        payload["retry"] = retry
    return payload


def test_webhook_delivery_succeeds_with_hmac(
    outbox_context: OutboxContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        outbox_signing_secret="test-signing-secret",
        outbox_timeout_seconds=2.0,
    )
    monkeypatch.setattr(outbox_module, "get_settings", lambda: settings)
    event_id = _add_event(
        outbox_context,
        payload=_webhook_payload(outbox_context, path="/hooks/erp"),
        idempotency_key="mes:SO-1:release",
    )

    with outbox_context.session_factory() as session:
        batch = OutboxService(session).deliver_due()

    assert batch.to_dict() == {"scanned": 1, "delivered": 1, "retried": 0, "dead": 0}
    assert len(outbox_context.state.requests) == 1
    request = outbox_context.state.requests[0]
    assert request["path"] == "/hooks/erp"
    assert request["body"]["eventId"] == str(event_id)
    assert request["body"]["payload"] == {
        "workOrderId": "WO-00001",
        "status": "released",
    }
    assert request["headers"]["idempotency-key"] == "mes:SO-1:release"
    expected = hmac.new(
        b"test-signing-secret",
        json.dumps(request["body"], ensure_ascii=False, sort_keys=True).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert request["headers"]["x-odp-signature"] == f"sha256={expected}"

    event = _read_event(outbox_context, event_id)
    assert event.status == "succeeded"
    assert event.attempts == 1
    assert event.last_error is None
    assert event.processed_at is not None
    assert event.delivery_response == {
        "kind": "webhook",
        "status": 200,
        "body": {"ok": True},
    }
    assert event.delivery_duration_ms is not None
    assert event.delivery_duration_ms >= 0

    detail = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{event_id}"
    )
    assert detail.status_code == 200
    assert detail.json()["deliveryResponse"] == {
        "kind": "webhook",
        "status": 200,
        "body": {"ok": True},
    }
    assert isinstance(detail.json()["deliveryDurationMs"], int)


def test_webhook_retries_to_dead_then_replay_succeeds(
    outbox_context: OutboxContext,
) -> None:
    outbox_context.state.status = 500
    event_id = _add_event(
        outbox_context,
        payload=_webhook_payload(
            outbox_context,
            retry={"maxAttempts": 2, "backoff": "PT0S"},
        ),
    )

    with outbox_context.session_factory() as session:
        first = OutboxService(session).deliver_due()
    assert first.to_dict() == {"scanned": 1, "delivered": 0, "retried": 1, "dead": 0}
    event = _read_event(outbox_context, event_id)
    assert event.status == "pending"
    assert event.attempts == 1
    assert "HTTP 500" in (event.last_error or "")
    assert event.delivery_response == {
        "kind": "webhook",
        "status": 500,
        "body": {"ok": False},
    }
    assert event.delivery_duration_ms is not None

    with outbox_context.session_factory() as session:
        second = OutboxService(session).deliver_due()
    assert second.to_dict() == {"scanned": 1, "delivered": 0, "retried": 0, "dead": 1}
    event = _read_event(outbox_context, event_id)
    assert event.status == "dead"
    assert event.attempts == 2
    assert event.delivery_response == {
        "kind": "webhook",
        "status": 500,
        "body": {"ok": False},
    }

    outbox_context.state.status = 200
    response = outbox_context.client.post(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{event_id}/replay"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "pending"
    assert body["attempts"] == 0
    assert body["lastError"] is None
    assert body["deliveryResponse"] is None
    assert body["deliveryDurationMs"] is None

    with outbox_context.session_factory() as session:
        replayed = OutboxService(session).deliver_due()
    assert replayed.to_dict() == {"scanned": 1, "delivered": 1, "retried": 0, "dead": 0}
    event = _read_event(outbox_context, event_id)
    assert event.status == "succeeded"
    assert event.attempts == 1
    assert event.delivery_response == {
        "kind": "webhook",
        "status": 200,
        "body": {"ok": True},
    }


def test_non_retryable_webhook_failure_goes_straight_to_dead(
    outbox_context: OutboxContext,
) -> None:
    outbox_context.state.status = 404
    event_id = _add_event(
        outbox_context,
        payload=_webhook_payload(outbox_context, retry={"maxAttempts": 5}),
    )

    with outbox_context.session_factory() as session:
        batch = OutboxService(session).deliver_due()

    assert batch.to_dict() == {"scanned": 1, "delivered": 0, "retried": 0, "dead": 1}
    event = _read_event(outbox_context, event_id)
    assert event.status == "dead"
    assert event.attempts == 1
    assert "HTTP 404" in (event.last_error or "")
    assert event.delivery_response == {
        "kind": "webhook",
        "status": 404,
        "body": {"ok": False},
    }


def test_internal_event_is_marked_delivered(outbox_context: OutboxContext) -> None:
    event_id = _add_event(
        outbox_context,
        topic="ontology.object.updated",
        payload={"objectId": "abc", "objectType": "WorkOrder"},
    )

    with outbox_context.session_factory() as session:
        batch = OutboxService(session).deliver_due()

    assert batch.to_dict() == {"scanned": 1, "delivered": 1, "retried": 0, "dead": 0}
    event = _read_event(outbox_context, event_id)
    assert event.status == "succeeded"
    assert event.delivery_response == {"kind": "event"}
    assert event.delivery_duration_ms is not None


def test_postgres_upsert_delivers_and_is_idempotent(
    outbox_context: OutboxContext,
) -> None:
    engine = _engine_or_skip()
    table = f"writeback_test_{uuid.uuid4().hex[:10]}"
    connection_id = _add_postgres_connection(outbox_context)
    with engine.begin() as connection:
        connection.execute(
            text(
                f'CREATE TABLE public."{table}" ('
                "id text PRIMARY KEY, "
                "status text NOT NULL, "
                "idempotency_key text NOT NULL"
                ")"
            )
        )
    try:
        event_id = _add_event(
            outbox_context,
            payload=_postgres_payload(connection_id, table),
            idempotency_key="PO-1:erp:exec-1",
        )

        with outbox_context.session_factory() as session:
            first = OutboxService(session).deliver_due()
        assert first.to_dict() == {
            "scanned": 1,
            "delivered": 1,
            "retried": 0,
            "dead": 0,
        }
        event = _read_event(outbox_context, event_id)
        assert event.status == "succeeded"
        assert event.attempts == 1
        assert event.delivery_response == {
            "kind": "postgres",
            "operation": "upsert",
            "rowcount": 1,
        }
        with engine.connect() as connection:
            row = connection.execute(
                text(f'SELECT id, status, idempotency_key FROM public."{table}"')
            ).one()
        assert row == ("PO-1", "released", "PO-1:erp:exec-1")

        with outbox_context.session_factory() as session:
            event = session.get(OutboxEvent, event_id)
            assert event is not None
            event.status = "pending"
            event.attempts = 0
            event.processed_at = None
            event.available_at = datetime.now(UTC)
            session.commit()

        with outbox_context.session_factory() as session:
            second = OutboxService(session).deliver_due()
        assert second.to_dict() == {
            "scanned": 1,
            "delivered": 1,
            "retried": 0,
            "dead": 0,
        }
        with engine.connect() as connection:
            count = connection.execute(
                text(f'SELECT count(*) FROM public."{table}"')
            ).scalar_one()
            row = connection.execute(
                text(f'SELECT status, idempotency_key FROM public."{table}"')
            ).one()
        assert count == 1
        assert row == ("released", "PO-1:erp:exec-1")
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP TABLE IF EXISTS public."{table}"'))


def test_postgres_missing_connection_goes_dead(
    outbox_context: OutboxContext,
) -> None:
    event_id = _add_event(
        outbox_context,
        payload=_postgres_payload(
            uuid.uuid4(),
            "missing_target",
            retry={"maxAttempts": 5},
        ),
    )

    with outbox_context.session_factory() as session:
        batch = OutboxService(session).deliver_due()

    assert batch.to_dict() == {"scanned": 1, "delivered": 0, "retried": 0, "dead": 1}
    event = _read_event(outbox_context, event_id)
    assert event.status == "dead"
    assert "connection not found" in (event.last_error or "")
    assert event.delivery_response is None


def test_postgres_update_without_match_goes_dead(
    outbox_context: OutboxContext,
) -> None:
    engine = _engine_or_skip()
    table = f"writeback_test_{uuid.uuid4().hex[:10]}"
    connection_id = _add_postgres_connection(outbox_context)
    with engine.begin() as connection:
        connection.execute(
            text(
                f'CREATE TABLE public."{table}" ('
                "id text PRIMARY KEY, "
                "status text NOT NULL, "
                "idempotency_key text NOT NULL"
                ")"
            )
        )
    try:
        event_id = _add_event(
            outbox_context,
            payload=_postgres_payload(
                connection_id,
                table,
                operation="update",
                values={"id": "PO-MISSING", "status": "released"},
                retry={"maxAttempts": 5},
            ),
        )

        with outbox_context.session_factory() as session:
            batch = OutboxService(session).deliver_due()

        assert batch.to_dict() == {
            "scanned": 1,
            "delivered": 0,
            "retried": 0,
            "dead": 1,
        }
        event = _read_event(outbox_context, event_id)
        assert event.status == "dead"
        assert "matched no rows" in (event.last_error or "")
        assert event.delivery_response is None
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP TABLE IF EXISTS public."{table}"'))


def test_list_detail_and_replay_validation(outbox_context: OutboxContext) -> None:
    event_id = _add_event(
        outbox_context,
        payload={"type": "event", "payload": {"objectId": "abc"}},
        topic="ontology.object.created",
    )

    listing = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events",
        params={"status": "pending"},
    )
    assert listing.status_code == 200
    page = listing.json()
    assert page["total"] == 1
    assert page["items"][0]["id"] == str(event_id)
    assert page["items"][0]["status"] == "pending"

    detail = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{event_id}"
    )
    assert detail.status_code == 200
    assert detail.json()["topic"] == "ontology.object.created"

    conflict = outbox_context.client.post(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{event_id}/replay"
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "OUTBOX_REPLAY_NOT_ALLOWED"

    missing = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{uuid.uuid4()}"
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "OUTBOX_EVENT_NOT_FOUND"

    invalid = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events",
        params={"status": "unknown"},
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "OUTBOX_ERROR"


def test_replay_resets_attempts_and_writes_audit(outbox_context: OutboxContext) -> None:
    event_id = _add_event(
        outbox_context,
        payload={"type": "event", "payload": {"objectId": "abc"}},
        status="dead",
    )

    response = outbox_context.client.post(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events/{event_id}/replay"
    )
    assert response.status_code == 200
    assert response.json()["status"] == "pending"

    with outbox_context.session_factory() as session:
        audits = session.execute(
            text(
                "SELECT event_type, resource_id FROM audit_events "
                "WHERE tenant_id = :tenant_id AND event_type = 'outbox.replayed'"
            ),
            {"tenant_id": outbox_context.tenant_id},
        ).all()
    assert audits == [("outbox.replayed", str(event_id))]


def test_list_events_includes_delivery_response(
    outbox_context: OutboxContext,
) -> None:
    event_id = _add_event(
        outbox_context,
        topic="ontology.object.updated",
        payload={"type": "event", "payload": {"objectId": "abc"}},
    )

    with outbox_context.session_factory() as session:
        OutboxService(session).deliver_due()

    listing = outbox_context.client.get(
        f"/api/v1/projects/{outbox_context.project_id}/outbox-events"
    )
    assert listing.status_code == 200
    item = listing.json()["items"][0]
    assert item["id"] == str(event_id)
    assert item["deliveryResponse"] == {"kind": "event"}
    assert isinstance(item["deliveryDurationMs"], int)
    assert item["deliveryDurationMs"] >= 0


def test_tenant_outbox_listing_filters_dlq_and_project(
    outbox_context: OutboxContext,
) -> None:
    dead_id = _add_event(
        outbox_context,
        topic="mes.retry.failed",
        payload={"kind": "event", "payload": {"x": 1}},
        status="dead",
    )
    with outbox_context.session_factory() as session:
        event = session.get(OutboxEvent, dead_id)
        assert event is not None
        event.attempts = 5
        event.last_error = "external system unavailable"
        session.commit()

    dlq = outbox_context.client.get(
        f"/api/v1/tenants/{outbox_context.tenant_id}/outbox-events?dlq=true"
    )
    assert dlq.status_code == 200, dlq.text
    payload = dlq.json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == str(dead_id)
    assert payload["items"][0]["status"] == "dead"
    assert payload["items"][0]["lastError"] == "external system unavailable"

    scoped = outbox_context.client.get(
        f"/api/v1/tenants/{outbox_context.tenant_id}/outbox-events"
        f"?projectId={outbox_context.project_id}&topic=mes.retry.failed"
    )
    assert scoped.status_code == 200, scoped.text
    assert scoped.json()["total"] == 1
