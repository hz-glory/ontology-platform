"""D9/E4-T2/T3: password authentication HTTP endpoints (real PostgreSQL)."""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_auth_service, get_session
from odp_api.main import app
from odp_core.enums import AuthTokenType, Role
from odp_core.settings import Settings
from odp_db.auth_service import AuthService
from odp_db.models import (
    AuthSession,
    AuthToken,
    Membership,
    User,
)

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


# -- D9-T3: email verification / password reset / invitations (API) ---------------


def _auth_test_settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret="unit-test-secret-0123456789abcdefghij",
        password_min_length=12,
        login_rate_limit_attempts=10,
        login_rate_limit_window_seconds=3600,
        email_backend="console",
        public_web_url="http://web.test",
    )


def _override_auth_console(http: TestClient) -> None:
    console = _auth_test_settings()

    def _override(
        session: Annotated[Session, Depends(get_session)],
    ) -> AuthService:
        return AuthService(session, settings=console)

    app.dependency_overrides[get_auth_service] = _override


def _restore_auth(http: TestClient) -> None:
    app.dependency_overrides.pop(get_auth_service, None)


def _latest_email_token(caplog: pytest.LogCaptureFixture) -> str:
    """Extract the token from the most recent console email log record."""

    tokens: list[str] = []
    for record in caplog.records:
        tokens.extend(re.findall(r"Token: ([\S]+)", record.getMessage()))
    assert tokens, "expected a console transactional email containing a token"
    return tokens[-1]


def _sha256_hex(token: str) -> str:
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()


def _invite(emails: list[str], *, host_email: str, invite_email: str, role: Role) -> str:
    """Create an invitation through the service with a dedicated session."""

    assert _engine is not None
    with Session(_engine, expire_on_commit=False) as session:
        service = AuthService(session, settings=_auth_test_settings())
        host = session.scalar(select(User).where(User.email == host_email))
        assert host is not None
        tenant_id = session.scalar(
            select(Membership.tenant_id).where(Membership.user_id == host.id)
        )
        assert tenant_id is not None
        raw = service.create_invitation(tenant_id=tenant_id, email=invite_email, role=role)
        session.commit()
        emails.append(invite_email)
    return raw


def test_verify_email_endpoint_activates_account(client, emails, caplog) -> None:
    http = client
    _override_auth_console(http)
    try:
        caplog.set_level(logging.INFO, logger="odp.email")
        email, tokens = _register(http, emails)
        verification = _latest_email_token(caplog)

        ok = http.post("/api/v1/auth/verify-email", json={"token": verification})
        assert ok.status_code == 204, ok.text

        me = http.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"}
        )
        assert me.json()["status"] == "active"

        with Session(_engine, expire_on_commit=False) as session:  # consumed once
            row = session.scalar(
                select(AuthToken).where(
                    AuthToken.token_hash == _sha256_hex(verification),
                    AuthToken.type == AuthTokenType.EMAIL_VERIFICATION.value,
                )
            )
            assert row is not None and row.consumed_at is not None

        replay = http.post("/api/v1/auth/verify-email", json={"token": verification})
        assert replay.status_code == 400
        assert replay.json()["error"]["code"] == "TOKEN_INVALID"

        assert (
            http.post("/api/v1/auth/resend-verification", json={"email": email}).status_code == 204
        )
        ghost = http.post(
            "/api/v1/auth/resend-verification",
            json={"email": f"ghost-{uuid.uuid4().hex[:8]}@example.com"},
        )
        assert ghost.status_code == 204  # no enumeration
    finally:
        _restore_auth(http)


def test_forgot_reset_password_endpoints(client, emails, caplog) -> None:
    http = client
    _override_auth_console(http)
    caplog.set_level(logging.INFO, logger="odp.email")
    try:
        email, tokens = _register(http, emails)

        forgot = http.post("/api/v1/auth/forgot-password", json={"email": email})
        assert forgot.status_code == 204
        ghost = http.post(
            "/api/v1/auth/forgot-password",
            json={"email": f"ghost-{uuid.uuid4().hex[:8]}@example.com"},
        )
        assert ghost.status_code == 204  # identical response, no enumeration
        reset_token = _latest_email_token(caplog)
        assert reset_token != tokens["refreshToken"]

        weak = http.post(
            "/api/v1/auth/reset-password", json={"token": reset_token, "newPassword": "short-pw"}
        )
        assert weak.status_code == 422
        assert weak.json()["error"]["code"] == "WEAK_PASSWORD"

        reset = http.post(
            "/api/v1/auth/reset-password",
            json={"token": reset_token, "newPassword": "brand-new-strong-passphrase"},
        )
        assert reset.status_code == 204, reset.text

        old_login = http.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD_OK})
        assert old_login.status_code == 401
        new_login = http.post(
            "/api/v1/auth/login", json={"email": email, "password": "brand-new-strong-passphrase"}
        )
        assert new_login.status_code == 200

        with Session(_engine, expire_on_commit=False) as session:
            row = session.get(AuthSession, tokens["sessionId"])
            assert row is not None and row.status == "revoked"  # password change killed it
    finally:
        _restore_auth(http)


def test_accept_invite_endpoint_and_session(client, emails) -> None:
    http = client
    email, tokens = _register(http, emails)

    invitee_email = f"invited-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(invitee_email)
    raw = _invite(emails, host_email=email, invite_email=invitee_email, role=Role.ADMIN)

    accepted = http.post("/api/v1/auth/accept-invite", json={"token": raw, "password": PASSWORD_OK})
    assert accepted.status_code == 200, accepted.text
    body = accepted.json()
    assert body["createdUser"] is True
    assert body["session"]["accessToken"]
    assert body["session"]["roles"] == ["admin"]
    assert body["tenantId"] == tokens["tenantId"]

    me = http.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {body['session']['accessToken']}"}
    )
    assert me.status_code == 200
    assert me.json()["email"] == invitee_email
    assert me.json()["status"] == "active"

    # Re-inviting the same address links the now-existing account, no session.
    raw_existing = _invite(emails, host_email=email, invite_email=invitee_email, role=Role.VIEWER)
    link = http.post("/api/v1/auth/accept-invite", json={"token": raw_existing})
    assert link.status_code == 200
    assert link.json()["createdUser"] is False
    assert link.json()["session"] is None

    with Session(_engine, expire_on_commit=False) as session:
        new_user = session.scalar(select(User).where(User.email == invitee_email))
        assert new_user is not None
        memberships = session.scalars(
            select(Membership).where(
                Membership.user_id == new_user.id,
                Membership.tenant_id == uuid.UUID(tokens["tenantId"]),
            )
        ).all()
        assert len(memberships) == 1  # not duplicated by the second invite
        assert memberships[0].role == "admin"
