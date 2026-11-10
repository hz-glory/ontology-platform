"""D9/E4-T4: AUTH_MODE=jwt principal boundary over tenant-scoped routes (real PG)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt as pyjwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.enums import MembershipStatus, Role, SessionStatus, UserStatus
from odp_core.settings import Settings
from odp_db.auth_service import AuthService
from odp_db.models import AuthSession, Membership, Project, User

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the auth boundary tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _jwt_settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="boundary-test-secret-0123456789abcdefgh",
        password_min_length=12,
        login_rate_limit_attempts=10,
        login_rate_limit_window_seconds=3600,
        email_backend="console",
    )


@pytest.fixture()
def client() -> Iterator[TestClient]:
    assert _engine is not None

    def _session() -> Iterator[Session]:
        session = Session(_engine, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_runtime_settings] = _jwt_settings
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def account(request: pytest.FixtureRequest):
    """A registered user (own tenant + main project) with a live access token."""

    assert _engine is not None
    settings = _jwt_settings()
    email = f"boundary-{uuid.uuid4().hex[:8]}@example.com"
    session = Session(_engine, expire_on_commit=False)
    try:
        service = AuthService(session, settings=settings)
        issued = service.register(
            email=email, password=PASSWORD_OK, tenant_name=f"Boundary {uuid.uuid4().hex[:6]}"
        )
        session.commit()
        project = session.scalar(select(Project).where(Project.tenant_id == issued.tenant_id))
        yield service, session, email, issued, project

        def _cleanup() -> None:
            purge = Session(_engine, expire_on_commit=False)
            try:
                user = purge.scalar(select(User).where(User.email == email))
                if user is None:
                    return
                tenant_ids = [
                    row
                    for row in purge.scalars(
                        select(Membership.tenant_id).where(Membership.user_id == user.id)
                    )
                ]
                purge.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
                for tenant_id in tenant_ids:
                    purge.execute(
                        text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id}
                    )
                purge.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
                if tenant_ids:
                    purge.execute(
                        text("DELETE FROM tenants WHERE id = ANY(:ids)"),
                        {"ids": [str(t) for t in tenant_ids]},
                    )
                purge.delete(user)
                purge.execute(text("DELETE FROM login_attempts WHERE email = :e"), {"e": email})
                purge.commit()
            finally:
                purge.close()

        request.addfinalizer(_cleanup)
    finally:
        session.close()


def _project_sets_url(http: TestClient, project_id: uuid.UUID) -> str:
    return f"/api/v1/projects/{project_id}/object-sets"


def test_missing_token_is_unauthorized(client, account) -> None:
    _service, _session, _email, issued, project = account
    response = client.get(_project_sets_url(client, project.id))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_REQUIRED"


def test_expired_token_reports_expiry(client, account) -> None:
    service, _session, _email, issued, project = account
    now = datetime.now(UTC)
    claims: dict[str, Any] = {
        "iss": service.settings.jwt_issuer,
        "aud": service.settings.jwt_audience,
        "iat": int((now - timedelta(hours=1)).timestamp()),
        "exp": int((now - timedelta(minutes=1)).timestamp()),
        "sub": str(issued.user_id),
        "sid": str(issued.session_id),
        "typ": "access",
        "tid": str(issued.tenant_id),
    }
    token = pyjwt.encode(claims, service.settings.jwt_secret, service.settings.jwt_algorithm)
    response = client.get(
        _project_sets_url(client, project.id), headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "TOKEN_EXPIRED"


def test_member_reads_own_tenant_project(client, account) -> None:
    _service, _session, _email, issued, project = account
    response = client.get(
        _project_sets_url(client, project.id),
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {"items": []}
    assert issued.roles == frozenset({Role.OWNER})


def test_cross_tenant_project_returns_404(client, account) -> None:
    """A foreign tenant's project must 404 (no existence leak), for any member."""

    service, session, _email, issued, project = account
    other_email = f"outsider-{uuid.uuid4().hex[:8]}@example.com"
    theirs = AuthService(session, settings=service.settings).register(
        email=other_email, password=PASSWORD_OK, tenant_name=f"Outside {uuid.uuid4().hex[:6]}"
    )
    session.commit()

    response = client.get(
        _project_sets_url(client, project.id),
        headers={"Authorization": f"Bearer {theirs.access_token}"},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "PROJECT_NOT_FOUND"


def test_revoked_membership_blocks_immediately(client, account) -> None:
    """Roles are read per request: revoking the membership kills access at once."""

    service, session, _email, issued, project = account
    url = _project_sets_url(client, project.id)
    headers = {"Authorization": f"Bearer {issued.access_token}"}

    assert client.get(url, headers=headers).status_code == 200

    membership = session.scalar(
        select(Membership).where(
            Membership.user_id == issued.user_id,
            Membership.tenant_id == issued.tenant_id,
        )
    )
    membership.status = MembershipStatus.DISABLED.value
    session.commit()

    forbidden = client.get(url, headers=headers)
    assert forbidden.status_code == 403

    membership.status = MembershipStatus.ACTIVE.value
    session.commit()
    assert client.get(url, headers=headers).status_code == 200  # reinstated, same token


def test_revoked_session_rejects_all_tenant_routes(client, account) -> None:
    service, session, _email, issued, project = account
    session_row = session.get(AuthSession, issued.session_id)
    session_row.status = SessionStatus.REVOKED.value
    session.commit()

    response = client.get(
        _project_sets_url(client, project.id),
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_REVOKED"


def test_dev_context_unavailable_in_jwt_mode(client, account) -> None:
    _service, _session, _email, issued, _project = account
    response = client.get(
        "/api/v1/dev/context/some-tenant/some-project",
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "DEV_CONTEXT_UNAVAILABLE"


def test_disabled_account_cannot_use_access_token(client, account) -> None:
    service, session, _email, issued, project = account
    user = session.get(User, issued.user_id)
    user.status = UserStatus.DISABLED.value
    session.commit()

    response = client.get(
        _project_sets_url(client, project.id),
        headers={"Authorization": f"Bearer {issued.access_token}"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_DISABLED"


def test_audit_records_real_user_actor(client, account) -> None:
    """Writes store the actual user as the audit actor (actor_type=user)."""

    from odp_db.models import AuditEvent

    service, session, _email, issued, project = account
    created = client.post(
        f"/api/v1/projects/{project.id}/agent/threads",
        headers={"Authorization": f"Bearer {issued.access_token}"},
        json={"title": "boundary-audit"},
    )
    assert created.status_code == 200, created.text

    event = session.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == issued.tenant_id,
            AuditEvent.event_type == "agent.thread_created",
        )
    )
    assert event is not None
    assert event.actor_type == "user"
    assert event.actor_id == issued.user_id
