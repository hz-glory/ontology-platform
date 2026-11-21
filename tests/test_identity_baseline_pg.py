"""Identity baseline on real PostgreSQL (P0-7).

Covers self-service password change, TOTP enrollment/challenge/recovery,
OIDC identity listing, and tenant timezone exposure to the Web read chain.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import struct
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.settings import Settings

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL identity baseline tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
PASSWORD = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="identity-baseline-secret-0123456789abcdef",
        password_min_length=12,
        login_rate_limit_attempts=50,
        email_backend="console",
        public_web_url="http://web.test",
    )


@pytest.fixture()
def client(caplog: pytest.LogCaptureFixture) -> Iterator[TestClient]:
    assert _engine is not None
    factory = sessionmaker(bind=_engine, expire_on_commit=False, class_=Session)

    def override_session() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_runtime_settings] = lambda: _settings()
    caplog.set_level(logging.INFO)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _token(caplog: pytest.LogCaptureFixture) -> str:
    matches = re.findall(r"Token: ([A-Za-z0-9_-]+)", caplog.text)
    assert matches
    return matches[-1]


def _register(client: TestClient, caplog: pytest.LogCaptureFixture) -> tuple[dict, uuid.UUID, str]:
    email = f"identity-{uuid.uuid4().hex[:8]}@example.com"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "tenantName": f"Identity {uuid.uuid4().hex[:6]}",
        },
    )
    assert response.status_code == 201, response.text
    verified = client.post("/api/v1/auth/verify-email", json={"token": _token(caplog)})
    assert verified.status_code == 204, verified.text
    return response.json(), uuid.UUID(response.json()["tenantId"]), email


def _auth(payload: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {payload['accessToken']}"}


def _cleanup(tenant_id: uuid.UUID) -> None:
    assert _engine is not None
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        connection.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": str(tenant_id)})
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _totp(secret: str, counter: int | None = None) -> str:
    padded = secret + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded, casefold=True)
    step = counter if counter is not None else int(datetime.now(UTC).timestamp()) // 30
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{binary % 1_000_000:06d}"


def test_change_password_and_identity_flags(client: TestClient, caplog) -> None:
    owner, tenant_id, email = _register(client, caplog)
    headers = _auth(owner)

    try:
        me = client.get("/api/v1/auth/me", headers=headers)
        assert me.status_code == 200, me.text
        assert me.json()["mfaEnabled"] is False
        assert me.json()["oidcLinked"] is False

        wrong = client.post(
            "/api/v1/auth/change-password",
            headers=headers,
            json={"currentPassword": "not-the-password", "newPassword": "another-valid-secret-1"},
        )
        assert wrong.status_code == 400
        assert wrong.json()["error"]["code"] == "INVALID_CURRENT_PASSWORD"

        changed = client.post(
            "/api/v1/auth/change-password",
            headers=headers,
            json={"currentPassword": PASSWORD, "newPassword": "another-valid-secret-1"},
        )
        assert changed.status_code == 204, changed.text

        old_login = client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert old_login.status_code == 401
        new_login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "another-valid-secret-1"},
        )
        assert new_login.status_code == 200, new_login.text

        identities = client.get("/api/v1/auth/oidc/identities", headers=headers)
        assert identities.status_code == 200
        assert identities.json() == []
    finally:
        _cleanup(tenant_id)


def test_totp_enrollment_challenge_and_recovery(client: TestClient, caplog) -> None:
    owner, tenant_id, email = _register(client, caplog)
    headers = _auth(owner)

    try:
        setup = client.post("/api/v1/auth/mfa/setup", headers=headers, json={})
        assert setup.status_code == 200, setup.text
        secret = setup.json()["secret"]
        assert setup.json()["otpauthUri"].startswith("otpauth://totp/ODP:")

        enabled = client.post(
            "/api/v1/auth/mfa/enable",
            headers=headers,
            json={"code": _totp(secret)},
        )
        assert enabled.status_code == 200, enabled.text
        recovery = enabled.json()["recoveryCodes"]
        assert len(recovery) == 10

        me = client.get("/api/v1/auth/me", headers=headers)
        assert me.json()["mfaEnabled"] is True

        challenge_response = client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert challenge_response.status_code == 200, challenge_response.text
        challenge = challenge_response.json()
        assert challenge["mfaRequired"] is True
        assert "accessToken" not in challenge

        bad = client.post(
            "/api/v1/auth/mfa/verify",
            json={"challengeToken": challenge["challengeToken"], "code": "000000"},
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "MFA_INVALID_CODE"

        good = client.post(
            "/api/v1/auth/mfa/verify",
            json={"challengeToken": challenge["challengeToken"], "code": _totp(secret)},
        )
        assert good.status_code == 200, good.text
        assert good.json()["accessToken"]

        second = client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        ).json()
        recovered = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challengeToken": second["challengeToken"],
                "recoveryCode": recovery[0],
            },
        )
        assert recovered.status_code == 200, recovered.text

        disabled = client.post(
            "/api/v1/auth/mfa/disable",
            headers=headers,
            json={"code": _totp(secret)},
        )
        assert disabled.status_code == 204, disabled.text
        final = client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
        )
        assert final.status_code == 200
        assert final.json()["accessToken"]
    finally:
        _cleanup(tenant_id)


def test_project_context_exposes_tenant_timezone(client: TestClient, caplog) -> None:
    owner, tenant_id, email = _register(client, caplog)
    try:
        projects = client.get("/api/v1/projects", headers=_auth(owner))
        assert projects.status_code == 200, projects.text
        assert projects.json()
        assert projects.json()[0]["tenantTimezone"] == "UTC"

        assert _engine is not None
        with _engine.begin() as connection:
            connection.execute(
                text("UPDATE tenants SET timezone = :tz WHERE id = :t"),
                {"tz": "Asia/Shanghai", "t": str(tenant_id)},
            )
        updated = client.get("/api/v1/projects", headers=_auth(owner))
        assert updated.json()[0]["tenantTimezone"] == "Asia/Shanghai"
    finally:
        _cleanup(tenant_id)
