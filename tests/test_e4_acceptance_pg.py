"""E4 acceptance: the production-shaped journey on real PostgreSQL (D9/E4-T11).

One ordered chain in ``AUTH_MODE=jwt`` (real bearer tokens, roles/groups read
from the database on every request): register → console email verification →
login → refresh rotation → logout → invite → accept → role change → onboarding
closure (template project + draft publish + versions) → group-gated action
execute → group removal → member removal revokes sessions → non-member 404 →
project limit → archived project read-only.
"""

from __future__ import annotations

import copy
import logging
import os
import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Annotated, Any

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import (
    get_project_service,
    get_runtime_settings,
    get_session,
    get_tenant_service,
)
from odp_api.main import app
from odp_core.settings import Settings
from odp_db.models import User
from odp_db.project_service import ProjectService
from odp_db.tenant_service import TenantService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the E4 acceptance suite",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"
PASSWORD_INVITEE = "invited-member-password"

REFUND_DATA = {
    "refundId": "RF-E4-1",
    "refundNumber": "REF-RF-E4-1",
    "amount": {"amount": "50.00", "currency": "CNY"},
    "status": "pending",
    "reason": "e4 acceptance fixture",
    "requestedAt": "2026-11-12T08:00:00Z",
    "orderId": "ORD-E4-1",
}


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="e4-acceptance-secret-0123456789abcdef",
        password_min_length=12,
        login_rate_limit_attempts=50,
        email_backend="console",
        public_web_url="http://web.test",
        max_projects_per_tenant=3,
    )


@dataclass
class AcceptanceContext:
    client: TestClient
    session_factory: sessionmaker[Session]
    emails: list[str] = field(default_factory=list)
    tenant_id: uuid.UUID | None = None
    extra_tenant_ids: list[uuid.UUID] = field(default_factory=list)


def _settings_dependency() -> Settings:
    return _settings()


def _project_service(session: Annotated[Session, Depends(get_session)]) -> ProjectService:
    return ProjectService(session, settings=_settings())


def _tenant_service(session: Annotated[Session, Depends(get_session)]) -> TenantService:
    return TenantService(session, settings=_settings())


@pytest.fixture()
def acceptance(caplog: pytest.LogCaptureFixture) -> Iterator[AcceptanceContext]:
    assert _engine is not None
    session_factory = sessionmaker(
        bind=_engine, expire_on_commit=False, autoflush=False, class_=Session
    )

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_runtime_settings] = _settings_dependency
    app.dependency_overrides[get_project_service] = _project_service
    app.dependency_overrides[get_tenant_service] = _tenant_service
    caplog.set_level(logging.INFO)
    context = AcceptanceContext(client=TestClient(app), session_factory=session_factory)
    try:
        yield context
    finally:
        context.client.close()
        app.dependency_overrides.clear()
        if context.tenant_id is not None:
            _cleanup(context.tenant_id, context.emails, context.extra_tenant_ids)


def _cleanup(
    tenant_id: uuid.UUID, emails: list[str], extra_tenant_ids: list[uuid.UUID]
) -> None:
    assert _engine is not None
    with Session(_engine, expire_on_commit=False) as session:
        session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        session.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        session.execute(text("DELETE FROM projects WHERE tenant_id = :t"), {"t": str(tenant_id)})
        session.execute(
            text("DELETE FROM memberships WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        session.execute(text("DELETE FROM sessions WHERE tenant_id = :t"), {"t": str(tenant_id)})
        session.execute(
            text("DELETE FROM invitations WHERE tenant_id = :t"), {"t": str(tenant_id)}
        )
        session.execute(text("DELETE FROM groups WHERE tenant_id = :t"), {"t": str(tenant_id)})
        for email in emails:
            user = session.scalar(select(User).where(User.email == email))
            if user is None:
                continue
            session.execute(
                text("DELETE FROM memberships WHERE user_id = :u"), {"u": str(user.id)}
            )
            session.execute(text("DELETE FROM sessions WHERE user_id = :u"), {"u": str(user.id)})
            session.execute(
                text("DELETE FROM user_identities WHERE user_id = :u"), {"u": str(user.id)}
            )
            session.execute(
                text("DELETE FROM login_attempts WHERE email = :e"), {"e": email}
            )
            session.execute(text("DELETE FROM auth_tokens WHERE user_id = :u"), {"u": str(user.id)})
            session.execute(text("DELETE FROM group_members WHERE user_id = :u"), {"u": str(user.id)})
            session.delete(user)
        session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": str(tenant_id)})
        for extra_id in extra_tenant_ids:
            session.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": str(extra_id)}
            )
            session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": str(extra_id)})
        session.commit()
        session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _auth(tokens: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def _error_code(response: Any) -> str:
    payload = response.json()
    error = payload.get("error") if isinstance(payload, dict) else None
    assert isinstance(error, dict), response.text
    return error["code"]


def _latest_email_token(caplog: pytest.LogCaptureFixture) -> str:
    tokens: list[str] = []
    for record in caplog.records:
        tokens.extend(re.findall(r"Token: ([\S]+)", record.getMessage()))
    assert tokens, "expected a console transactional email containing a token"
    return tokens[-1]


def _ship_action() -> dict[str, Any]:
    """Group-gated action: ``ops`` membership is the only way to execute."""

    return {
        "apiName": "AcceptanceShip",
        "displayName": "Acceptance ship",
        "description": "Approve a refund; execute permission is group-only.",
        "status": "active",
        "parameters": [
            {
                "name": "refund",
                "displayName": "Refund",
                "dataType": {"type": "objectRef", "objectType": "Refund"},
                "required": True,
            }
        ],
        "rules": [
            {
                "type": "modifyObject",
                "object": "$refund",
                "assignments": {"status": "approved", "decidedAt": "$now"},
            }
        ],
        "sideEffects": [
            {
                "type": "event",
                "topic": "e4.acceptance.shipped",
                "payload": {"refundId": "$refund.refundId"},
                "delivery": "outbox",
                "idempotencyKey": "e4:$refund.refundId:$action.id",
            }
        ],
        "permissions": {"execute": {"roles": [], "groups": ["ops"]}},
        "governance": {"riskTier": "low", "autonomy": {"requiresHumanApproval": False}},
    }


def _execute(client: TestClient, project_id: uuid.UUID, idempotency_key: str, tokens: dict[str, Any]) -> Any:
    return client.post(
        f"/api/v1/projects/{project_id}/actions/AcceptanceShip/execute",
        headers={**_auth(tokens), "Idempotency-Key": idempotency_key},
        json={"parameters": {"refund": {"objectType": "Refund", "primaryKey": REFUND_DATA["refundId"]}}},
    )


# -- the acceptance chain -------------------------------------------------------


def test_e4_acceptance_full_journey(acceptance: AcceptanceContext, caplog: pytest.LogCaptureFixture) -> None:
    client = acceptance.client
    owner_email = f"e4-owner-{uuid.uuid4().hex[:8]}@example.com"
    invitee_email = f"e4-invitee-{uuid.uuid4().hex[:8]}@example.com"
    acceptance.emails.extend([owner_email, invitee_email])

    # 1. register: owner user + tenant + main project, pending verification.
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": owner_email,
            "password": PASSWORD_OK,
            "tenantName": "E4 Acceptance",
        },
    )
    assert registered.status_code == 201, registered.text
    owner = registered.json()
    assert owner["roles"] == ["owner"]
    tenant_id = uuid.UUID(owner["tenantId"])
    acceptance.tenant_id = tenant_id

    me = client.get("/api/v1/auth/me", headers=_auth(owner))
    assert me.status_code == 200, me.text
    assert me.json()["status"] == "pending_verification"
    assert me.json()["emailVerifiedAt"] is None

    # 2. console verification email → verify-email → active; token replay fails.
    verified = client.post("/api/v1/auth/verify-email", json={"token": _latest_email_token(caplog)})
    assert verified.status_code == 204, verified.text
    me = client.get("/api/v1/auth/me", headers=_auth(owner))
    assert me.json()["status"] == "active"
    assert me.json()["emailVerifiedAt"] is not None
    replay = client.post(
        "/api/v1/auth/verify-email", json={"token": _latest_email_token(caplog)}
    )
    assert replay.status_code == 400
    assert _error_code(replay) == "TOKEN_INVALID"

    # 3. login issues a fresh session.
    login = client.post("/api/v1/auth/login", json={"email": owner_email, "password": PASSWORD_OK})
    assert login.status_code == 200, login.text
    first = login.json()

    # 4. refresh rotates the session; the old tokens die immediately.
    refreshed = client.post("/api/v1/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert refreshed.status_code == 200, refreshed.text
    rotated = refreshed.json()
    assert rotated["sessionId"] != first["sessionId"]
    stale = client.get("/api/v1/auth/me", headers=_auth(first))
    assert stale.status_code == 401
    assert _error_code(stale) == "SESSION_REVOKED"
    stale_refresh = client.post("/api/v1/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert stale_refresh.status_code == 401
    assert _error_code(stale_refresh) == "REFRESH_TOKEN_INVALID"

    # 5. logout consumes the refresh token and ends the session.
    logout = client.post(
        "/api/v1/auth/logout", headers=_auth(rotated), json={"refreshToken": rotated["refreshToken"]}
    )
    assert logout.status_code == 204, logout.text
    me = client.get("/api/v1/auth/me", headers=_auth(rotated))
    assert me.status_code == 401

    # 6. login again: the owner session used for the rest of the chain.
    login = client.post("/api/v1/auth/login", json={"email": owner_email, "password": PASSWORD_OK})
    assert login.status_code == 200, login.text
    owner_tokens = login.json()

    # 7. invite a viewer through the tenant API.
    invite = client.post(
        f"/api/v1/tenants/{tenant_id}/members/invite",
        headers=_auth(owner_tokens),
        json={"email": invitee_email, "role": "viewer"},
    )
    assert invite.status_code == 200, invite.text
    invite_token = invite.json()["token"]
    assert invite_token

    # 8. accept the invitation: account created, verified, session issued.
    accepted = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": invite_token, "password": PASSWORD_INVITEE, "displayName": "E4 Invitee"},
    )
    assert accepted.status_code == 200, accepted.text
    accepted_body = accepted.json()
    assert accepted_body["createdUser"] is True
    invitee_id = accepted_body["userId"]
    invitee_tokens = accepted_body["session"]
    assert invitee_tokens is not None
    invitee_me = client.get("/api/v1/auth/me", headers=_auth(invitee_tokens))
    assert invitee_me.status_code == 200, invitee_me.text
    assert invitee_me.json()["status"] == "active"

    # 9. onboarding closure: template project → draft → publish → versions.
    project = client.post(
        "/api/v1/projects",
        headers=_auth(owner_tokens),
        json={
            "tenantId": str(tenant_id),
            "slug": "factory-ops",
            "name": "Factory Ops",
            "template": "retail-supply-chain",
        },
    )
    assert project.status_code == 201, project.text
    project_id = uuid.UUID(project.json()["id"])

    draft = client.get(f"/api/v1/projects/{project_id}/ontology/draft", headers=_auth(owner_tokens))
    assert draft.status_code == 200, draft.text
    revision = draft.json()["revision"]
    assert any(ot.get("apiName") == "Refund" for ot in draft.json()["schema"]["spec"]["objectTypes"])

    pack = copy.deepcopy(draft.json()["schema"])
    pack["spec"].setdefault("actionTypes", []).append(_ship_action())
    put = client.put(
        f"/api/v1/projects/{project_id}/ontology/draft",
        headers={**_auth(owner_tokens), "If-Match": str(revision)},
        json=pack,
    )
    assert put.status_code == 200, put.text
    published = client.post(
        f"/api/v1/projects/{project_id}/ontology/draft/publish",
        headers={**_auth(owner_tokens), "If-Match": str(put.json()["revision"])},
    )
    assert published.status_code == 200, published.text
    published_version = published.json()["published"]
    assert published_version["status"] == "published"
    versions = client.get(f"/api/v1/projects/{project_id}/ontology/versions", headers=_auth(owner_tokens))
    assert versions.status_code == 200, versions.text
    listed = versions.json()["versions"]
    assert any(
        item["version"] == published_version["version"] and item["status"] == "published"
        for item in listed
    )
    published_actions = published.json()["published"]["schema"]["spec"]["actionTypes"]
    assert any(action.get("apiName") == "AcceptanceShip" for action in published_actions)

    # 10. group-gated action: viewer cannot pass the operator gate at all.
    target = client.post(
        f"/api/v1/projects/{project_id}/objects/Refund",
        headers={**_auth(owner_tokens), "Idempotency-Key": "e4-refund-seed"},
        json={"data": REFUND_DATA},
    )
    assert target.status_code == 201, target.text

    denied_role = _execute(client, project_id, "e4-exec-viewer", invitee_tokens)
    assert denied_role.status_code == 403, denied_role.text
    assert _error_code(denied_role) == "FORBIDDEN"

    # 11. role change viewer → operator takes effect on the next request.
    patched = client.patch(
        f"/api/v1/tenants/{tenant_id}/members/{invitee_id}",
        headers=_auth(owner_tokens),
        json={"role": "operator"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["role"] == "operator"

    denied_group = _execute(client, project_id, "e4-exec-operator", invitee_tokens)
    assert denied_group.status_code == 403, denied_group.text
    assert _error_code(denied_group) == "ACTION_PERMISSION_DENIED"
    details = denied_group.json()["error"]["details"][0]
    assert details["requiredGroups"] == ["ops"]
    assert details["principalGroups"] == []

    # 12. group membership grants execute on the next request.
    group = client.post(
        f"/api/v1/tenants/{tenant_id}/groups",
        headers=_auth(owner_tokens),
        json={"name": "ops"},
    )
    assert group.status_code == 201, group.text
    group_id = group.json()["id"]
    members = client.put(
        f"/api/v1/tenants/{tenant_id}/groups/{group_id}/members",
        headers=_auth(owner_tokens),
        json={"userIds": [str(invitee_id)]},
    )
    assert members.status_code == 200, members.text

    granted = _execute(client, project_id, "e4-exec-granted", invitee_tokens)
    assert granted.status_code == 200, granted.text
    assert granted.json()["status"] == "succeeded"
    refund = client.get(
        f"/api/v1/projects/{project_id}/objects/Refund/{REFUND_DATA['refundId']}",
        headers=_auth(invitee_tokens),
    )
    assert refund.status_code == 200, refund.text
    assert refund.json()["data"]["status"] == "approved"

    # 13. removing the group member revokes execute on the next request.
    removed_member = client.put(
        f"/api/v1/tenants/{tenant_id}/groups/{group_id}/members",
        headers=_auth(owner_tokens),
        json={"userIds": []},
    )
    assert removed_member.status_code == 200, removed_member.text
    denied_again = _execute(client, project_id, "e4-exec-removed", invitee_tokens)
    assert denied_again.status_code == 403, denied_again.text
    assert _error_code(denied_again) == "ACTION_PERMISSION_DENIED"

    # 14. member removal revokes every active session immediately.
    deleted = client.delete(
        f"/api/v1/tenants/{tenant_id}/members/{invitee_id}", headers=_auth(owner_tokens)
    )
    assert deleted.status_code == 204, deleted.text
    invitee_me = client.get("/api/v1/auth/me", headers=_auth(invitee_tokens))
    assert invitee_me.status_code == 401
    assert _error_code(invitee_me) == "SESSION_REVOKED"

    # 15. non-members get the uniform 404, never an existence leak. The removed
    # member's session is revoked (401 above), so use an unrelated account.
    outsider_email = f"e4-outsider-{uuid.uuid4().hex[:8]}@example.com"
    acceptance.emails.append(outsider_email)
    outsider = client.post(
        "/api/v1/auth/register",
        json={
            "email": outsider_email,
            "password": PASSWORD_OK,
            "tenantName": f"E4 Other {uuid.uuid4().hex[:6]}",
        },
    )
    assert outsider.status_code == 201, outsider.text
    outsider_tokens = outsider.json()
    acceptance.extra_tenant_ids.append(uuid.UUID(outsider_tokens["tenantId"]))
    tenant_view = client.get(f"/api/v1/tenants/{tenant_id}", headers=_auth(outsider_tokens))
    assert tenant_view.status_code == 404
    assert _error_code(tenant_view) == "TENANT_NOT_FOUND"
    project_view = client.get(f"/api/v1/projects/{project_id}", headers=_auth(outsider_tokens))
    assert project_view.status_code == 404
    assert _error_code(project_view) == "PROJECT_NOT_FOUND"

    # 16. project limit: main + factory-ops + filler fills the tenant.
    filler = client.post(
        "/api/v1/projects",
        headers=_auth(owner_tokens),
        json={
            "tenantId": str(tenant_id),
            "slug": "e4-filler",
            "name": "E4 Filler",
            "template": "retail-supply-chain",
        },
    )
    assert filler.status_code == 201, filler.text
    over_limit = client.post(
        "/api/v1/projects",
        headers=_auth(owner_tokens),
        json={"tenantId": str(tenant_id), "slug": "e4-over", "name": "E4 Over"},
    )
    assert over_limit.status_code == 409
    assert _error_code(over_limit) == "PROJECT_LIMIT_REACHED"

    # 17. archived projects are read-only: writes fail, reads still work. The
    # factory-ops project carries a published ontology, so the archived gate is
    # what rejects the write.
    archived = client.delete(f"/api/v1/projects/{project_id}", headers=_auth(owner_tokens))
    assert archived.status_code == 200, archived.text
    assert archived.json()["status"] == "archived"
    write = client.post(
        f"/api/v1/projects/{project_id}/objects/Refund",
        headers={**_auth(owner_tokens), "Idempotency-Key": "e4-archived-write"},
        json={"data": REFUND_DATA},
    )
    assert write.status_code == 409
    assert _error_code(write) == "PROJECT_ARCHIVED"
    read = client.get(f"/api/v1/projects/{project_id}/objects/Refund", headers=_auth(owner_tokens))
    assert read.status_code == 200, read.text
    assert read.json()["total"] == 1
