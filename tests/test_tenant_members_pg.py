"""D9/E4-T5: tenant settings and member administration (real PG)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.auth import ActorType, AuthorizationError, Principal
from odp_core.enums import InvitationStatus, MembershipStatus, Role, SessionStatus, UserStatus
from odp_core.settings import Settings
from odp_db.auth_service import AuthService
from odp_db.models import AuditEvent, AuthSession, Group, GroupMember, Invitation, Membership, User
from odp_db.tenant_service import (
    LastOwnerProtected,
    MemberNotFound,
    SelfRemovalBlocked,
    TenantService,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the tenant administration tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="tenant-test-secret-0123456789abcdefgh",
        password_min_length=12,
        login_rate_limit_attempts=10,
        email_backend="console",
    )


def _principal(user_id: uuid.UUID, tenant_id: uuid.UUID, role: Role) -> Principal:
    return Principal(
        subject=str(user_id),
        actor_type=ActorType.USER,
        roles=frozenset({role}),
        tenant_id=tenant_id,
        actor_id=user_id,
        display_name="test",
    )


@pytest.fixture()
def session() -> Iterator[Session]:
    assert _engine is not None
    s = Session(_engine, expire_on_commit=False)
    try:
        yield s
    finally:
        s.close()


@pytest.fixture()
def two_tenants(request: pytest.FixtureRequest) -> Iterator[list[Any]]:
    """Two independent registered users/tenants (for cross-tenant checks)."""

    assert _engine is not None

    def _register(email: str, tenant_name: str) -> AuthService.SessionIssued:
        s = Session(_engine, expire_on_commit=False)
        try:
            issued = AuthService(s, settings=_settings()).register(
                email=email, password=PASSWORD_OK, tenant_name=tenant_name
            )
            s.commit()
            return issued
        finally:
            s.close()

    issued_a = _register(f"owner-{uuid.uuid4().hex[:8]}@example.com", "Tenant A")
    issued_b = _register(f"owner-{uuid.uuid4().hex[:8]}@example.com", "Tenant B")
    issued = [issued_a, issued_b]
    yield issued
    _purge([u.user_id for u in issued], [u.tenant_id for u in issued])


def _purge(user_ids: list[uuid.UUID], tenant_ids: list[uuid.UUID] | None = None) -> None:
    """Remove test tenants/users incl. their audit events (append-only trigger)."""

    assert _engine is not None
    purge = Session(_engine, expire_on_commit=False)
    try:
        purge.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        for tenant_id in tenant_ids or []:
            purge.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
        purge.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        if tenant_ids:
            purge.execute(
                text("DELETE FROM tenants WHERE id = ANY(:ids)"),
                {"ids": [str(t) for t in tenant_ids]},
            )
        for user_id in user_ids:
            user = purge.get(User, user_id)
            if user is not None:
                purge.delete(user)
        purge.commit()
    finally:
        purge.close()


def _service(s: Session) -> TenantService:
    return TenantService(s, settings=_settings())


# -- service tests -------------------------------------------------------------


def test_list_tenants_reports_membership_role(two_tenants, session) -> None:
    issued_a, issued_b = two_tenants
    service = _service(session)
    own = service.list_tenants(_principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER))
    assert [(v.slug, v.role) for v in own] == [("tenant-a", "owner")]

    # A user does not see tenants they hold no membership in.
    other = service.list_tenants(_principal(issued_b.user_id, issued_b.tenant_id, Role.OWNER))
    assert {v.id for v in other} == {issued_b.tenant_id}


def test_update_tenant_writes_audit_and_rejects_non_manager(two_tenants, session) -> None:
    issued_a, _b = two_tenants
    service = _service(session)

    view = service.update_tenant(
        _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
        issued_a.tenant_id,
        name="Renamed A",
        timezone="Asia/Shanghai",
    )
    session.commit()
    assert view.name == "Renamed A"

    event = session.scalar(
        select(AuditEvent).where(
            AuditEvent.tenant_id == issued_a.tenant_id,
            AuditEvent.event_type == "tenant.updated",
        )
    )
    assert event is not None
    assert event.after["name"] == "Renamed A"

    # A viewer member may read but not manage the tenant.
    viewer_email = f"viewer-{uuid.uuid4().hex[:8]}@example.com"
    with Session(_engine, expire_on_commit=False) as prep:  # type: ignore[arg-type]
        user = User(
            email=viewer_email,
            display_name="viewer",
            status=UserStatus.ACTIVE.value,
            password_hash="x",
        )
        prep.add(user)
        prep.flush()
        prep.add(
            Membership(
                tenant_id=issued_a.tenant_id,
                user_id=user.id,
                role=Role.VIEWER.value,
                status=MembershipStatus.ACTIVE.value,
            )
        )
        viewer_id = user.id
        prep.commit()
    try:
        with pytest.raises(AuthorizationError):
            service.update_tenant(
                _principal(viewer_id, issued_a.tenant_id, Role.VIEWER),
                issued_a.tenant_id,
                name="nope",
            )
    finally:
        with Session(_engine, expire_on_commit=False) as wipe:  # type: ignore[arg-type]
            wipe.execute(text("DELETE FROM memberships WHERE user_id = :u"), {"u": viewer_id})
            wipe.execute(text("DELETE FROM users WHERE id = :u"), {"u": viewer_id})
            purge = Session(_engine, expire_on_commit=False)  # type: ignore[arg-type]
            try:
                purge.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
                purge.execute(
                    text("DELETE FROM audit_events WHERE tenant_id = :t"),
                    {"t": issued_a.tenant_id},
                )
                purge.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
                purge.commit()
            finally:
                purge.close()


def test_update_member_role_is_immediate_and_protects_last_owner(two_tenants, session) -> None:
    issued_a, _b = two_tenants
    service = _service(session)

    invited_email = f"admin-{uuid.uuid4().hex[:8]}@example.com"
    raw = AuthService(session, settings=_settings()).create_invitation(
        tenant_id=issued_a.tenant_id, email=invited_email, role=Role.VIEWER
    )
    accepted = AuthService(session, settings=_settings()).accept_invitation(
        raw, password=PASSWORD_OK
    )
    session.commit()
    invited_user_id = accepted.user_id
    try:
        service.update_member_role(
            _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
            issued_a.tenant_id,
            invited_user_id,
            role=Role.ADMIN,
        )
        session.commit()
        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == issued_a.tenant_id,
                AuditEvent.event_type == "member.role_changed",
            )
        )
        assert event is not None
        assert event.after["role"] == "admin"

        # read-per-request roles pick up the change immediately
        roles = AuthService(session, settings=_settings()).roles_for_tenant(
            invited_user_id, issued_a.tenant_id
        )
        assert roles == frozenset({Role.ADMIN})

        # the last owner cannot be demoted
        with pytest.raises(LastOwnerProtected) as exc_info:
            service.update_member_role(
                _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
                issued_a.tenant_id,
                issued_a.user_id,
                role=Role.VIEWER,
            )
        assert exc_info.value.code == "LAST_OWNER"
    finally:
        _purge([invited_user_id])


def test_remove_member_revokes_tenant_sessions_only(two_tenants, session) -> None:
    """Removing a member kills their sessions in THIS tenant; other tenants stay."""

    issued_a, issued_b = two_tenants
    service = _service(session)

    invited_email = f"expat-{uuid.uuid4().hex[:8]}@example.com"
    raw = AuthService(session, settings=_settings()).create_invitation(
        tenant_id=issued_a.tenant_id, email=invited_email, role=Role.OPERATOR
    )
    accepted = AuthService(session, settings=_settings()).accept_invitation(
        raw, password=PASSWORD_OK
    )
    session.commit()
    invited_user_id = accepted.user_id
    try:
        # Earlier membership in tenant B so login's primary tenant is B.
        with Session(_engine, expire_on_commit=False) as prep:  # type: ignore[arg-type]
            prep.add(
                Membership(
                    tenant_id=issued_b.tenant_id,
                    user_id=invited_user_id,
                    role=Role.VIEWER.value,
                    status=MembershipStatus.ACTIVE.value,
                    joined_at=datetime.now(UTC) - timedelta(days=1),
                )
            )
            prep.commit()

        # the invitee's second live session lives under tenant B now
        assert isinstance(service.session, Session)
        logged_in = AuthService(session, settings=_settings()).login(
            email=invited_email, password=PASSWORD_OK
        )
        assert logged_in.tenant_id == issued_b.tenant_id
        session.commit()

        # group membership under tenant A must be cleared on removal
        group = Group(tenant_id=issued_a.tenant_id, name="Ops")
        session.add(group)
        session.flush()
        session.add(GroupMember(group_id=group.id, user_id=invited_user_id))
        session.commit()

        # owner cannot remove themselves
        with pytest.raises(SelfRemovalBlocked):
            service.remove_member(
                _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
                issued_a.tenant_id,
                issued_a.user_id,
            )

        service.remove_member(
            _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
            issued_a.tenant_id,
            invited_user_id,
        )
        session.commit()

        assert (
            session.scalar(
                select(Membership).where(
                    Membership.tenant_id == issued_a.tenant_id,
                    Membership.user_id == invited_user_id,
                )
            )
            is None
        )
        assert (
            session.scalar(select(GroupMember).where(GroupMember.user_id == invited_user_id))
            is None
        )

        statuses = session.execute(
            select(AuthSession.tenant_id, AuthSession.status).where(
                AuthSession.user_id == invited_user_id
            )
        ).all()
        tenant_a = {s for tid, s in statuses if tid == issued_a.tenant_id}
        tenant_b = {s for tid, s in statuses if tid == issued_b.tenant_id}
        assert tenant_a == {SessionStatus.REVOKED.value}
        assert tenant_b == {SessionStatus.ACTIVE.value}

        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == issued_a.tenant_id,
                AuditEvent.event_type == "member.removed",
            )
        )
        assert event is not None

        # removing an already-removed member 404s
        with pytest.raises(MemberNotFound):
            service.remove_member(
                _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
                issued_a.tenant_id,
                invited_user_id,
            )
    finally:
        _purge([invited_user_id], [issued_b.tenant_id])


def test_invite_revokes_previous_pending_token(two_tenants, session) -> None:
    issued_a, _b = two_tenants
    service = _service(session)

    email = f"invite-{uuid.uuid4().hex[:8]}@example.com"
    first = service.invite_member(
        _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
        issued_a.tenant_id,
        email=email,
        role=Role.VIEWER,
    )
    second = service.invite_member(
        _principal(issued_a.user_id, issued_a.tenant_id, Role.OWNER),
        issued_a.tenant_id,
        email=email,
        role=Role.OPERATOR,
    )
    session.commit()
    assert first.invitation.role == Role.VIEWER.value
    assert second.invitation.role == Role.OPERATOR.value
    assert first.token != second.token

    rows = session.scalars(
        select(Invitation).where(
            Invitation.tenant_id == issued_a.tenant_id, Invitation.email == email
        )
    ).all()
    assert {r.status for r in rows} == {
        InvitationStatus.REVOKED.value,
        InvitationStatus.PENDING.value,
    }
    # only the newest invitee row contains the live token hash
    hashes = {r.token_hash for r in rows if r.status == InvitationStatus.PENDING.value}
    from odp_db.auth_service import _sha256_hex

    assert hashes == {_sha256_hex(second.token)}


# -- API tests -----------------------------------------------------------------


def test_api_list_tenants_and_uniform_404(client: TestClient, two_tenants) -> None:
    issued_a, issued_b = two_tenants
    headers = {"Authorization": f"Bearer {issued_a.access_token}"}

    listed = client.get("/api/v1/tenants", headers=headers)
    assert listed.status_code == 200, listed.text
    tenants = listed.json()
    assert [t["id"] for t in tenants] == [str(issued_a.tenant_id)]
    assert tenants[0]["role"] == "owner"

    # A foreign (non-member) tenant always 404s whatever the path.
    missing = client.get(f"/api/v1/tenants/{issued_b.tenant_id}", headers=headers)
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "TENANT_NOT_FOUND"
    members_missing = client.get(f"/api/v1/tenants/{issued_b.tenant_id}/members", headers=headers)
    assert members_missing.status_code == 404
    assert members_missing.json()["error"]["code"] == "TENANT_NOT_FOUND"


@pytest.fixture()
def client() -> Iterator[TestClient]:
    assert _engine is not None

    def _session() -> Iterator[Session]:
        s = Session(_engine, expire_on_commit=False)
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_runtime_settings] = _settings
    with TestClient(app, raise_server_exceptions=True) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_api_invite_accept_patch_remove(client: TestClient, two_tenants) -> None:
    issued_a, issued_b = two_tenants
    owner_headers = {"Authorization": f"Bearer {issued_a.access_token}"}
    tenant_id = str(issued_a.tenant_id)
    invitee_email = f"join-{uuid.uuid4().hex[:8]}@example.com"

    invited = client.post(
        f"/api/v1/tenants/{tenant_id}/members/invite",
        headers=owner_headers,
        json={"email": invitee_email, "role": "operator"},
    )
    assert invited.status_code in (200, 201), invited.text
    body = invited.json()
    assert body["token"], "invitation token must be returned for the admin UI"
    assert body["status"] == "pending"
    assert body["email"] == invitee_email
    assert body["inviteUrl"].endswith(f"token={body['token']}")

    accepted = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": body["token"], "password": PASSWORD_OK},
    )
    assert accepted.status_code == 200, accepted.text
    accept_body = accepted.json()
    invitee_access = accept_body["session"]["accessToken"]
    invitee_user_id = accept_body["userId"]

    members = client.get(f"/api/v1/tenants/{tenant_id}/members", headers=owner_headers)
    assert members.status_code == 200, members.text
    by_email = {m["email"]: m for m in members.json()}
    assert by_email[invitee_email]["role"] == "operator"

    # role patch applies immediately
    patched = client.patch(
        f"/api/v1/tenants/{tenant_id}/members/{invitee_user_id}",
        headers=owner_headers,
        json={"role": "admin"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["role"] == "admin"

    # a foreign tenant member cannot touch tenant A's members
    foreign = client.patch(
        f"/api/v1/tenants/{tenant_id}/members/{invitee_user_id}",
        headers={"Authorization": f"Bearer {issued_b.access_token}"},
        json={"role": "viewer"},
    )
    assert foreign.status_code == 404, foreign.text
    assert foreign.json()["error"]["code"] == "TENANT_NOT_FOUND"

    # removal revokes the invitee's session immediately
    removed = client.delete(
        f"/api/v1/tenants/{tenant_id}/members/{invitee_user_id}", headers=owner_headers
    )
    assert removed.status_code == 204, removed.text

    blocked = client.get(
        f"/api/v1/tenants/{tenant_id}/members",
        headers={"Authorization": f"Bearer {invitee_access}"},
    )
    assert blocked.status_code == 401, blocked.text
    assert blocked.json()["error"]["code"] == "SESSION_REVOKED"
