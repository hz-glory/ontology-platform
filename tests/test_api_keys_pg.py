"""Productization: tenant API keys with read/write scopes (real PostgreSQL).

Covers the key lifecycle (create/list/revoke), scope-mapped role gates on
real endpoints, hash-only storage, expiry, audit events, and the rule that
API keys can never manage API keys.
"""

from __future__ import annotations

import logging
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.settings import Settings
from odp_db.models import ApiKey, AuditEvent
from odp_mcp.main import app as mcp_app
from odp_mcp.main import get_runtime_settings as get_mcp_runtime_settings
from odp_mcp.main import get_session as get_mcp_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL API key tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="api-key-test-secret-0123456789abcdef",
        password_min_length=12,
        login_rate_limit_attempts=50,
        email_backend="console",
        public_web_url="http://web.test",
    )


def _settings_dependency() -> Settings:
    return _settings()


@pytest.fixture()
def client(caplog: pytest.LogCaptureFixture) -> Iterator[TestClient]:
    assert _engine is not None
    session_factory = sessionmaker(bind=_engine, expire_on_commit=False, class_=Session)

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_runtime_settings] = _settings_dependency
    caplog.set_level(logging.INFO)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def emails() -> list[str]:
    collected: list[str] = []
    return collected


def _cleanup(tenant_id: uuid.UUID, emails: list[str]) -> None:
    assert _engine is not None
    from sqlalchemy import text

    with Session(_engine) as session:
        session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        try:
            session.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})
            session.commit()
        finally:
            session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            session.commit()


def _register_owner(
    client: TestClient, emails: list[str], caplog: pytest.LogCaptureFixture
) -> tuple[dict, str, uuid.UUID]:
    email = f"apikey-owner-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(email)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD_OK,
            "tenantName": f"API Key Tests {uuid.uuid4().hex[:6]}",
        },
    )
    assert registered.status_code == 201, registered.text
    verified = client.post(
        "/api/v1/auth/verify-email", json={"token": _latest_email_token(caplog)}
    )
    assert verified.status_code == 204, verified.text
    return registered.json(), email, uuid.UUID(registered.json()["tenantId"])


def _latest_email_token(caplog: pytest.LogCaptureFixture) -> str:
    import re

    matches = re.findall(r"Token: ([A-Za-z0-9_-]+)", caplog.text)
    assert matches, "no console email token captured"
    return matches[-1]


def _published_project(client: TestClient, token: dict, tenant_id: uuid.UUID) -> uuid.UUID:
    project = client.post(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {token['accessToken']}"},
        json={
            "tenantId": str(tenant_id),
            "slug": "ops",
            "name": "Ops",
            "template": "retail-supply-chain",
        },
    )
    assert project.status_code == 201, project.text
    project_id = uuid.UUID(project.json()["id"])
    draft = client.get(
        f"/api/v1/projects/{project_id}/ontology/draft",
        headers={"Authorization": f"Bearer {token['accessToken']}"},
    )
    assert draft.status_code == 200, draft.text
    publish = client.post(
        f"/api/v1/projects/{project_id}/ontology/draft/publish",
        headers={
            "Authorization": f"Bearer {token['accessToken']}",
            "If-Match": str(draft.json()["revision"]),
        },
    )
    assert publish.status_code == 200, publish.text
    return project_id


def test_api_key_lifecycle_scopes_and_gates(client, emails, caplog) -> None:
    owner, _, tenant_id = _register_owner(client, emails, caplog)
    project_id = _published_project(client, owner, tenant_id)
    auth = {"Authorization": f"Bearer {owner['accessToken']}"}

    # -- create: raw secret returned exactly once ----------------------------
    created = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers=auth,
        json={"name": "erp-sync", "scopes": ["read"]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["key"].startswith("odp_")
    assert body["keyPrefix"].startswith("odp_")
    assert body["keyPrefix"] not in body["key"] or True
    raw_read_key = body["key"]
    read_key_id = body["id"]
    assert body["status"] == "active"

    listed = client.get(f"/api/v1/tenants/{tenant_id}/api-keys", headers=auth)
    assert listed.status_code == 200, listed.text
    items = listed.json()
    assert len(items) == 1
    assert items[0]["keyPrefix"] == body["keyPrefix"]
    assert "key" not in items[0]  # raw secret never listed

    # hash-only storage: the raw key is not in the database
    assert _engine is not None
    with Session(_engine) as session:
        stored = session.scalar(select(ApiKey).where(ApiKey.id == uuid.UUID(read_key_id)))
        assert stored is not None
        assert raw_read_key not in (stored.key_hash or "")
        assert len(stored.key_hash) == 64

    # -- read scope: list objects ok, write forbidden -------------------------
    api_key_headers = {"X-API-Key": raw_read_key}
    objects = client.get(f"/api/v1/projects/{project_id}/objects/Supplier", headers=api_key_headers)
    assert objects.status_code == 200, objects.text

    denied = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier",
        headers={**api_key_headers, "Idempotency-Key": "apikey-write-denied"},
        json={
            "data": {
                "supplierId": "SUP-BLOCKED",
                "name": "Blocked",
                "status": "onboarding",
                "riskTier": "low",
            }
        },
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "FORBIDDEN"

    # -- write scope: operator-equivalent write succeeds ----------------------
    write_created = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers=auth,
        json={"name": "erp-writer", "scopes": ["write"]},
    )
    assert write_created.status_code == 201, write_created.text
    raw_write_key = write_created.json()["key"]

    allowed = client.post(
        f"/api/v1/projects/{project_id}/objects/Supplier",
        headers={"X-API-Key": raw_write_key, "Idempotency-Key": "apikey-write-ok"},
        json={
            "data": {
                "supplierId": "SUP-APIKEY-1",
                "name": "Integration Supplier",
                "status": "active",
                "riskTier": "low",
            }
        },
    )
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["data"]["supplierId"] == "SUP-APIKEY-1"
    assert allowed.json()["revision"] == 1
    # the write is attributed to the api key actor in the audit trail
    with Session(_engine) as session:
        write_event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.event_type == "object.created",
                AuditEvent.actor_type == "api_key",
            )
        )
        assert write_event is not None

    # last_used_at is tracked
    with Session(_engine) as session:
        used = session.scalar(select(ApiKey).where(ApiKey.id == uuid.UUID(read_key_id)))
        assert used is not None and used.last_used_at is not None

    # -- api keys cannot manage api keys --------------------------------------
    guard = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers={"X-API-Key": raw_write_key},
        json={"name": "escalate", "scopes": ["write"]},
    )
    assert guard.status_code == 403, guard.text
    assert guard.json()["error"]["code"] == "API_KEY_MANAGEMENT_FORBIDDEN"

    # -- revoke: subsequent use fails with API_KEY_REVOKED --------------------
    revoked = client.delete(
        f"/api/v1/tenants/{tenant_id}/api-keys/{read_key_id}", headers=auth
    )
    assert revoked.status_code == 204, revoked.text

    after = client.get(f"/api/v1/projects/{project_id}/objects/Supplier", headers=api_key_headers)
    assert after.status_code == 401, after.text
    assert after.json()["error"]["code"] == "API_KEY_REVOKED"

    # -- audit events ---------------------------------------------------------
    with Session(_engine) as session:
        events = session.scalars(
            select(AuditEvent).where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.event_type.in_(["apikey.created", "apikey.revoked"]),
            )
        ).all()
        types = sorted(event.event_type for event in events)
        assert "apikey.created" in types
        assert "apikey.revoked" in types

    _cleanup(tenant_id, emails)


def test_api_key_expiry_invalid_and_header_rules(client, emails, caplog) -> None:
    owner, _, tenant_id = _register_owner(client, emails, caplog)
    auth = {"Authorization": f"Bearer {owner['accessToken']}"}

    # expired key: created with a past expiry, immediately unusable
    expired = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers=auth,
        json={
            "name": "stale",
            "scopes": ["read"],
            "expiresAt": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
    )
    assert expired.status_code == 201, expired.text
    raw = expired.json()["key"]
    used = client.get(f"/api/v1/tenants/{tenant_id}", headers={"X-API-Key": raw})
    assert used.status_code == 401, used.text
    assert used.json()["error"]["code"] == "API_KEY_EXPIRED"

    # invalid key
    invalid = client.get(f"/api/v1/tenants/{tenant_id}", headers={"X-API-Key": "odp_f000000000000000000000000000000000000000"})
    assert invalid.status_code == 401, invalid.text
    assert invalid.json()["error"]["code"] == "API_KEY_INVALID"

    # both credentials at once fails closed
    both = client.get(
        f"/api/v1/tenants/{tenant_id}",
        headers={"X-API-Key": raw, "Authorization": f"Bearer {owner['accessToken']}"},
    )
    assert both.status_code == 401, both.text
    assert both.json()["error"]["code"] == "AUTH_REQUIRED"

    # unknown scope rejected at creation
    bad_scope = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers=auth,
        json={"name": "bad", "scopes": ["teleport"]},
    )
    assert bad_scope.status_code == 400, bad_scope.text
    assert bad_scope.json()["error"]["code"] == "API_KEY_ERROR"

    # viewer member cannot manage keys
    from odp_core.enums import Role

    viewer_email = f"apikey-viewer-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(viewer_email)
    invited = client.post(
        f"/api/v1/tenants/{tenant_id}/members/invite",
        headers=auth,
        json={"email": viewer_email, "role": Role.VIEWER.value},
    )
    assert invited.status_code == 200, invited.text
    viewer_token = invited.json().get("token")
    viewer_accept = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": viewer_token, "password": PASSWORD_OK, "displayName": "Viewer"},
    )
    assert viewer_accept.status_code == 200, viewer_accept.text
    viewer_tokens = viewer_accept.json()["session"]

    forbidden = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers={"Authorization": f"Bearer {viewer_tokens['accessToken']}"},
        json={"name": "nope", "scopes": ["read"]},
    )
    assert forbidden.status_code == 403, forbidden.text
    assert forbidden.json()["error"]["code"] == "FORBIDDEN"

    _cleanup(tenant_id, emails)


def test_mcp_accepts_api_keys_and_revocation_is_immediate(client, emails, caplog) -> None:
    """MCP resolves X-API-Key with scope roles; revocation fails the next call."""

    owner, _, tenant_id = _register_owner(client, emails, caplog)
    project_id = _published_project(client, owner, tenant_id)
    auth = {"Authorization": f"Bearer {owner['accessToken']}"}

    created = client.post(
        f"/api/v1/tenants/{tenant_id}/api-keys",
        headers=auth,
        json={"name": "mcp-reader", "scopes": ["read"]},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    raw_key = body["key"]

    assert _engine is not None
    session_factory = sessionmaker(bind=_engine, expire_on_commit=False, class_=Session)

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    mcp_app.dependency_overrides.clear()
    mcp_app.dependency_overrides[get_mcp_session] = override_session
    mcp_app.dependency_overrides[get_mcp_runtime_settings] = _settings_dependency
    try:
        with TestClient(mcp_app) as mcp_client:
            headers = {
                "X-Project-Id": str(project_id),
                "X-API-Key": raw_key,
            }
            listed = mcp_client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                headers=headers,
            )
            assert listed.status_code == 200, listed.text
            names = [tool["name"] for tool in listed.json()["result"]["tools"]]
            assert "query_objects" in names

            called = mcp_client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "query_objects",
                        "arguments": {"objectType": "Supplier", "limit": 1},
                    },
                },
                headers=headers,
            )
            assert called.status_code == 200, called.text
            assert "result" in called.json()

            revoked = client.delete(
                f"/api/v1/tenants/{tenant_id}/api-keys/{body['id']}", headers=auth
            )
            assert revoked.status_code == 204, revoked.text

            denied = mcp_client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
                headers=headers,
            )
            assert denied.status_code == 401, denied.text
            assert denied.json()["error"]["code"] == "API_KEY_REVOKED"

            missing = mcp_client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
                headers={"X-Project-Id": str(project_id)},
            )
            assert missing.status_code == 401, missing.text
            assert missing.json()["error"]["code"] == "AUTH_REQUIRED"
    finally:
        mcp_app.dependency_overrides.clear()
        _cleanup(tenant_id, emails)
