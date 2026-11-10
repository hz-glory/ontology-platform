"""D9/E4-T2: password authentication service tests against real PostgreSQL."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt as pyjwt
import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthenticationError
from odp_core.enums import Role, SessionStatus, UserStatus
from odp_core.settings import Settings
from odp_db.auth_service import (
    AccountDisabled,
    AuthRateLimited,
    AuthService,
    EmailAlreadyExists,
    InvalidCredentials,
    InvalidEmail,
    InvalidRefreshToken,
    TenantSlugTaken,
    WeakPassword,
)
from odp_db.models import (
    AuditEvent,
    AuthSession,
    LoginAttempt,
    Membership,
    Project,
    Tenant,
    User,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL auth service tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings(**overrides: object) -> Settings:
    values = dict(
        app_env="test",
        jwt_secret="unit-test-secret-0123456789abcdefghij",
        password_min_length=12,
        login_rate_limit_attempts=10,
        login_rate_limit_window_seconds=3600,
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _require_tables() -> None:
    assert _engine is not None
    with _engine.connect() as connection:
        tables = inspect(connection)
        for table in ("users", "sessions", "memberships", "login_attempts"):
            if not tables.has_table(table):
                pytest.skip("0017_auth_tenancy is not applied to ODP_TEST_DATABASE_URL")


@pytest.fixture()
def db() -> Iterator[Session]:
    _require_tables()
    session = _session()
    yield session
    session.rollback()
    session.close()


@pytest.fixture()
def account(db: Session, request: pytest.FixtureRequest):
    """Register one account and remove its rows after the test."""

    email = f"auth-{uuid.uuid4().hex[:8]}@example.com"
    service = AuthService(db, settings=_settings())
    issued = service.register(
        email=email,
        password=PASSWORD_OK,
        tenant_name=f"Auth Test {uuid.uuid4().hex[:6]}",
        display_name="Auth Tester",
    )
    db.commit()

    def _cleanup() -> None:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            return
        tenant_ids = list(
            db.scalars(select(Membership.tenant_id).where(Membership.user_id == user.id))
        )
        db.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        for tenant_id in tenant_ids:
            db.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
        db.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        if tenant_ids:
            db.execute(
                text("DELETE FROM tenants WHERE id = ANY(:ids)"),
                {"ids": [str(t) for t in tenant_ids]},
            )
        db.execute(text("DELETE FROM login_attempts WHERE email = :e"), {"e": email})
        db.delete(user)
        db.commit()

    request.addfinalizer(_cleanup)
    return service, email, issued


# -- registration -------------------------------------------------------------


def test_register_creates_user_tenant_project_membership_session(db: Session, account) -> None:
    service, email, issued = account
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    assert user.status == UserStatus.PENDING_VERIFICATION.value
    assert user.display_name == "Auth Tester"
    assert user.password_hash.startswith("$argon2")

    tenant = db.get(Tenant, issued.tenant_id)
    assert tenant is not None
    membership = db.scalar(select(Membership).where(Membership.user_id == user.id))
    assert membership is not None
    assert membership.role == Role.OWNER.value
    assert membership.tenant_id == tenant.id
    project = db.scalar(select(Project).where(Project.tenant_id == tenant.id))
    assert project is not None and project.slug == "main"

    session_row = db.get(AuthSession, issued.session_id)
    assert session_row is not None and session_row.status == SessionStatus.ACTIVE.value
    assert session_row.refresh_token_hash != issued.refresh_token
    assert len(session_row.refresh_token_hash) == 64
    assert issued.roles == frozenset({Role.OWNER})

    event_types = set(
        db.scalars(select(AuditEvent.event_type).where(AuditEvent.tenant_id == tenant.id)).all()
    )
    assert {"user.registered", "tenant.created", "session.started"} <= event_types


def test_register_rejects_duplicates_weak_passwords_bad_emails(db: Session, account) -> None:
    service, email, _ = account
    with pytest.raises(EmailAlreadyExists):
        service.register(email=email, password=PASSWORD_OK, tenant_name="Another Tenant")
    with pytest.raises(WeakPassword):
        service.register(
            email=f"other-{uuid.uuid4().hex[:8]}@example.com",
            password="short-11-ch",
            tenant_name="T",
        )
    with pytest.raises(InvalidEmail):
        service.register(email="not-an-email", password=PASSWORD_OK, tenant_name="T")


def test_register_rejects_taken_tenant_slug(db: Session, account) -> None:
    service, email, issued = account
    tenant = db.get(Tenant, issued.tenant_id)
    assert tenant is not None
    with pytest.raises(TenantSlugTaken):
        service.register(
            email=f"slug-{uuid.uuid4().hex[:8]}@example.com",
            password=PASSWORD_OK,
            tenant_name="Unrelated",
            tenant_slug=tenant.slug,
        )


# -- login --------------------------------------------------------------------


def test_login_success_and_token_roundtrip(db: Session, account) -> None:
    service, email, issued = account
    login_issued = service.login(email=email, password=PASSWORD_OK, ip="127.0.0.1")
    db.commit()
    assert login_issued.roles == frozenset({Role.OWNER})
    assert login_issued.tenant_id == issued.tenant_id

    principal = service.resolve_access_token(login_issued.access_token)
    assert principal.actor_id == login_issued.user_id
    assert principal.tenant_id == issued.tenant_id
    assert principal.roles == frozenset({Role.OWNER})
    assert principal.is_development is False

    attempt = db.scalar(
        select(LoginAttempt)
        .where(LoginAttempt.email == email, LoginAttempt.success.is_(True))
        .order_by(LoginAttempt.attempted_at.desc())
    )
    assert attempt is not None


def test_login_unified_failure_message_and_rate_limit(db: Session, account) -> None:
    limited = AuthService(db, settings=_settings(login_rate_limit_attempts=3))
    _, email, _ = account
    for _ in range(3):
        with pytest.raises(InvalidCredentials) as info:
            limited.login(email=email, password="wrong-password-1")
        assert info.value.message == "email or password is incorrect"
    with pytest.raises(AuthRateLimited):
        limited.login(email=email, password="wrong-password-1")

    failures = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(LoginAttempt.email == email, LoginAttempt.success.is_(False))
    )
    assert int(failures) == 3


def test_login_rejects_disabled_account(db: Session, account) -> None:
    service, email, _ = account
    user = db.scalar(select(User).where(User.email == email))
    assert user is not None
    user.status = UserStatus.DISABLED.value
    db.commit()
    with pytest.raises(AccountDisabled):
        service.login(email=email, password=PASSWORD_OK)


# -- refresh rotation / logout ------------------------------------------------


def test_refresh_rotates_and_logout_revokes(db: Session, account) -> None:
    service, _email, issued = account
    rotated = service.refresh(issued.refresh_token)
    db.commit()
    assert rotated.session_id != issued.session_id

    consumed = db.get(AuthSession, issued.session_id)
    assert consumed is not None and consumed.status == SessionStatus.REVOKED.value

    with pytest.raises(InvalidRefreshToken):
        service.refresh(issued.refresh_token)  # replaying the rotated-away token
    with pytest.raises(InvalidRefreshToken):
        service.refresh("garbage-token-value")

    service.logout(rotated.refresh_token)
    db.commit()
    with pytest.raises(InvalidRefreshToken):
        service.refresh(rotated.refresh_token)


def test_resolve_rejects_tampered_and_expired_tokens(db: Session, account) -> None:
    service, _email, issued = account
    with pytest.raises(AuthenticationError):
        service.resolve_access_token(issued.access_token + "tamper")
    with pytest.raises(AuthenticationError):
        service.resolve_access_token("not.a.jwt")

    now = datetime.now(UTC)
    claims = {
        "iss": service.settings.jwt_issuer,
        "aud": service.settings.jwt_audience,
        "iat": int((now - timedelta(hours=2)).timestamp()),
        "exp": int((now - timedelta(minutes=5)).timestamp()),
        "sub": str(issued.user_id),
        "sid": str(issued.session_id),
        "typ": "access",
        "tid": str(issued.tenant_id),
    }
    token = pyjwt.encode(claims, service.settings.jwt_secret, service.settings.jwt_algorithm)
    with pytest.raises(AuthenticationError) as info:
        service.resolve_access_token(token)
    assert info.value.code == "TOKEN_EXPIRED"
