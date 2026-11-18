"""FDE support grants (PRD §5.14) against real PostgreSQL.

Covers the grant lifecycle (create/invite/list/revoke/expiry), the
``fde_support`` principal resolution, the three scope gates
(``ontology:write_draft`` / ``data:import`` / ``actions:execute``), the
viewer-role denials (publish, object writes, invites, API keys), and the
``grant_id`` stamping on audit rows.
"""

from __future__ import annotations

import csv
import io
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthenticationError, AuthorizationError, Principal
from odp_core.enums import ActorType, Role, SessionStatus
from odp_core.settings import Settings
from odp_db.action_service import ActionService
from odp_db.auth_service import AuthService
from odp_db.import_service import ImportService
from odp_db.models import (
    AuditEvent,
    AuthSession,
    Membership,
    Project,
    SupportGrant,
    User,
)
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.support_grant_service import (
    SupportGrantConflict,
    SupportGrantError,
    SupportGrantService,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL support grant tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"
ALL_SCOPES = [
    "project:read",
    "ontology:write_draft",
    "data:import",
    "actions:execute",
    "audit:read",
]


def _settings(**overrides: object) -> Settings:
    values = dict(
        app_env="test",
        jwt_secret="unit-test-secret-0123456789abcdefghij",
        password_min_length=12,
        login_rate_limit_attempts=20,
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
        inspector = inspect(connection)
        for table in ("users", "support_grants", "memberships", "audit_events"):
            if not inspector.has_table(table):
                pytest.skip("0022_support_grants is not applied to ODP_TEST_DATABASE_URL")


def _register(email: str) -> tuple[AuthService, Any]:
    """Register one account (own tenant + main project); commits."""

    with _session() as session:
        auth = AuthService(session, settings=_settings())
        issued = auth.register(
            email=email,
            password=PASSWORD_OK,
            tenant_name=f"Grant Test {uuid.uuid4().hex[:6]}",
        )
        session.commit()
    return auth, issued


def _tenant_principal(auth: AuthService, issued: Any) -> Principal:
    """Resolve the registered user inside their (first) tenant."""

    return auth.resolve_access_token(issued.access_token)


def _grant_session(
    auth: AuthService,
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
) -> tuple[Principal, str]:
    """Issue a tenant-scoped session for a grant member and resolve it.

    Returns the principal plus the raw access token (needed to verify
    session revocation downstream).
    """

    assert auth is not None
    with _session() as session:
        local = AuthService(session, settings=_settings())
        user = session.get(User, user_id)
        assert user is not None
        issued = local._issue_session(user, tenant_id=tenant_id, audit=False)
        principal = local.resolve_access_token(issued.access_token)
        session.commit()
    return principal, issued.access_token


def _resolve(issued: Any) -> Principal:
    """Resolve a token on a short-lived (properly closed) session."""

    with _session() as session:
        auth = AuthService(session, settings=_settings())
        return auth.resolve_access_token(issued.access_token)


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    assert _engine is not None
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :t"), {"t": str(tenant_id)}
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _cleanup_user(email: str) -> None:
    assert _engine is not None
    with _engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM login_attempts WHERE email = :e"), {"e": email}
        )
        row = connection.execute(
            text("SELECT id FROM users WHERE email = :e"), {"e": email}
        ).first()
        if row is not None:
            user_id = str(row[0])
            connection.execute(
                text("DELETE FROM support_grants WHERE user_id = :u OR email = :e"),
                {"u": user_id, "e": email},
            )
            # Drop tenants that would be orphaned by the user deletion (the
            # FDE's own registration tenant has no other members).
            connection.execute(
                text(
                    "DELETE FROM tenants t WHERE EXISTS ("
                    "SELECT 1 FROM memberships m WHERE m.tenant_id = t.id "
                    "AND m.user_id = :u) AND NOT EXISTS ("
                    "SELECT 1 FROM memberships m2 WHERE m2.tenant_id = t.id "
                    "AND m2.user_id <> :u)"
                ),
                {"u": user_id},
            )
            connection.execute(
                text("DELETE FROM users WHERE id = :u"), {"u": user_id}
            )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


@pytest.fixture()
def env() -> Iterator[dict[str, Any]]:
    """Owner tenant (template published, Refund seeded) plus cleanup."""

    _require_tables()

    owner_email = f"grant-owner-{uuid.uuid4().hex[:8]}@example.com"
    _auth, issued = _register(owner_email)
    tenant_id = issued.tenant_id
    with _session() as session:
        project = session.scalar(select(Project).where(Project.tenant_id == tenant_id))
        assert project is not None
        project_id = project.id

    with _session() as session:
        auth = AuthService(session, settings=_settings())
        owner = _tenant_principal(auth, issued)
        ontology = OntologyService(session)
        install = ontology.install_template(project_id, "retail-supply-chain", owner)
        ontology.publish(project_id, install.draft.revision, owner)
        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Refund",
            {
                "refundId": "RF-1",
                "refundNumber": "REF-1001",
                "amount": {"amount": "50.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged item",
                "requestedAt": "2026-10-28T10:00:00Z",
                "orderId": "O-1",
            },
            owner,
            idempotency_key="grant-refund-1",
        )
        draft = ontology.get_draft(project_id, owner)
        pack = dict(draft.schema_json)
        spec = pack["spec"]
        spec["actionTypes"] = list(spec.get("actionTypes", [])) + [
            {
                "apiName": "FdeApproveRefund",
                "displayName": "FDE approve refund",
                "description": "Grant-gated refund approval without approvals branch.",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "Refund",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    },
                    {
                        "name": "reason",
                        "displayName": "Reason",
                        "dataType": {"type": "string"},
                        "required": True,
                        "validation": {
                            "engine": "cel",
                            "expression": "size(reason) >= 10",
                            "message": "Reason must be at least 10 characters.",
                        },
                    },
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {
                            "status": "approved",
                            "decisionNotes": "$reason",
                            "decidedAt": "$now",
                        },
                    }
                ],
                "permissions": {"execute": {"roles": ["viewer"]}},
                "governance": {
                    "riskTier": "medium",
                    "autonomy": {"requiresHumanApproval": False},
                },
            }
        ]
        updated = ontology.put_draft(project_id, pack, draft.revision, owner)
        ontology.publish(project_id, updated.revision, owner)
        session.commit()

    try:
        yield {
            "owner_email": owner_email,
            "tenant_id": tenant_id,
            "project_id": project_id,
            "register_issued": issued,
        }
    finally:
        _cleanup_tenant(tenant_id)


def _grant(
    env: dict[str, Any],
    principal: Principal,
    email: str,
    *,
    scopes: list[str],
    days: int = 7,
    project_id: uuid.UUID | None = None,
) -> Any:
    with _session() as session:
        service = SupportGrantService(session)
        created = service.create_grant(
            principal,
            env["tenant_id"],
            email=email,
            scopes=scopes,
            days=days,
            project_id=project_id or env["project_id"],
        )
        session.commit()
    return created


def _refund_csv(rows: list[dict[str, str]]) -> bytes:
    columns = [
        "refundId",
        "refundNumber",
        "amount",
        "status",
        "reason",
        "requestedAt",
        "orderId",
    ]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


_REFUND_MAPPING = {
    "refundId": "refundId",
    "refundNumber": "refundNumber",
    "amount": "amount",
    "status": "status",
    "reason": "reason",
    "requestedAt": "requestedAt",
    "orderId": "orderId",
}


# -- creation & FDE resolution -------------------------------------------------


def test_create_grant_existing_user_resolves_fde(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])

    fde_email = f"grant-fde-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _fde_issued = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        created = _grant(env, owner, fde_email, scopes=["project:read", "actions:execute"])
        assert created.grant.status == "active"
        assert created.invite_token is None
        assert created.grant.user_id == fde_user.id

        with _session() as session:
            membership = session.scalar(
                select(Membership).where(
                    Membership.tenant_id == env["tenant_id"],
                    Membership.user_id == fde_user.id,
                )
            )
            assert membership is not None
            assert membership.role == Role.VIEWER.value
            assert membership.grant_id == created.grant.id

        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        assert principal.actor_type is ActorType.FDE_SUPPORT
        assert principal.roles == frozenset({Role.VIEWER})
        assert principal.grant_id == created.grant.id
        assert principal.grant_scopes == frozenset({"project:read", "actions:execute"})
        assert principal.grant_expires_at is not None
        assert principal.grant_expires_at > created.grant.created_at
    finally:
        _cleanup_user(fde_email)


def test_create_grant_conflicts_with_active_member(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    with pytest.raises(SupportGrantConflict):
        _grant(env, owner, env["owner_email"], scopes=["project:read"])


def test_create_grant_rejects_bad_input(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    with pytest.raises(SupportGrantError):
        _grant(env, owner, f"x-{uuid.uuid4().hex[:6]}@example.com", scopes=["not:a:scope"])
    with pytest.raises(SupportGrantError):
        _grant(env, owner, f"x-{uuid.uuid4().hex[:6]}@example.com", scopes=["project:read"], days=31)
    with pytest.raises(SupportGrantError):
        _grant(env, owner, f"x-{uuid.uuid4().hex[:6]}@example.com", scopes=["project:read"],
               project_id=uuid.uuid4())


# -- scope gates ---------------------------------------------------------------


def test_fde_scope_gates_and_viewer_denials(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    fde_email = f"grant-fde-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _ = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        # Read-only grant: every write gate rejects.
        created = _grant(env, owner, fde_email, scopes=["project:read"])
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        assert principal.grant_id == created.grant.id

        with pytest.raises(AuthorizationError), _session() as session:
            OntologyService(session).put_draft(
                env["project_id"], {"spec": {}}, 1, principal
            )
        with pytest.raises(AuthorizationError), _session() as session:
            ImportService(session).preview_import(
                env["project_id"],
                "Refund",
                "refunds.csv",
                _refund_csv([]),
                None,
                principal,
            )
        with pytest.raises(AuthorizationError), _session() as session:
            ActionService(session).execute(
                env["project_id"],
                "FdeApproveRefund",
                {"refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                 "reason": "approved by fde grant"},
                principal,
                idempotency_key="fde-deny-1",
            )
        # Viewer denials that no grant scope lifts.
        with pytest.raises(AuthorizationError), _session() as session:
            ObjectService(session).create_object(
                env["project_id"],
                "Refund",
                {"refundId": "RF-2", "refundNumber": "REF-1002",
                 "amount": {"amount": "1.00", "currency": "CNY"},
                 "status": "pending", "reason": "x", "requestedAt": "2026-10-28T10:00:00Z",
                 "orderId": "O-1"},
                principal,
                idempotency_key="fde-object-deny",
            )
        with pytest.raises(AuthorizationError), _session() as session:
            OntologyService(session).publish(env["project_id"], 1, principal)

        # Full grant: the three scoped gates pass. One active grant per
        # user+tenant — revoke the read-only grant first.
        with _session() as session:
            SupportGrantService(session).revoke_grant(
                owner, env["tenant_id"], created.grant.id
            )
            session.commit()
        created = _grant(env, owner, fde_email, scopes=ALL_SCOPES)
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])

        with _session() as session:
            ontology = OntologyService(session)
            draft = ontology.get_draft(env["project_id"], principal)
            pack = dict(draft.schema_json)
            expected_revision = draft.revision + 1
            updated = ontology.put_draft(
                env["project_id"], pack, draft.revision, principal
            )
            assert updated.revision == expected_revision

        with _session() as session:
            preview = ImportService(session).preview_import(
                env["project_id"],
                "Refund",
                "refunds.csv",
                _refund_csv([
                    {
                        "refundId": "RF-9",
                        "refundNumber": "REF-9009",
                        "amount": '{"amount": "12.00", "currency": "CNY"}',
                        "status": "pending",
                        "reason": "imported by fde",
                        "requestedAt": "2026-10-28T10:00:00Z",
                        "orderId": "O-1",
                    }
                ]),
                _REFUND_MAPPING,
                principal,
            )
            assert preview.total_rows == 1

        with _session() as session:
            execution = ActionService(session).execute(
                env["project_id"],
                "FdeApproveRefund",
                {"refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                 "reason": "approved by fde grant"},
                principal,
                idempotency_key="fde-ok-1",
            )
            assert execution.status == "succeeded"
    finally:
        _cleanup_user(fde_email)


# -- invite binding ------------------------------------------------------------


def test_grant_invite_flow_binds_grant(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    fde_email = f"grant-invited-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    try:
        created = _grant(env, owner, fde_email, scopes=["project:read", "audit:read"])
        assert created.invite_token is not None
        assert created.grant.user_id is None

        with _session() as session:
            auth = AuthService(session, settings=_settings())
            auth.accept_invitation(created.invite_token, password=PASSWORD_OK)
            session.commit()

        with _session() as session:
            user = session.scalar(select(User).where(User.email == fde_email))
            assert user is not None
            grant = session.get(SupportGrant, created.grant.id)
            assert grant is not None and grant.user_id == user.id
            membership = session.scalar(
                select(Membership).where(
                    Membership.tenant_id == env["tenant_id"],
                    Membership.user_id == user.id,
                )
            )
            assert membership is not None
            assert membership.role == Role.VIEWER.value
            assert membership.grant_id == created.grant.id

        with _session() as session:
            auth = AuthService(session, settings=_settings())
            logged_in = auth.login(email=fde_email, password=PASSWORD_OK)
            session.commit()
        principal = _resolve(logged_in)
        assert principal.actor_type is ActorType.FDE_SUPPORT
        assert principal.tenant_id == env["tenant_id"]
        assert principal.grant_id == created.grant.id
        assert principal.grant_scopes == frozenset({"project:read", "audit:read"})
    finally:
        _cleanup_user(fde_email)


# -- expiry --------------------------------------------------------------------


def test_grant_expiry_lazily_revokes_access(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    fde_email = f"grant-expired-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _ = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        created = _grant(env, owner, fde_email, scopes=["project:read"])
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        assert principal.actor_type is ActorType.FDE_SUPPORT

        with _session() as session:
            grant = session.get(SupportGrant, created.grant.id)
            assert grant is not None
            grant.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            session.commit()

        # Lazy expiry at resolution: membership deactivated immediately.
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        assert principal.actor_type is ActorType.USER
        assert principal.roles == frozenset()
        assert principal.grant_id is None
        assert principal.grant_scopes == frozenset()

        with _session() as session:
            grant = session.get(SupportGrant, created.grant.id)
            assert grant is not None and grant.status == "expired"
            membership = session.scalar(
                select(Membership).where(Membership.grant_id == created.grant.id)
            )
            assert membership is not None
            assert membership.status == "disabled"
            event = session.scalar(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == env["tenant_id"],
                    AuditEvent.event_type == "support_grant.expired",
                    AuditEvent.resource_id == str(created.grant.id),
                )
            )
            assert event is not None
            assert event.actor_type == ActorType.SYSTEM.value
    finally:
        _cleanup_user(fde_email)


# -- revocation ----------------------------------------------------------------


def test_grant_revoke_kills_session_and_membership(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    fde_email = f"grant-revoked-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _ = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        created = _grant(env, owner, fde_email, scopes=["project:read"])
        principal, access_token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        assert principal.actor_type is ActorType.FDE_SUPPORT
        with _session() as session:
            active = session.scalar(
                select(AuthSession).where(
                    AuthSession.user_id == fde_user.id,
                    AuthSession.tenant_id == env["tenant_id"],
                    AuthSession.status == SessionStatus.ACTIVE.value,
                )
            )
            assert active is not None
            session_id = active.id

        with _session() as session:
            service = SupportGrantService(session)
            view = service.revoke_grant(owner, env["tenant_id"], created.grant.id)
            session.commit()
        assert view.status == "revoked"
        assert view.revoked_at is not None

        with _session() as session:
            row = session.get(AuthSession, session_id)
            assert row is not None and row.status == SessionStatus.REVOKED.value
            membership = session.scalar(
                select(Membership).where(Membership.grant_id == created.grant.id)
            )
            assert membership is not None and membership.status == "disabled"
            event = session.scalar(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == env["tenant_id"],
                    AuditEvent.event_type == "support_grant.revoked",
                )
            )
            assert event is not None

        # The revoked session is rejected immediately.
        with _session() as session:
            auth = AuthService(session, settings=_settings())
            with pytest.raises(AuthenticationError) as excinfo:
                auth.resolve_access_token(access_token)
            assert excinfo.value.code == "SESSION_REVOKED"

        with pytest.raises(SupportGrantError), _session() as session:
            SupportGrantService(session).revoke_grant(owner, env["tenant_id"], created.grant.id)
    finally:
        _cleanup_user(fde_email)


# -- audit stamping ------------------------------------------------------------


def test_fde_operations_carry_grant_id_in_audit(env: dict[str, Any]) -> None:
    owner = _resolve(env["register_issued"])
    fde_email = f"grant-audit-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _ = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        created = _grant(env, owner, fde_email, scopes=["actions:execute"])
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        with _session() as session:
            ActionService(session).execute(
                env["project_id"],
                "FdeApproveRefund",
                {"refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                 "reason": "audited under grant"},
                principal,
                idempotency_key="fde-audit-1",
            )
            session.commit()

        with _session() as session:
            events = session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == env["tenant_id"],
                    AuditEvent.actor_type == ActorType.FDE_SUPPORT.value,
                )
            ).all()
            assert events
            for event in events:
                assert event.grant_id == created.grant.id
    finally:
        _cleanup_user(fde_email)


# -- ownership gate ------------------------------------------------------------


def test_grant_endpoints_require_tenant_manager(env: dict[str, Any]) -> None:
    fde_email = f"grant-gate-{uuid.uuid4().hex[:8]}@example.com"
    _cleanup_user(fde_email)
    _fde_auth, _ = _register(fde_email)
    try:
        with _session() as session:
            fde_user = session.scalar(select(User).where(User.email == fde_email))
            assert fde_user is not None

        created = _grant(
            env,
            _resolve(env["register_issued"]),
            fde_email,
            scopes=["project:read"],
        )
        principal, _token = _grant_session(_fde_auth, fde_user.id, env["tenant_id"])
        with _session() as session:
            service = SupportGrantService(session)
            with pytest.raises(AuthorizationError):
                service.list_grants(principal, env["tenant_id"])
            with pytest.raises(AuthorizationError):
                service.revoke_grant(principal, env["tenant_id"], created.grant.id)
            with pytest.raises(AuthorizationError):
                service.create_grant(
                    principal,
                    env["tenant_id"],
                    email=f"other-{uuid.uuid4().hex[:6]}@example.com",
                    scopes=["project:read"],
                    days=5,
                    project_id=env["project_id"],
                )
    finally:
        _cleanup_user(fde_email)
