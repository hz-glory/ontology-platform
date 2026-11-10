"""D9/E4-T2: password authentication HTTP endpoints (real PostgreSQL)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_session
from odp_api.main import app
from odp_db.models import User

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL auth API tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


@pytest.fixture()
def client() -> Iterator[TestClient]:
    assert _engine is not None
    from sqlalchemy.orm import Session as OrmSession

    def _session_factory() -> Iterator[OrmSession]:
        session = OrmSession(_engine, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _session_factory
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def emails(request: pytest.FixtureRequest) -> list[str]:
    collected: list[str] = []
    request.addfinalizer(_finalize_cleanups(collected))
    return collected


def _finalize_cleanups(collected: list[str]):
    def _cleanup() -> None:
        if _engine is None:
            return
        from odp_db.models import Membership

        with Session(_engine, expire_on_commit=False) as session:
            session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            for email in collected:
                user = session.scalar(select(User).where(User.email == email))
                if user is None:
                    continue
                tenant_ids = list(
                    session.scalars(
                        select(Membership.tenant_id).where(Membership.user_id == user.id)
                    )
                )
                for tenant_id in tenant_ids:
                    session.execute(
                        text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id}
                    )
                    session.execute(
                        text("DELETE FROM projects WHERE tenant_id = :t"), {"t": tenant_id}
                    )
                session.execute(
                    text("DELETE FROM memberships WHERE user_id = :u"), {"u": str(user.id)}
                )
                session.execute(
                    text("DELETE FROM sessions WHERE user_id = :u"), {"u": str(user.id)}
                )
                if tenant_ids:
                    session.execute(
                        text("DELETE FROM tenants WHERE id = ANY(:ids)"),
                        {"ids": [str(t) for t in tenant_ids]},
                    )
                session.execute(text("DELETE FROM login_attempts WHERE email = :e"), {"e": email})
                session.delete(user)
            session.commit()
            session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))

    return _cleanup


def _register(client: TestClient, emails: list[str], *, tenant_slug: str | None = None):
    email = f"api-auth-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(email)
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD_OK,
            "tenantName": f"API Auth {uuid.uuid4().hex[:6]}",
            **({"tenantSlug": tenant_slug} if tenant_slug else {}),
        },
    )
    assert response.status_code == 201, response.text
    return email, response.json()


# -- happy path ----------------------------------------------------------------


def test_register_login_me_patch_sessions_roundtrip(client, emails) -> None:
    http = client
    email, body = _register(http, emails)
    assert body["accessToken"]
    assert body["refreshToken"]
    assert body["roles"] == ["owner"]
    assert body["accessExpiresIn"] >= 60

    tokens = body
    me = http.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"})
    assert me.status_code == 200, me.text
    assert me.json()["email"] == email
    assert me.json()["status"] == "pending_verification"
    assert me.json()["tenantId"] == tokens["tenantId"]

    patched = http.patch(
        "/api/v1/auth/me",
        json={"displayName": "Renamed User"},
        headers={"Authorization": f"Bearer {tokens['accessToken']}"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["displayName"] == "Renamed User"

    sessions = http.get(
        "/api/v1/auth/me/sessions",
        headers={"Authorization": f"Bearer {tokens['accessToken']}"},
    )
    assert sessions.status_code == 200
    listed = sessions.json()
    assert len(listed) == 1 and listed[0]["id"] == tokens["sessionId"]

    refreshed = http.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert refreshed.status_code == 200
    rotated = refreshed.json()
    assert rotated["sessionId"] != tokens["sessionId"]

    # The access token from before the rotation now points at a revoked session.
    stale = http.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"}
    )
    assert stale.status_code == 401
    assert stale.json()["error"]["code"] == "SESSION_REVOKED"


def test_login_logout_cycle(client, emails) -> None:
    http = client
    email, _ = _register(http, emails)
    login = http.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD_OK})
    assert login.status_code == 200, login.text
    tokens = login.json()

    logout = http.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
    assert logout.status_code == 204

    me = http.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"})
    assert me.status_code == 401
    assert me.json()["error"]["code"] == "SESSION_REVOKED"

    replay = http.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_INVALID"

    # Logout is idempotent.
    again = http.post("/api/v1/auth/logout", json={"refreshToken": tokens["refreshToken"]})
    assert again.status_code == 204


def test_session_revocation_endpoint(client, emails) -> None:
    http = client
    email, tokens = _register(http, emails)
    second = http.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD_OK})
    second_tokens = second.json()
    assert second_tokens["sessionId"] != tokens["sessionId"]

    delete = http.delete(
        f"/api/v1/auth/me/sessions/{second_tokens['sessionId']}",
        headers={"Authorization": f"Bearer {tokens['accessToken']}"},
    )
    assert delete.status_code == 204

    sessions = http.get(
        "/api/v1/auth/me/sessions",
        headers={"Authorization": f"Bearer {tokens['accessToken']}"},
    )
    active_ids = [row["id"] for row in sessions.json()]
    assert second_tokens["sessionId"] not in active_ids
    assert tokens["sessionId"] in active_ids

    # The revoked session's refresh token no longer works.
    replay = http.post("/api/v1/auth/refresh", json={"refreshToken": second_tokens["refreshToken"]})
    assert replay.status_code == 401


# -- error surface ---------------------------------------------------------------


def test_register_error_codes(client, emails) -> None:
    http = client
    email, _ = _register(http, emails)
    duplicate = http.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD_OK, "tenantName": "Dup"},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "EMAIL_ALREADY_EXISTS"

    weak = http.post(
        "/api/v1/auth/register",
        json={
            "email": f"w-{uuid.uuid4().hex[:8]}@example.com",
            "password": "short-pass",
            "tenantName": "T",
        },
    )
    assert weak.status_code == 422
    assert weak.json()["error"]["code"] == "WEAK_PASSWORD"


def test_login_error_and_me_guard(client, emails) -> None:
    http = client
    missing = http.post(
        "/api/v1/auth/login",
        json={
            "email": f"ghost-{uuid.uuid4().hex[:8]}@example.com",
            "password": "long-enough-password-x",
        },
    )
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "INVALID_CREDENTIALS"

    no_token = http.get("/api/v1/auth/me")
    assert no_token.status_code == 401
    assert no_token.json()["error"]["code"] == "AUTH_REQUIRED"

    dev = http.get("/api/v1/auth/me", headers={"Authorization": "Bearer dev-only"})
    assert dev.status_code == 401
