"""Tenant audit center on real PostgreSQL (P0-4).

Covers the tenant-wide listing (time/type/actor/resource/project filters and
pagination), facets, before/after payloads, the auditor read-only gate, the
cross-tenant 404 rule, and CSV export honouring the active filters.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_runtime_settings, get_session
from odp_api.main import app
from odp_core.settings import Settings
from odp_db.models import User

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL audit center tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="audit-center-secret-0123456789abcdef",
        password_min_length=12,
        login_rate_limit_attempts=50,
        email_backend="console",
        public_web_url="http://web.test",
    )


def _settings_dependency() -> Settings:
    return _settings()


@pytest.fixture()
def client(caplog: pytest.LogCaptureFixture) -> Iterator[TestClient]:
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
    app.dependency_overrides[get_runtime_settings] = _settings_dependency
    caplog.set_level(logging.INFO)
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def emails() -> list[str]:
    return []


def _latest_email_token(caplog: pytest.LogCaptureFixture) -> str:
    matches = re.findall(r"Token: ([A-Za-z0-9_-]+)", caplog.text)
    assert matches, "no console email token captured"
    return matches[-1]


def _register_owner(
    client: TestClient, emails: list[str], caplog: pytest.LogCaptureFixture
) -> tuple[dict, str, uuid.UUID]:
    email = f"audit-owner-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(email)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD_OK,
            "tenantName": f"Audit Center {uuid.uuid4().hex[:6]}",
        },
    )
    assert registered.status_code == 201, registered.text
    verified = client.post(
        "/api/v1/auth/verify-email", json={"token": _latest_email_token(caplog)}
    )
    assert verified.status_code == 204, verified.text
    return registered.json(), email, uuid.UUID(registered.json()["tenantId"])


def _auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def _published_project(client: TestClient, owner: dict, tenant_id: uuid.UUID) -> uuid.UUID:
    project = client.post(
        "/api/v1/projects",
        headers=_auth(owner),
        json={
            "tenantId": str(tenant_id),
            "slug": "audit-ops",
            "name": "Audit Ops",
            "template": "retail-supply-chain",
        },
    )
    assert project.status_code == 201, project.text
    project_id = uuid.UUID(project.json()["id"])
    draft = client.get(f"/api/v1/projects/{project_id}/ontology/draft", headers=_auth(owner))
    assert draft.status_code == 200, draft.text
    published = client.post(
        f"/api/v1/projects/{project_id}/ontology/draft/publish",
        headers={**_auth(owner), "If-Match": str(draft.json()["revision"])},
    )
    assert published.status_code == 200, published.text
    return project_id


def _invite(
    client: TestClient,
    owner: dict,
    tenant_id: uuid.UUID,
    emails: list[str],
    *,
    role: str,
) -> tuple[dict, str]:
    email = f"audit-{role}-{uuid.uuid4().hex[:8]}@example.com"
    emails.append(email)
    invited = client.post(
        f"/api/v1/tenants/{tenant_id}/members/invite",
        headers=_auth(owner),
        json={"email": email, "role": role},
    )
    assert invited.status_code == 200, invited.text
    accepted = client.post(
        "/api/v1/auth/accept-invite",
        json={"token": invited.json()["token"], "password": PASSWORD_OK},
    )
    assert accepted.status_code == 200, accepted.text
    session = accepted.json()["session"]
    assert session is not None
    return session, email


def _cleanup(tenant_ids: list[uuid.UUID], emails: list[str]) -> None:
    assert _engine is not None
    with Session(_engine, expire_on_commit=False) as session:
        session.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        try:
            for tenant_id in tenant_ids:
                for table in (
                    "audit_events",
                    "projects",
                    "memberships",
                    "sessions",
                    "invitations",
                    "groups",
                ):
                    session.execute(
                        text(f"DELETE FROM {table} WHERE tenant_id = :t"), {"t": str(tenant_id)}
                    )
            for email in emails:
                user = session.scalar(select(User).where(User.email == email))
                if user is None:
                    continue
                for table in ("memberships", "sessions", "user_identities", "group_members"):
                    session.execute(
                        text(f"DELETE FROM {table} WHERE user_id = :u"), {"u": str(user.id)}
                    )
                session.execute(
                    text("DELETE FROM login_attempts WHERE email = :e"), {"e": email}
                )
                session.execute(
                    text("DELETE FROM auth_tokens WHERE user_id = :u"), {"u": str(user.id)}
                )
                session.delete(user)
            for tenant_id in tenant_ids:
                session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": str(tenant_id)})
            session.commit()
        finally:
            session.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            session.commit()


def _list(client: TestClient, tenant_id: uuid.UUID, tokens: dict, **params: object):
    return client.get(
        f"/api/v1/tenants/{tenant_id}/audit-events",
        headers=_auth(tokens),
        params=params,
    )


def test_audit_filters_pagination_facets_and_payloads(client, emails, caplog) -> None:
    owner, _, tenant_id = _register_owner(client, emails, caplog)
    project_id = _published_project(client, owner, tenant_id)
    _invite(client, owner, tenant_id, emails, role="viewer")

    try:
        baseline = _list(client, tenant_id, owner, limit=200)
        assert baseline.status_code == 200, baseline.text
        body = baseline.json()
        assert body["total"] >= 3
        assert body["limit"] == 200 and body["offset"] == 0

        types = {item["eventType"] for item in body["items"]}
        assert {"project.created", "schema.published", "member.invited"} <= types

        # Newest first.
        created = [item["createdAt"] for item in body["items"]]
        assert created == sorted(created, reverse=True)

        # Facets ignore their own filter but keep the others.
        facets = body["facets"]
        assert any(item["value"] == "project.created" for item in facets["eventTypes"])
        assert any(item["value"] == "user" for item in facets["actorTypes"])
        assert any(item["value"] == "project" for item in facets["resourceTypes"])

        # Event-type prefix filter.
        schema_only = _list(client, tenant_id, owner, eventType="schema.*")
        assert schema_only.status_code == 200, schema_only.text
        schema_body = schema_only.json()
        assert schema_body["total"] >= 1
        assert all(item["eventType"].startswith("schema.") for item in schema_body["items"])
        assert any(
            item["value"] == "schema.published" for item in schema_body["facets"]["eventTypes"]
        )

        # Exact event-type filter.
        project_only = _list(client, tenant_id, owner, eventType="project.created")
        assert project_only.status_code == 200, project_only.text
        project_body = project_only.json()
        assert project_body["total"] == 1
        event = project_body["items"][0]
        assert event["eventType"] == "project.created"
        assert event["resourceType"] == "project"
        assert event["resourceId"] == str(project_id)
        assert event["projectId"] == str(project_id)
        assert event["after"] is not None
        assert event["before"] is None
        assert event["actorType"] == "user"

        # Actor/resource/project filters.
        by_actor = _list(client, tenant_id, owner, actorType="user")
        assert by_actor.status_code == 200
        assert all(item["actorType"] == "user" for item in by_actor.json()["items"])

        by_resource = _list(client, tenant_id, owner, resourceType="project")
        assert by_resource.status_code == 200
        assert by_resource.json()["total"] == 1

        by_project = _list(client, tenant_id, owner, projectId=str(project_id))
        assert by_project.status_code == 200
        assert by_project.json()["total"] >= 1
        assert all(item["projectId"] == str(project_id) for item in by_project.json()["items"])

        # Time window in the future returns nothing; a wide window keeps rows.
        future = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        empty = _list(client, tenant_id, owner, **{"from": future})
        assert empty.status_code == 200
        assert empty.json()["total"] == 0

        wide = _list(
            client,
            tenant_id,
            owner,
            **{"from": (datetime.now(UTC) - timedelta(days=1)).isoformat()},
        )
        assert wide.status_code == 200
        assert wide.json()["total"] == body["total"]

        # Pagination keeps the total and returns disjoint rows.
        first = _list(client, tenant_id, owner, limit=1, offset=0)
        second = _list(client, tenant_id, owner, limit=1, offset=1)
        assert first.json()["total"] == second.json()["total"] == body["total"]
        assert first.json()["items"][0]["id"] != second.json()["items"][0]["id"]
    finally:
        _cleanup([tenant_id], emails)


def test_audit_auditor_read_gate_and_cross_tenant_404(client, emails, caplog) -> None:
    owner, owner_email, tenant_id = _register_owner(client, emails, caplog)
    _published_project(client, owner, tenant_id)
    auditor, _ = _invite(client, owner, tenant_id, emails, role="auditor")
    viewer, _ = _invite(client, owner, tenant_id, emails, role="viewer")

    other_owner, _, other_tenant_id = _register_owner(client, emails, caplog)

    try:
        # Auditor reads the tenant trail.
        audit_page = _list(client, tenant_id, auditor)
        assert audit_page.status_code == 200, audit_page.text
        assert audit_page.json()["total"] >= 1

        # Auditor can export too.
        export = client.get(
            f"/api/v1/tenants/{tenant_id}/audit-events/export.csv",
            headers=_auth(auditor),
        )
        assert export.status_code == 200, export.text
        assert export.headers["content-type"].startswith("text/csv")

        # Auditor is read-only: no API key management, no project creation.
        keys = client.get(f"/api/v1/tenants/{tenant_id}/api-keys", headers=_auth(auditor))
        assert keys.status_code == 403
        assert keys.json()["error"]["code"] == "FORBIDDEN"

        created = client.post(
            "/api/v1/projects",
            headers=_auth(auditor),
            json={"tenantId": str(tenant_id), "slug": "nope", "name": "Nope"},
        )
        assert created.status_code == 403
        assert created.json()["error"]["code"] == "FORBIDDEN"

        # Viewer cannot read the tenant trail.
        denied = _list(client, tenant_id, viewer)
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "FORBIDDEN"

        # A member of another tenant gets a uniform 404, not a 403.
        foreign = _list(client, tenant_id, other_owner)
        assert foreign.status_code == 404, foreign.text
        assert foreign.json()["error"]["code"] == "TENANT_NOT_FOUND"

        foreign_export = client.get(
            f"/api/v1/tenants/{tenant_id}/audit-events/export.csv",
            headers=_auth(other_owner),
        )
        assert foreign_export.status_code == 404

        # The owner of the other tenant can read its own trail.
        own = _list(client, other_tenant_id, other_owner)
        assert own.status_code == 200, own.text
        assert own.json()["total"] >= 1
        assert all(
            item["eventType"] != "project.created" or item["resourceId"] != str(tenant_id)
            for item in own.json()["items"]
        )
    finally:
        _cleanup([tenant_id, other_tenant_id], emails)


def test_audit_csv_export_respects_active_filters(client, emails, caplog) -> None:
    owner, _, tenant_id = _register_owner(client, emails, caplog)
    project_id = _published_project(client, owner, tenant_id)

    try:
        unfiltered = client.get(
            f"/api/v1/tenants/{tenant_id}/audit-events/export.csv",
            headers=_auth(owner),
        )
        assert unfiltered.status_code == 200, unfiltered.text
        assert "attachment" in unfiltered.headers["content-disposition"]
        lines = unfiltered.text.strip().splitlines()
        header = lines[0].split(",")
        assert header[:5] == ["id", "created_at", "event_type", "actor_type", "actor_id"]
        assert "before" in header and "after" in header and "metadata" in header
        assert len(lines) >= 3

        filtered = client.get(
            f"/api/v1/tenants/{tenant_id}/audit-events/export.csv",
            headers=_auth(owner),
            params={"eventType": "project.created", "projectId": str(project_id)},
        )
        assert filtered.status_code == 200, filtered.text
        rows = filtered.text.strip().splitlines()
        assert len(rows) == 2  # header + one event
        assert "project.created" in rows[1]

        schema_only = client.get(
            f"/api/v1/tenants/{tenant_id}/audit-events/export.csv",
            headers=_auth(owner),
            params={"eventType": "schema.*"},
        )
        assert schema_only.status_code == 200
        schema_rows = schema_only.text.strip().splitlines()[1:]
        assert schema_rows
        assert all(",schema." in row for row in schema_rows)
    finally:
        _cleanup([tenant_id], emails)
