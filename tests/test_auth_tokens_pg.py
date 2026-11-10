"""D9/E4-T3: email verification, password reset, invitation tokens (real PG)."""

from __future__ import annotations

import hashlib
import os
import secrets
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.enums import InvitationStatus, Role, SessionStatus, UserStatus
from odp_core.settings import Settings
from odp_db.auth_service import AuthService, AuthServiceError, InvalidToken, WeakPassword
from odp_db.models import (
    AuditEvent,
    AuthSession,
    AuthToken,
    Invitation,
    Membership,
    Tenant,
    User,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL auth token tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"
PASSWORD_NEW = "another-correct-battery-horse"


def _sha256(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _settings(**overrides: object) -> Settings:
    values = dict(
        app_env="test",
        jwt_secret="unit-test-secret-0123456789abcdefghij",
        password_min_length=12,
        login_rate_limit_attempts=10,
        login_rate_limit_window_seconds=3600,
        email_backend="console",
        public_web_url="http://web.test",
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _fresh_db() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _auth_delete_user(db: Session, email: str) -> None:
    """Remove a user, its tenants and audits (audit trigger disabled around DELETE)."""

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        return
    tenant_ids: list[uuid.UUID] = list(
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


def _purge_emails(db: Session, emails: list[str]) -> None:
    for email in emails:
        _auth_delete_user(db, email)


def _teardown_once(emails: list[str]):
    """Finalizer that opens its own session (the test one is closed by then)."""

    def _run() -> None:
        assert _engine is not None
        session = _fresh_db()
        try:
            _purge_emails(session, emails)
        finally:
            session.rollback()
            session.close()

    return _run


@pytest.fixture()
def db() -> Iterator[Session]:
    session = _fresh_db()
    yield session
    session.rollback()
    session.close()


@pytest.fixture()
def account(db: Session, request: pytest.FixtureRequest):
    """Register one account (console email backend); rows removed after the test."""

    email = f"tokens-{uuid.uuid4().hex[:8]}@example.com"
    service = AuthService(db, settings=_settings())
    issued = service.register(
        email=email,
        password=PASSWORD_OK,
        tenant_name=f"Token Test {uuid.uuid4().hex[:6]}",
    )
    db.commit()

    request.addfinalizer(lambda: _purge_emails(db, [email]))
    return service, email, issued


# -- email verification ---------------------------------------------------------


def test_register_issues_verification_token(db: Session, account) -> None:
    service, _email, issued = account
    rows: list[AuthToken] = list(
        db.scalars(
            select(AuthToken).where(
                AuthToken.user_id == issued.user_id,
                AuthToken.type == "email_verification",
                AuthToken.consumed_at.is_(None),
            )
        ).all()
    )
    assert len(rows) == 1
    assert rows[0].expires_at - datetime.now(UTC) > timedelta(hours=23)
    assert len(rows[0].token_hash) == 64


def test_resend_drops_previous_unconsumed_token(db: Session, account) -> None:
    service, _email, issued = account
    user = db.get(User, issued.user_id)
    raw1 = service.send_verification_email(user)
    db.commit()
    raw2 = service.send_verification_email(user)
    db.commit()
    assert raw1 != raw2

    remaining: list[str] = list(
        db.scalars(
            select(AuthToken.token_hash).where(
                AuthToken.user_id == issued.user_id,
                AuthToken.type == "email_verification",
                AuthToken.consumed_at.is_(None),
            )
        ).all()
    )
    assert remaining == [_sha256(raw2)]

    with pytest.raises(InvalidToken):
        service.verify_email(raw1)  # dropped with the resend


def test_verify_email_activates_and_rejects_replay(db: Session, account) -> None:
    service, _email, issued = account
    raw = service.send_verification_email(db.get(User, issued.user_id))
    db.commit()

    user = service.verify_email(raw)
    db.commit()
    assert user.status == UserStatus.ACTIVE.value
    assert user.email_verified_at is not None

    with pytest.raises(InvalidToken):
        service.verify_email(raw)  # consumed

    expired_raw = secrets.token_urlsafe(32)
    db.add(
        AuthToken(
            user_id=issued.user_id,
            token_hash=_sha256(expired_raw),
            type="email_verification",
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
    )
    db.commit()
    with pytest.raises(InvalidToken):
        service.verify_email(expired_raw)
    with pytest.raises(InvalidToken):
        service.verify_email("not-a-real-token-value")


def test_resend_verification_silent_after_verify(db: Session, account) -> None:
    service, email, issued = account
    raw = service.send_verification_email(db.get(User, issued.user_id))
    db.commit()
    service.verify_email(raw)
    db.commit()

    before = db.scalar(
        select(func.count())
        .select_from(AuthToken)
        .where(
            AuthToken.user_id == issued.user_id,
            AuthToken.type == "email_verification",
            AuthToken.consumed_at.is_(None),
        )
    )
    service.resend_verification(email)
    service.resend_verification(f"ghost-{uuid.uuid4().hex[:6]}@example.com")
    assert int(before or 0) == 0  # no token was pending; verified mail stays silent


# -- password reset ---------------------------------------------------------------


def test_password_reset_flow_revokes_sessions(db: Session, account) -> None:
    service, email, issued = account
    raw = service.request_password_reset(email)
    assert raw is not None
    db.commit()

    with pytest.raises(WeakPassword):
        service.reset_password(raw, "short-pass")

    user = service.reset_password(raw, PASSWORD_NEW)
    db.commit()
    assert user.id == issued.user_id

    session_row = db.get(AuthSession, issued.session_id)
    assert session_row is not None and session_row.status == SessionStatus.REVOKED.value

    login = service.login(email=email, password=PASSWORD_NEW)
    db.commit()
    assert login.user_id == issued.user_id


def test_reset_token_single_use_and_unknown_email_silent(db: Session, account) -> None:
    service, email, _issued = account
    raw = service.request_password_reset(email)
    db.commit()
    service.reset_password(raw, PASSWORD_NEW)  # type: ignore[arg-type]
    db.commit()
    with pytest.raises(InvalidToken):
        service.reset_password(raw, PASSWORD_NEW + "x")  # replay

    assert service.request_password_reset(f"ghost-{uuid.uuid4().hex[:6]}@example.com") is None


# -- invitations ------------------------------------------------------------------


def test_invitation_accept_creates_member_with_session(db: Session, request) -> None:
    db_local = _fresh_db()
    try:
        service = AuthService(db_local, settings=_settings())
        host_email = f"org-{uuid.uuid4().hex[:8]}@example.com"
        issued = service.register(
            email=host_email, password=PASSWORD_OK, tenant_name=f"Org {uuid.uuid4().hex[:6]}"
        )
        db_local.commit()
        touched: list[str] = [host_email]
        request.addfinalizer(_teardown_once(touched))

        invite_email = f"invitee-{uuid.uuid4().hex[:8]}@example.com"
        other_invitee = f"no-password-{uuid.uuid4().hex[:8]}@example.com"
        raw = service.create_invitation(
            tenant_id=issued.tenant_id, email=invite_email, role=Role.ADMIN
        )
        raw_no_password = service.create_invitation(
            tenant_id=issued.tenant_id, email=other_invitee, role=Role.VIEWER
        )
        db_local.commit()
        touched.extend([invite_email, other_invitee])

        result = service.accept_invitation(raw, password=PASSWORD_OK)
        db_local.commit()
        assert result.created_user is True
        assert result.session is not None
        assert result.tenant_id == issued.tenant_id

        invitee = db_local.scalar(select(User).where(User.email == invite_email))
        assert invitee is not None
        assert invitee.status == UserStatus.ACTIVE.value
        assert invitee.email_verified_at is not None
        membership = db_local.scalar(select(Membership).where(Membership.user_id == invitee.id))
        assert membership is not None
        assert membership.role == Role.ADMIN.value
        assert membership.tenant_id == issued.tenant_id

        invitation = db_local.scalar(select(Invitation).where(Invitation.email == invite_email))
        assert invitation is not None
        assert invitation.status == InvitationStatus.ACCEPTED.value

        with pytest.raises(InvalidToken):  # single use
            service.accept_invitation(raw)

        with pytest.raises(AuthServiceError):  # account creation needs a password
            service.accept_invitation(raw_no_password)

        audit_types: set[str] = set(
            db_local.scalars(
                select(AuditEvent.event_type).where(AuditEvent.tenant_id == issued.tenant_id)
            ).all()
        )
        assert "member.invited" in audit_types
        assert "member.accepted" in audit_types
    finally:
        db_local.rollback()
        db_local.close()


def test_resend_invitation_revokes_previous_token(db: Session, request) -> None:
    db_local = _fresh_db()
    try:
        service = AuthService(db_local, settings=_settings())
        host_email = f"org-{uuid.uuid4().hex[:8]}@example.com"
        issued = service.register(
            email=host_email, password=PASSWORD_OK, tenant_name=f"Org {uuid.uuid4().hex[:6]}"
        )
        db_local.commit()
        touched: list[str] = [host_email]
        request.addfinalizer(_teardown_once(touched))

        invite_email = f"invitee2-{uuid.uuid4().hex[:8]}@example.com"
        first = service.create_invitation(
            tenant_id=issued.tenant_id, email=invite_email, role=Role.VIEWER
        )
        second = service.create_invitation(
            tenant_id=issued.tenant_id, email=invite_email, role=Role.ADMIN
        )
        db_local.commit()
        assert first != second
        touched.append(invite_email)

        invitations: list[Invitation] = list(
            db_local.scalars(select(Invitation).where(Invitation.email == invite_email)).all()
        )
        statuses = {row.token_hash: row.status for row in invitations}
        assert statuses[_sha256(first)] == InvitationStatus.REVOKED.value
        assert statuses[_sha256(second)] == InvitationStatus.PENDING.value

        with pytest.raises(InvalidToken):
            service.accept_invitation(first)
        result = service.accept_invitation(second, password=PASSWORD_OK)
        db_local.commit()
        assert result.created_user is True
        membership = db_local.scalar(
            select(Membership).where(
                Membership.user_id == result.user_id,
                Membership.tenant_id == issued.tenant_id,
            )
        )
        assert membership is not None and membership.role == Role.ADMIN.value  # newest wins
    finally:
        db_local.rollback()
        db_local.close()


def test_accept_invitation_links_existing_account(db: Session, request) -> None:
    db_local = _fresh_db()
    try:
        service = AuthService(db_local, settings=_settings())
        host_email = f"existing-{uuid.uuid4().hex[:8]}@example.com"
        issued = service.register(
            email=host_email, password=PASSWORD_OK, tenant_name=f"Org {uuid.uuid4().hex[:6]}"
        )
        db_local.commit()
        touched: list[str] = [host_email]
        request.addfinalizer(_teardown_once(touched))

        raw = service.create_invitation(
            tenant_id=issued.tenant_id, email=host_email, role=Role.OWNER
        )
        db_local.commit()

        result = service.accept_invitation(raw)  # existing user, no password required
        db_local.commit()
        assert result.created_user is False
        assert result.session is None  # no session for an unauthenticated existing user
        assert result.tenant_id == issued.tenant_id

        roles = service.roles_for_tenant(issued.user_id, issued.tenant_id)
        assert roles == frozenset({Role.OWNER})

        invitation = db_local.scalar(
            select(Invitation).where(
                Invitation.tenant_id == issued.tenant_id, Invitation.email == host_email
            )
        )
        assert invitation is not None and invitation.status == InvitationStatus.ACCEPTED.value

        audit_types: set[str] = set(
            db_local.scalars(
                select(AuditEvent.event_type).where(AuditEvent.tenant_id == issued.tenant_id)
            ).all()
        )
        assert {"member.invited", "member.accepted"} <= audit_types
    finally:
        db_local.rollback()
        db_local.close()


def test_email_failure_is_swallowed(monkeypatch: pytest.MonkeyPatch, request) -> None:
    def _boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("SMTP down")

    import odp_db.email_service as email_module

    monkeypatch.setattr(email_module.smtplib, "SMTP", _boom)
    db_local = _fresh_db()
    try:
        service = AuthService(db_local, settings=_settings(email_backend="smtp"))
        email = f"smtponly-{uuid.uuid4().hex[:8]}@example.com"
        issued = service.register(
            email=email,
            password=PASSWORD_OK,
            tenant_name=f"SMTP Down {uuid.uuid4().hex[:6]}",
        )
        db_local.commit()
        assert issued.tenant_id is not None  # registration is unaffected
        assert db_local.get(Tenant, issued.tenant_id) is not None
        request.addfinalizer(_teardown_once([email]))
    finally:
        db_local.rollback()
        db_local.close()
