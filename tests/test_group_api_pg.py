"""D9/E4-T6: group APIs and action group permissions (real PG)."""

from __future__ import annotations

import os
import types
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.auth import ActorType, Principal
from odp_core.enums import MembershipStatus, Role, UserStatus
from odp_core.settings import Settings
from odp_db.action_service import ActionContract, ActionPermissionDenied, ActionService
from odp_db.auth_service import AuthService
from odp_db.models import ActionApproval, AuditEvent, Membership, User
from odp_db.tenant_service import (
    GroupNameTaken,
    GroupNotFound,
    MemberNotFound,
    TenantService,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the group permission tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="group-test-secret-0123456789abcdefghij",
        password_min_length=12,
        login_rate_limit_attempts=10,
        email_backend="console",
    )


def _principal(
    user_id: uuid.UUID,
    tenant_id: uuid.UUID,
    role: Role,
    groups: frozenset[str] = frozenset(),
) -> Principal:
    return Principal(
        subject=f"user-{user_id}",
        actor_type=ActorType.USER,
        roles=frozenset({role}),
        tenant_id=tenant_id,
        actor_id=user_id,
        display_name="test",
        groups=groups,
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


def _purge_tenant(tenant_id: uuid.UUID, emails: list[str]) -> None:
    assert _engine is not None
    purge = Session(_engine, expire_on_commit=False)
    try:
        purge.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        purge.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
        purge.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        purge.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})
        purge.execute(text("DELETE FROM users WHERE email = ANY(:emails)"), {"emails": emails})
        purge.execute(
            text("DELETE FROM login_attempts WHERE email = ANY(:emails)"), {"emails": emails}
        )
        purge.commit()
    finally:
        purge.close()


@pytest.fixture()
def owner(request: pytest.FixtureRequest) -> Iterator[Any]:
    """A registered owner with their own tenant (+ main project)."""

    assert _engine is not None
    email = f"gowner-{uuid.uuid4().hex[:8]}@example.com"
    s = Session(_engine, expire_on_commit=False)
    try:
        issued = AuthService(s, settings=_settings()).register(
            email=email,
            password=PASSWORD_OK,
            tenant_name=f"Group Test {uuid.uuid4().hex[:6]}",  # unique slug per run
        )
        s.commit()
    finally:
        s.close()
    owner_ = types.SimpleNamespace(
        user_id=issued.user_id,
        tenant_id=issued.tenant_id,
        access_token=issued.access_token,
        email=email,
    )
    yield owner_
    _purge_tenant(issued.tenant_id, [email])


def _contract_with_execute(roles: list[str], groups: list[str]) -> ActionContract:
    """Minimal contract for ``_check_permission`` tests."""

    return ActionContract(
        action_type="update-order",
        display_name="Update order",
        description=None,
        version=1,
        target_parameter="order",
        target_object_type="Order",
        parameter_schema={},
        parameters=(),
        rules=(),
        submission_criteria=(),
        side_effects=(),
        permissions={"execute": {"roles": roles, "groups": groups}},
        requires_approval=False,
        approval=None,
        risk_tier=None,
        compensation=None,
        action_config={},
    )


def _approval_with(required_roles: list[str], required_groups: list[str]) -> ActionApproval:
    return ActionApproval(required_roles=required_roles, required_groups=required_groups)


# -- service: group CRUD and membership ----------------------------------------


def test_group_crud_audits_and_uniqueness(owner, session) -> None:
    service = TenantService(session, settings=_settings())
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)

    created = service.create_group(principal, owner.tenant_id, name="Ops")
    session.commit()
    assert created.name == "Ops"
    assert created.member_ids == ()

    with pytest.raises(GroupNameTaken):
        service.create_group(principal, owner.tenant_id, name="Ops")

    renamed = service.update_group(principal, owner.tenant_id, created.id, name="Ops Renamed")
    session.commit()
    assert renamed.name == "Ops Renamed"

    # whitespace is trimmed, so a padded name still collides
    with pytest.raises(GroupNameTaken):
        service.create_group(principal, owner.tenant_id, name="Ops Renamed ")

    with pytest.raises(GroupNotFound):
        service.update_group(principal, owner.tenant_id, uuid.uuid4(), name="Anything")

    events = session.scalars(
        select(AuditEvent).where(AuditEvent.tenant_id == owner.tenant_id)
    ).all()
    assert {"group.created", "group.updated"} <= {e.event_type for e in events}


def test_group_delete_audits_and_clears_members(owner, session) -> None:
    service = TenantService(session, settings=_settings())
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    group = service.create_group(principal, owner.tenant_id, name="Ephemeral")
    session.commit()

    service.set_group_members(principal, owner.tenant_id, group.id, user_ids=[owner.user_id])
    session.commit()

    service.delete_group(principal, owner.tenant_id, group.id)
    session.commit()
    rows = session.scalars(
        select(AuditEvent).where(
            AuditEvent.tenant_id == owner.tenant_id,
            AuditEvent.event_type == "group.deleted",
        )
    ).all()
    assert len(rows) == 1
    assert rows[0].before["name"] == "Ephemeral"
    assert rows[0].before["memberIds"] == [str(owner.user_id)]


def test_set_group_members_validates_membership(owner, session) -> None:
    service = TenantService(session, settings=_settings())
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    group = service.create_group(principal, owner.tenant_id, name="Reviewers")
    session.commit()

    with pytest.raises(MemberNotFound):
        service.set_group_members(principal, owner.tenant_id, group.id, user_ids=[uuid.uuid4()])

    stranger = User(
        email=f"stranger-{uuid.uuid4().hex[:8]}@example.com",
        display_name="stranger",
        status=UserStatus.ACTIVE.value,
        password_hash="x",
    )
    session.add(stranger)
    session.flush()
    try:
        with pytest.raises(MemberNotFound):
            service.set_group_members(principal, owner.tenant_id, group.id, user_ids=[stranger.id])

        session.add(
            Membership(
                tenant_id=owner.tenant_id,
                user_id=stranger.id,
                role=Role.VIEWER.value,
                status=MembershipStatus.ACTIVE.value,
            )
        )
        session.commit()

        members = service.set_group_members(
            principal,
            owner.tenant_id,
            group.id,
            user_ids=[stranger.id, owner.user_id, stranger.id],  # duplicates collapse
        )
        session.commit()
        assert sorted(m.user_id for m in members) == sorted([stranger.id, owner.user_id])

        cleared = service.set_group_members(principal, owner.tenant_id, group.id, user_ids=[])
        session.commit()
        assert cleared == []
    finally:
        _purge_tenant(owner.tenant_id, [stranger.email])


# -- API tests -----------------------------------------------------------------


def test_group_endpoints_crud_and_permission(client: TestClient, owner) -> None:
    headers = {"Authorization": f"Bearer {owner.access_token}"}
    tenant_id = str(owner.tenant_id)

    created = client.post(
        f"/api/v1/tenants/{tenant_id}/groups", headers=headers, json={"name": "Field Ops"}
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["name"] == "Field Ops"
    group_id = body["id"]

    duplicate = client.post(
        f"/api/v1/tenants/{tenant_id}/groups", headers=headers, json={"name": "Field Ops"}
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "GROUP_NAME_TAKEN"

    listed = client.get(f"/api/v1/tenants/{tenant_id}/groups", headers=headers)
    assert listed.status_code == 200, listed.text
    assert [g["name"] for g in listed.json()] == ["Field Ops"]

    renamed = client.patch(
        f"/api/v1/tenants/{tenant_id}/groups/{group_id}",
        headers=headers,
        json={"name": "Night Shift"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Night Shift"

    members = client.put(
        f"/api/v1/tenants/{tenant_id}/groups/{group_id}/members",
        headers=headers,
        json={"userIds": [str(owner.user_id)]},
    )
    assert members.status_code == 200, members.text
    assert [m["userId"] for m in members.json()] == [str(owner.user_id)]

    deleted = client.delete(f"/api/v1/tenants/{tenant_id}/groups/{group_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    missing = client.get(f"/api/v1/tenants/{tenant_id}/groups/{group_id}/members", headers=headers)
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "GROUP_NOT_FOUND"


# -- action permission enforcement ---------------------------------------------


def test_action_permission_groups_hit_and_miss(owner, session) -> None:
    service = ActionService(session)
    contract = _contract_with_execute([], ["field-ops", "night-shift"])

    in_group = _principal(owner.user_id, owner.tenant_id, Role.OPERATOR, frozenset({"field-ops"}))
    service._check_permission(in_group, contract)  # no raise

    out_group = _principal(owner.user_id, owner.tenant_id, Role.OPERATOR, frozenset({"ops-fan"}))
    with pytest.raises(ActionPermissionDenied) as exc_info:
        service._check_permission(out_group, contract)
    details = exc_info.value.details[0]
    assert details["requiredGroups"] == ["field-ops", "night-shift"]
    assert details["principalGroups"] == ["ops-fan"]

    # roles still grant even when no groups configured
    role_grant = _contract_with_execute(["operator"], [])
    service._check_permission(_principal(owner.user_id, owner.tenant_id, Role.OPERATOR), role_grant)

    # owner/admin bypass the permission entirely
    service._check_permission(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER, frozenset()), contract
    )


def test_approval_groups_hit_and_miss(owner) -> None:
    approval = _approval_with([], ["approvers", "lead-team"])

    assert (
        ActionService._can_approve(
            _principal(owner.user_id, owner.tenant_id, Role.OPERATOR, frozenset({"approvers"})),
            approval,
        )
        is True
    )
    grant = _principal(owner.user_id, owner.tenant_id, Role.OPERATOR, frozenset({"other"}))
    assert ActionService._can_approve(grant, approval) is False

    by_role = _approval_with(["operator"], [])
    assert ActionService._can_approve(grant, by_role) is True  # operator role matches

    assert ActionService._can_approve(grant, _approval_with([], [])) is True  # empty = open


def test_token_resolves_groups_from_group_members(client: TestClient, owner, session) -> None:
    service = TenantService(session, settings=_settings())
    created = service.create_group(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER),
        owner.tenant_id,
        name="TokenCheck",
    )
    service.set_group_members(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER),
        owner.tenant_id,
        created.id,
        user_ids=[owner.user_id],
    )
    session.commit()

    principal = AuthService(session, settings=_settings()).resolve_access_token(owner.access_token)
    assert "TokenCheck" in principal.groups
    assert principal.roles >= {Role.OWNER}
