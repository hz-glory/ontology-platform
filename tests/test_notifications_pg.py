"""In-app notifications on real PostgreSQL (P0-5).

Covers approval to-do/result recipients, action/sync failure notifications,
unread counts, mark-read (single and all), the development-principal view, and
cross-tenant isolation.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal, get_runtime_settings, get_session
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.settings import Settings
from odp_db.action_service import ActionService
from odp_db.models import (
    Membership,
    Notification,
    Project,
    SyncRun,
    Tenant,
    User,
)
from odp_db.notification_service import (
    KIND_ACTION_FAILED,
    KIND_APPROVAL_APPROVED,
    KIND_APPROVAL_PENDING,
    KIND_SYNC_FAILED,
    NotificationService,
    notify_sync_failed,
)
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL notification tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner_id: uuid.UUID
    owner_email: str
    admin_id: uuid.UUID
    admin_email: str
    viewer_id: uuid.UUID
    viewer_email: str
    other_tenant_id: uuid.UUID
    other_owner_id: uuid.UUID
    other_owner_email: str


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="notification-center-secret-0123456789abcdef",
        password_min_length=12,
        login_rate_limit_attempts=50,
        email_backend="console",
        public_web_url="http://web.test",
    )


@pytest.fixture()
def client() -> Iterator[TestClient]:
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
    app.dependency_overrides[get_runtime_settings] = lambda: _settings()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal(
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    subject: str,
    role: Role,
    *,
    is_development: bool = False,
) -> Principal:
    return Principal(
        subject=subject,
        actor_type=ActorType.DEVELOPMENT if is_development else ActorType.USER,
        roles=frozenset({role}),
        tenant_id=tenant_id,
        actor_id=user_id,
        is_development=is_development,
    )


def _user(session: Session, tenant_id: uuid.UUID, label: str, role: str) -> tuple[uuid.UUID, str]:
    user_id = uuid.uuid4()
    email = f"notify-{label}-{uuid.uuid4().hex[:8]}@example.com"
    session.add(User(id=user_id, email=email, status="active"))
    session.add(
        Membership(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=user_id,
            role=role,
            status="active",
        )
    )
    return user_id, email


def _cleanup(context: Context) -> None:
    assert _engine is not None
    emails = [
        context.owner_email,
        context.admin_email,
        context.viewer_email,
        context.other_owner_email,
    ]
    with Session(_engine, expire_on_commit=False) as session:
        session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        try:
            for tenant_id in (context.tenant_id, context.other_tenant_id):
                session.execute(
                    text("DELETE FROM tenants WHERE id = :t"), {"t": str(tenant_id)}
                )
            for email in emails:
                user = session.scalar(select(User).where(User.email == email))
                if user is None:
                    continue
                for table in ("memberships", "sessions", "user_identities", "group_members"):
                    session.execute(
                        text(f"DELETE FROM {table} WHERE user_id = :u"), {"u": str(user.id)}
                    )
                session.execute(text("DELETE FROM auth_tokens WHERE user_id = :u"), {"u": str(user.id)})
                session.execute(text("DELETE FROM login_attempts WHERE email = :e"), {"e": email})
                session.delete(user)
            session.commit()
        finally:
            session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            session.commit()


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    other_tenant_id = uuid.uuid4()
    with Session(_engine, expire_on_commit=False) as session:
        session.add(Tenant(id=tenant_id, slug=f"notify-{tenant_id.hex[:10]}", name="Notify Tenant"))
        session.add(
            Tenant(id=other_tenant_id, slug=f"notify-other-{other_tenant_id.hex[:10]}", name="Other")
        )
        session.add(
            Project(id=project_id, tenant_id=tenant_id, slug=f"notify-p-{project_id.hex[:10]}", name="Notify Project")
        )
        owner_id, owner_email = _user(session, tenant_id, "owner", "owner")
        admin_id, admin_email = _user(session, tenant_id, "admin", "admin")
        viewer_id, viewer_email = _user(session, tenant_id, "viewer", "viewer")
        other_owner_id, other_owner_email = _user(session, other_tenant_id, "foreign", "owner")
        session.commit()

        owner = _principal(tenant_id, owner_id, owner_email, Role.OWNER)
        install = OntologyService(session).install_template(project_id, "retail-supply-chain", owner)
        OntologyService(session).publish(project_id, install.draft.revision, owner)
        ObjectService(session).create_object(
            project_id,
            "Refund",
            {
                "refundId": "RF-N1",
                "refundNumber": "REF-N1",
                "amount": {"amount": "50.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged item",
                "requestedAt": "2026-10-28T10:00:00Z",
                "orderId": "O-N1",
            },
            owner,
            idempotency_key="notify-refund-1",
        )
        ObjectService(session).create_object(
            project_id,
            "Shipment",
            {
                "shipmentId": "SH-N1",
                "trackingNumber": "TRACK-N1",
                "status": "planned",
                "estimatedArrival": "2026-11-01",
                "supplierId": "SUP-N1",
                "orderId": "O-N1",
            },
            owner,
            idempotency_key="notify-shipment-1",
        )

    ctx = Context(
        tenant_id=tenant_id,
        project_id=project_id,
        owner_id=owner_id,
        owner_email=owner_email,
        admin_id=admin_id,
        admin_email=admin_email,
        viewer_id=viewer_id,
        viewer_email=viewer_email,
        other_tenant_id=other_tenant_id,
        other_owner_id=other_owner_id,
        other_owner_email=other_owner_email,
    )
    try:
        yield ctx
    finally:
        _cleanup(ctx)


def _path(ctx: Context, suffix: str = "") -> str:
    return f"/api/v1/tenants/{ctx.tenant_id}/notifications{suffix}"


def _list(client: TestClient, ctx: Context, principal: Principal, **params: object):
    app.dependency_overrides[get_principal] = lambda: principal
    return client.get(_path(ctx), params=params)


def test_approval_notifications_recipients_and_read_flow(client, context) -> None:
    """Approval to-do goes to approvers; the result goes back to the requester."""
    ctx = context
    assert _engine is not None
    requester = _principal(ctx.tenant_id, ctx.owner_id, ctx.owner_email, Role.OWNER)
    approver = _principal(ctx.tenant_id, ctx.admin_id, ctx.admin_email, Role.ADMIN)
    approver = replace(approver, groups=frozenset({"finance-approvers"}))
    viewer = _principal(ctx.tenant_id, ctx.viewer_id, ctx.viewer_email, Role.VIEWER)
    foreign = _principal(ctx.other_tenant_id, ctx.other_owner_id, ctx.other_owner_email, Role.OWNER)

    with Session(_engine, expire_on_commit=False) as session:
        started = ActionService(session).begin_execution(
            ctx.project_id,
            "ApproveRefund",
            {
                "refund": {"objectType": "Refund", "primaryKey": "RF-N1"},
                "approvedAmount": {"amount": "50.00", "currency": "CNY"},
                "reason": "approved by finance",
            },
            requester,
            idempotency_key="notify-approval-1",
        )
    assert started.status == "pending_approval"

    with Session(_engine, expire_on_commit=False) as session:
        rows = session.scalars(select(Notification)).all()
        assert len(rows) == 1
        pending = rows[0]
        assert pending.kind == KIND_APPROVAL_PENDING
        assert pending.user_id == ctx.admin_id  # manager approver, not requester/viewer
        assert pending.read_at is None
        assert pending.project_id == ctx.project_id

    # Approver sees the badge; viewer and cross-tenant member do not.
    approver_view = _list(client, ctx, approver)
    assert approver_view.status_code == 200, approver_view.text
    body = approver_view.json()
    assert body["total"] == 1 and body["unread"] == 1
    assert body["items"][0]["kind"] == KIND_APPROVAL_PENDING
    assert body["items"][0]["linkPath"].endswith("/ontology/actions/approvals")

    viewer_view = _list(client, ctx, viewer)
    assert viewer_view.status_code == 200, viewer_view.text
    assert viewer_view.json()["total"] == 0

    foreign_view = _list(client, ctx, foreign)
    assert foreign_view.status_code == 404, foreign_view.text
    assert foreign_view.json()["error"]["code"] == "TENANT_NOT_FOUND"

    # Mark one read via the API.
    app.dependency_overrides[get_principal] = lambda: approver
    read = client.post(_path(ctx, f"/{pending.id}/read"))
    assert read.status_code == 200, read.text
    assert read.json()["readAt"] is not None

    app.dependency_overrides[get_principal] = lambda: approver
    unread_only = client.get(_path(ctx), params={"unreadOnly": "true"})
    assert unread_only.status_code == 200, unread_only.text
    assert unread_only.json()["total"] == 0
    assert unread_only.json()["unread"] == 0

    # Approve; the requester receives the result notification.
    with Session(_engine, expire_on_commit=False) as session:
        done = ActionService(session).approve_execution(
            ctx.project_id, started.id, approver, comment="looks good"
        )
    assert done.status in {"approved", "succeeded"}

    requester_view = _list(client, ctx, requester)
    assert requester_view.status_code == 200, requester_view.text
    kinds = [item["kind"] for item in requester_view.json()["items"]]
    assert KIND_APPROVAL_APPROVED in kinds
    assert requester_view.json()["unread"] >= 1

    # Mark-all clears the requester's unread badge.
    app.dependency_overrides[get_principal] = lambda: requester
    all_read = client.post(_path(ctx, "/read-all"))
    assert all_read.status_code == 200, all_read.text
    assert all_read.json()["updated"] >= 1
    assert all_read.json()["unread"] == 0

    app.dependency_overrides[get_principal] = lambda: requester
    after = client.get(_path(ctx), params={"unreadOnly": "true"})
    assert after.json()["total"] == 0


def test_action_and_sync_failure_notifications(client, context) -> None:
    ctx = context
    assert _engine is not None
    owner = _principal(ctx.tenant_id, ctx.owner_id, ctx.owner_email, Role.OWNER)

    # Force a failed action through the real failure path.
    with Session(_engine, expire_on_commit=False) as session:
        execution = ActionService(session).begin_execution(
            ctx.project_id,
            "UpdateShipmentStatus",
            {
                "shipment": {"objectType": "Shipment", "primaryKey": "SH-N1"},
                "status": "in_transit",
                "note": "moving",
            },
            owner,
            idempotency_key="notify-fail-1",
        )
        assert execution.status == "pending"
        service = ActionService(session)
        service._fail_execution(execution.id, RuntimeError("constraint violated"))

    with Session(_engine, expire_on_commit=False) as session:
        failed_notification = session.scalar(
            select(Notification).where(Notification.kind == KIND_ACTION_FAILED)
        )
        assert failed_notification is not None
        assert failed_notification.user_id == ctx.owner_id
        assert "constraint violated" in failed_notification.body

        # Sync failure goes to project owner/admin/builder roles. The helper
        # only reads the run's fields, so a transient row avoids needing a
        # full connection/dataset/mapping fixture here.
        run = SyncRun(
            id=uuid.uuid4(),
            tenant_id=ctx.tenant_id,
            project_id=ctx.project_id,
            mapping_id=uuid.uuid4(),
            mode="full",
            status="failed",
            stats_json={},
            error="connection refused",
            started_at=datetime.now(UTC),
            finished_at=datetime.now(UTC),
        )
        notify_sync_failed(
            session,
            session.get(Project, ctx.project_id),
            run,
            object_type="Order",
            error="connection refused",
        )
        session.commit()

        sync_rows = session.scalars(
            select(Notification).where(Notification.kind == KIND_SYNC_FAILED)
        ).all()
        assert {row.user_id for row in sync_rows} == {ctx.owner_id, ctx.admin_id}

    # Badge counts both failure kinds for the owner; viewer still sees nothing.
    owner_view = _list(client, ctx, owner)
    assert owner_view.status_code == 200, owner_view.text
    kinds = {item["kind"] for item in owner_view.json()["items"]}
    assert kinds == {KIND_ACTION_FAILED, KIND_SYNC_FAILED}
    assert owner_view.json()["unread"] == 2

    viewer = _principal(ctx.tenant_id, ctx.viewer_id, ctx.viewer_email, Role.VIEWER)
    viewer_view = _list(client, ctx, viewer)
    assert viewer_view.status_code == 200, viewer_view.text
    assert viewer_view.json()["total"] == 0


def test_development_principal_sees_all_tenant_notifications(client, context) -> None:
    ctx = context
    assert _engine is not None
    owner = _principal(ctx.tenant_id, ctx.owner_id, ctx.owner_email, Role.OWNER)
    dev = Principal(
        subject="development-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=ctx.tenant_id,
        is_development=True,
    )
    with Session(_engine, expire_on_commit=False) as session:
        service = NotificationService(session)
        service.mark_all_read(ctx.tenant_id, owner)
        service.unread_count(ctx.tenant_id, owner)

    with Session(_engine, expire_on_commit=False) as session:
        session.add(
            Notification(
                id=uuid.uuid4(),
                tenant_id=ctx.tenant_id,
                project_id=ctx.project_id,
                user_id=ctx.owner_id,
                kind=KIND_ACTION_FAILED,
                title="owner-only",
                body="visible to dev principal in demo",
                created_at=datetime.now(UTC),
            )
        )
        session.commit()

    app.dependency_overrides[get_principal] = lambda: dev
    response = client.get(_path(ctx))
    assert response.status_code == 200, response.text
    assert any(item["title"] == "owner-only" for item in response.json()["items"])
