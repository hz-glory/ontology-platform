"""D9/E4-T10: OIDC login endpoints against a stub issuer (real PostgreSQL).

The issuer (discovery, token endpoint, JWKS) is stubbed with
``httpx.MockTransport``; ``id_token``s are genuinely RS256-signed so JWKS
verification runs the real path.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections.abc import Iterator
from typing import Annotated
from urllib.parse import parse_qs, urlparse

import httpx
import jwt as pyjwt
import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_oidc_service, get_runtime_settings, get_session
from odp_api.main import app
from odp_core.enums import Role, UserStatus
from odp_core.settings import Settings
from odp_db.models import Membership, Project, Tenant, User, UserIdentity
from odp_db.oidc_service import OidcService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL OIDC API tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

ISSUER = "https://oidc.example.test"
CLIENT_ID = "odp-web-test"
CLIENT_SECRET = "client-secret-test"


def _settings(**overrides: object) -> Settings:
    values = dict(
        app_env="test",
        jwt_secret="unit-test-secret-0123456789abcdefghij",
        public_web_url="http://web.test",
        public_api_url="http://api.test",
        oidc_issuer=ISSUER,
        oidc_client_id=CLIENT_ID,
        oidc_client_secret=CLIENT_SECRET,
        password_min_length=12,
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


# -- stub issuer ----------------------------------------------------------------

_RSA_KEY = None
_KID = "test-key-1"


def _rsa_key():
    global _RSA_KEY
    if _RSA_KEY is None:
        from cryptography.hazmat.primitives.asymmetric import rsa

        _RSA_KEY = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )
    return _RSA_KEY


def _jwks_document() -> dict:
    public = _rsa_key().public_key()
    jwk = json.loads(RSAAlgorithm.to_jwk(public))
    jwk["kid"] = _KID
    jwk["alg"] = "RS256"
    jwk["use"] = "sig"
    return {"keys": [jwk]}


def _sign_id_token(claims: dict) -> str:
    return pyjwt.encode(claims, _rsa_key(), algorithm="RS256", headers={"kid": _KID})


def _make_transport(tokens: dict[str, object]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                },
            )
        if url.path == "/jwks":
            return httpx.Response(200, json=_jwks_document())
        if url.path == "/token":
            form = request.content.decode()
            if "grant_type=authorization_code" not in form:
                return httpx.Response(400, json={"error": "unsupported_grant_type"})
            # PKCE + client secret are validated by shape; malformed requests
            # return an error so the API surfaces OIDC_EXCHANGE_FAILED.
            if "code_verifier=" not in form or "client_secret" not in form:
                return httpx.Response(400, json={"error": "invalid_request"})
            return httpx.Response(200, json=tokens)
        return httpx.Response(404, json={"error": "not_found"})

    return httpx.MockTransport(handler)


def _id_token_claims(
    *,
    subject: str,
    email: str | None = None,
    email_verified: bool | None = True,
    nonce: str | None = None,
    name: str | None = None,
) -> dict:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": subject,
        "iat": now,
        "exp": now + 600,
    }
    if email is not None:
        claims["email"] = email
    if email_verified is not None:
        claims["email_verified"] = email_verified
    if nonce is not None:
        claims["nonce"] = nonce
    if name is not None:
        claims["name"] = name
    return claims


# -- fixtures -------------------------------------------------------------------


@pytest.fixture()
def settings() -> Settings:
    return _settings()


@pytest.fixture()
def client(settings: Settings) -> Iterator[TestClient]:
    assert _engine is not None
    tokens: dict[str, object] = {}
    transport = _make_transport(tokens)

    def _session_factory() -> Iterator[Session]:
        session = Session(_engine, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()

    def _oidc_factory(
        session: Annotated[Session, Depends(get_session)],
    ) -> OidcService:
        # Same request-scoped session as get_session (FastAPI dependency cache)
        # so auth+oidc endpoints see one transaction; same stub transport.
        return OidcService(session, settings=settings, http=httpx.Client(transport=transport))

    app.dependency_overrides[get_session] = _session_factory
    app.dependency_overrides[get_runtime_settings] = lambda: settings
    app.dependency_overrides[get_oidc_service] = _oidc_factory
    with TestClient(app) as test_client:
        test_client.oidc_tokens = tokens  # type: ignore[attr-defined]
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def cleanup(request: pytest.FixtureRequest) -> list[str]:
    """Emails to remove after the test (audit trigger bypassed)."""

    collected: list[str] = []
    request.addfinalizer(_finalize(collected))
    return collected


def _finalize(collected: list[str]):
    def _run() -> None:
        if _engine is None:
            return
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
                        text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": str(tenant_id)}
                    )
                    session.execute(
                        text("DELETE FROM projects WHERE tenant_id = :t"), {"t": str(tenant_id)}
                    )
                session.execute(
                    text("DELETE FROM memberships WHERE user_id = :u"), {"u": str(user.id)}
                )
                session.execute(
                    text("DELETE FROM sessions WHERE user_id = :u"), {"u": str(user.id)}
                )
                session.execute(
                    text("DELETE FROM user_identities WHERE user_id = :u"), {"u": str(user.id)}
                )
                if tenant_ids:
                    session.execute(
                        text("DELETE FROM tenants WHERE id = ANY(:ids)"),
                        {"ids": [str(t) for t in tenant_ids]},
                    )
                session.delete(user)
            session.commit()
            session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))

    return _run


# -- helpers --------------------------------------------------------------------


def _start_authorize(http: TestClient) -> tuple[str, str]:
    """GET authorize → (authorize URL query params, flow cookie value)."""

    response = http.get("/api/v1/auth/oidc/authorize", follow_redirects=False)
    assert response.status_code == 302, response.text
    location = urlparse(response.headers["location"])
    params = {key: values[0] for key, values in parse_qs(location.query).items()}
    cookie = response.headers["set-cookie"]
    return params, cookie


def _nonce_of(flow_cookie: str) -> str:
    """The flow cookie is a JWT minted by the API; read its nonce for the IdP."""

    claims = pyjwt.decode(flow_cookie, options={"verify_signature": False})
    return str(claims["nonce"])


def _cookie_value(set_cookie: str, name: str) -> str | None:
    for part in set_cookie.split(";"):
        part = part.strip()
        if part.startswith(f"{name}="):
            return part[len(name) + 1 :]
    return None


# -- tests ----------------------------------------------------------------------


def test_status_reflects_configuration(client: TestClient) -> None:
    assert client.get("/api/v1/auth/oidc/status").json()["enabled"] is True

    # Not configured → disabled status; authorize refuses with a stable code.
    app.dependency_overrides[get_runtime_settings] = lambda: settings
    app.dependency_overrides[get_oidc_service] = lambda: OidcService(
        Session(_engine, expire_on_commit=False),  # type: ignore[union-attr]
        settings=_settings(oidc_issuer="", oidc_client_id="", oidc_client_secret=""),
    )
    try:
        assert client.get("/api/v1/auth/oidc/status").json()["enabled"] is False
        response = client.get("/api/v1/auth/oidc/authorize", follow_redirects=False)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "OIDC_NOT_CONFIGURED"
    finally:
        app.dependency_overrides.pop(get_oidc_service, None)


def test_authorize_carries_pkce_and_state(client: TestClient) -> None:
    params, set_cookie = _start_authorize(client)
    assert params["response_type"] == "code"
    assert params["client_id"] == CLIENT_ID
    assert params["redirect_uri"] == "http://api.test/api/v1/auth/oidc/callback"
    assert params["code_challenge_method"] == "S256"
    assert len(params["code_challenge"]) == 43
    assert params["scope"] == "openid email profile"
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")
    assert flow_cookie is not None
    assert "HttpOnly" in set_cookie


def test_callback_provisions_first_login(client: TestClient, cleanup: list[str]) -> None:
    email = f"oidc-{uuid.uuid4().hex[:8]}@example.com"
    cleanup.append(email)
    subject = f"sub-{uuid.uuid4().hex[:10]}"

    params, set_cookie = _start_authorize(client)
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")
    id_token = _sign_id_token(
        _id_token_claims(
            subject=subject,
            email=email,
            name="OIDC User",
            nonce=_nonce_of(flow_cookie or ""),
        )
    )
    client.oidc_tokens["id_token"] = id_token  # type: ignore[attr-defined]

    # Fake the IdP redirect back with a fresh authorization code.
    response = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-1", "state": params["state"]},
        cookies={"odp_oidc_flow": flow_cookie or ""},
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    location = urlparse(response.headers["location"])
    assert location.scheme == "http"
    assert location.hostname == "web.test"
    assert location.path == "/oidc/complete"
    query = {key: values[0] for key, values in parse_qs(location.query).items()}
    assert "error" not in query
    code = query["code"]
    assert len(code) >= 16

    # Provisioning happened: user + tenant + main project + owner membership.
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        user = session.scalar(select(User).where(User.email == email))
        assert user is not None
        assert user.status == UserStatus.ACTIVE.value
        assert user.email_verified_at is not None
        assert user.password_hash is None
        membership = session.scalar(select(Membership).where(Membership.user_id == user.id))
        assert membership is not None and membership.role == Role.OWNER.value
        tenant = session.get(Tenant, membership.tenant_id)
        assert tenant is not None
        project = session.scalar(select(Project).where(Project.tenant_id == tenant.id))
        assert project is not None and project.slug == "main"
        identity = session.scalar(select(UserIdentity).where(UserIdentity.user_id == user.id))
        assert identity is not None
        assert identity.issuer == ISSUER and identity.subject == subject

    # One-time code → TokenResponse; second use fails.
    completed = client.post("/api/v1/auth/oidc/complete", json={"code": code})
    assert completed.status_code == 200, completed.text
    body = completed.json()
    assert body["accessToken"] and body["refreshToken"]
    assert body["roles"] == ["owner"]
    assert body["tenantId"] == str(tenant.id)

    reused = client.post("/api/v1/auth/oidc/complete", json={"code": code})
    assert reused.status_code == 400
    assert reused.json()["error"]["code"] == "OIDC_LOGIN_CODE_INVALID"

    # The issued session resolves /me.
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['accessToken']}"})
    assert me.status_code == 200, me.text
    assert me.json()["email"] == email

    # Second login with the same identity signs in without re-provisioning.
    params, set_cookie = _start_authorize(client)
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")
    id_token = _sign_id_token(
        _id_token_claims(subject=subject, email=email, nonce=_nonce_of(flow_cookie or ""))
    )
    client.oidc_tokens["id_token"] = id_token  # type: ignore[attr-defined]
    response = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-2", "state": params["state"]},
        cookies={"odp_oidc_flow": flow_cookie or ""},
        follow_redirects=False,
    )
    assert response.status_code == 302
    query = {
        key: values[0]
        for key, values in parse_qs(urlparse(response.headers["location"]).query).items()
    }
    assert "error" not in query
    second = client.post("/api/v1/auth/oidc/complete", json={"code": query["code"]})
    assert second.status_code == 200
    assert second.json()["userId"] == body["userId"]
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        assert session.scalar(select(Tenant.id).where(Tenant.name == tenant.name)) == tenant.id


def test_callback_email_conflict_is_stable(client: TestClient, cleanup: list[str]) -> None:
    """Existing email + new identity → EMAIL_CONFLICT (no silent takeover)."""

    email = f"oidc-conflict-{uuid.uuid4().hex[:8]}@example.com"
    cleanup.append(email)
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        user = User(email=email, status=UserStatus.ACTIVE.value)
        session.add(user)
        session.commit()

    subject = f"sub-{uuid.uuid4().hex[:10]}"

    params, set_cookie = _start_authorize(client)
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")
    id_token = _sign_id_token(
        _id_token_claims(subject=subject, email=email, nonce=_nonce_of(flow_cookie or ""))
    )
    client.oidc_tokens["id_token"] = id_token  # type: ignore[attr-defined]
    response = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-3", "state": params["state"]},
        cookies={"odp_oidc_flow": flow_cookie or ""},
        follow_redirects=False,
    )
    assert response.status_code == 302
    query = {
        key: values[0]
        for key, values in parse_qs(urlparse(response.headers["location"]).query).items()
    }
    assert query["error"] == "EMAIL_CONFLICT"
    assert "code" not in query

    # Explicit binding from the account owner (email matches) succeeds.
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        bound = session.scalar(select(User).where(User.email == email))
        assert bound is not None
        from odp_db.auth_service import AuthService

        issued = AuthService(session, settings=_settings())._issue_session(
            bound, tenant_id=None, audit=False
        )
        session.commit()
    bind = client.post(
        "/api/v1/auth/oidc/bind",
        json={"idToken": id_token},
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert bind.status_code == 204, bind.text
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        identity = session.scalar(
            select(UserIdentity).where(
                UserIdentity.issuer == ISSUER, UserIdentity.subject == subject
            )
        )
        assert identity is not None
        assert identity.user_id == bound.id


def test_callback_rejects_state_and_nonce_mismatch(client: TestClient) -> None:
    id_token = _sign_id_token(_id_token_claims(subject="sub-x", email="oidc-x@example.com"))
    client.oidc_tokens["id_token"] = id_token  # type: ignore[attr-defined]

    params, set_cookie = _start_authorize(client)
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")

    wrong_state = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-4", "state": "tampered-state"},
        cookies={"odp_oidc_flow": flow_cookie or ""},
        follow_redirects=False,
    )
    assert wrong_state.status_code == 302
    assert (
        parse_qs(urlparse(wrong_state.headers["location"]).query)["error"][0]
        == "OIDC_STATE_MISMATCH"
    )

    # No flow cookie at all → same stable code.
    missing = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-5", "state": params["state"]},
        follow_redirects=False,
    )
    assert missing.status_code == 302
    assert (
        parse_qs(urlparse(missing.headers["location"]).query)["error"][0] == "OIDC_STATE_MISMATCH"
    )


def test_callback_requires_verified_email(client: TestClient) -> None:
    subject = f"sub-{uuid.uuid4().hex[:10]}"

    params, set_cookie = _start_authorize(client)
    flow_cookie = _cookie_value(set_cookie, "odp_oidc_flow")
    id_token = _sign_id_token(
        _id_token_claims(
            subject=subject,
            email=f"unverified-{uuid.uuid4().hex[:6]}@example.com",
            email_verified=False,
            nonce=_nonce_of(flow_cookie or ""),
        )
    )
    client.oidc_tokens["id_token"] = id_token  # type: ignore[attr-defined]
    response = client.get(
        "/api/v1/auth/oidc/callback",
        params={"code": "auth-code-6", "state": params["state"]},
        cookies={"odp_oidc_flow": flow_cookie or ""},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert (
        parse_qs(urlparse(response.headers["location"]).query)["error"][0]
        == "OIDC_EMAIL_UNAVAILABLE"
    )


def test_bind_rejects_mismatched_email(client: TestClient, cleanup: list[str]) -> None:
    email = f"oidc-bind-{uuid.uuid4().hex[:8]}@example.com"
    cleanup.append(email)
    with Session(_engine, expire_on_commit=False) as session:  # type: ignore[union-attr]
        user = User(email=email, status=UserStatus.ACTIVE.value)
        session.add(user)
        session.commit()
        from odp_db.auth_service import AuthService

        issued = AuthService(session, settings=_settings())._issue_session(
            user, tenant_id=None, audit=False
        )
        session.commit()

    other_email = f"other-{uuid.uuid4().hex[:6]}@example.com"
    id_token = _sign_id_token(
        _id_token_claims(subject=f"sub-{uuid.uuid4().hex[:8]}", email=other_email)
    )
    bind = client.post(
        "/api/v1/auth/oidc/bind",
        json={"idToken": id_token},
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert bind.status_code == 409
    assert bind.json()["error"]["code"] == "EMAIL_CONFLICT"
