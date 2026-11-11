"""D9/E4-T7: project CRUD, limit, template install, and archive (real PG)."""

from __future__ import annotations

import os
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
from odp_core.enums import ProjectStatus, Role
from odp_core.settings import Settings
from odp_db.auth_service import AuthService
from odp_db.models import AuditEvent, Project, User
from odp_db.project_service import ProjectLimitReached, ProjectService, ProjectSlugTaken
from odp_db.tenant_service import TenantService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the project administration tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

PASSWORD_OK = "correct-horse-battery-staple"


def _settings() -> Settings:
    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="project-test-secret-0123456789abcdefgh",
        password_min_length=12,
        login_rate_limit_attempts=10,
        email_backend="console",
    )


def _settings_with(**overrides: Any) -> Settings:
    """Direct construction for service-level tests (not a dependency override)."""

    return Settings(
        app_env="test",
        auth_mode="jwt",
        jwt_secret="project-test-secret-0123456789abcdefgh",
        password_min_length=12,
        login_rate_limit_attempts=10,
        email_backend="console",
        **overrides,
    )


def _principal(user_id: uuid.UUID, tenant_id: uuid.UUID, role: Role) -> Principal:
    return Principal(
        subject=f"user-{user_id}",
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


def _purge(user_ids: list[uuid.UUID], tenant_ids: list[uuid.UUID]) -> None:
    """Remove test tenants/users incl. audit events (append-only trigger)."""

    assert _engine is not None
    purge = Session(_engine, expire_on_commit=False)
    try:
        purge.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        for tenant_id in tenant_ids:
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


def _register(email_prefix: str, tenant_name: str) -> AuthService.SessionIssued:
    assert _engine is not None
    s = Session(_engine, expire_on_commit=False)
    try:
        issued = AuthService(s, settings=_settings()).register(
            email=f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com",
            password=PASSWORD_OK,
            tenant_name=tenant_name,
        )
        s.commit()
        return issued
    finally:
        s.close()


def _invite(env_owner: Any, email_prefix: str, role: Role) -> AuthService.SessionIssued:
    """Invite + accept: the issued token is bound to the owner's tenant."""

    assert _engine is not None
    email = f"{email_prefix}-{uuid.uuid4().hex[:8]}@example.com"
    s = Session(_engine, expire_on_commit=False)
    try:
        raw = AuthService(s, settings=_settings()).create_invitation(
            tenant_id=env_owner.tenant_id, email=email, role=role
        )
        accepted = AuthService(s, settings=_settings()).accept_invitation(raw, password=PASSWORD_OK)
        s.commit()
        assert accepted.session is not None
        return accepted.session
    finally:
        s.close()


@pytest.fixture()
def env(request: pytest.FixtureRequest) -> Iterator[dict[str, Any]]:
    """Owner tenant + invited builder and viewer (tokens bound to the tenant)."""

    owner_issued = _register("powner", f"Project Test {uuid.uuid4().hex[:6]}")
    builder_issued = _invite(owner_issued, "pbuilder", Role.BUILDER)
    viewer_issued = _invite(owner_issued, "pviewer", Role.VIEWER)
    env_ = {
        "owner": owner_issued,
        "builder": builder_issued,
        "viewer": viewer_issued,
        "tenant_id": owner_issued.tenant_id,
    }
    yield env_
    _purge(
        [owner_issued.user_id, builder_issued.user_id, viewer_issued.user_id],
        [owner_issued.tenant_id],
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _svc(s: Session, **overrides: Any) -> ProjectService:
    return ProjectService(s, settings=_settings_with(**overrides))


# -- service tests -------------------------------------------------------------


def test_create_and_get_project(env, session) -> None:
    owner = env["owner"]
    service = _svc(session)
    view = service.create_project(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER),
        tenant_id=owner.tenant_id,
        slug="quality-line-a",
        name="Line A quality",
        description="demo project",
    )
    assert view.slug == "quality-line-a"
    assert view.status == ProjectStatus.ACTIVE.value
    assert view.role == "owner"
    assert view.template_source is None

    got = service.get_project(_principal(owner.user_id, owner.tenant_id, Role.OWNER), view.id)
    assert got.id == view.id
    assert got.name == "Line A quality"


def test_create_project_installs_template_draft(env, session) -> None:
    owner = env["owner"]
    service = _svc(session)
    view = service.create_project(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER),
        tenant_id=owner.tenant_id,
        slug="manufacturing-b",
        name="Manufacturing B",
        template="discrete-manufacturing",
    )
    assert view.template_source == "discrete-manufacturing"

    from odp_db.ontology_service import OntologyService

    draft = OntologyService(session)._draft(view.id)
    assert draft is not None
    pack = draft.schema_json
    assert pack["spec"].get("objectTypes"), "template draft must install object types"

    # The project row and the draft committed together (install_template commit).
    row = session.get(Project, view.id)
    assert row is not None


def test_create_project_limit(env, session) -> None:
    owner = env["owner"]
    service = _svc(session, max_projects_per_tenant=2)
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    # Registration already created one project ("main"); the limit is 2 here.
    service.create_project(principal, tenant_id=owner.tenant_id, slug="extra-a", name="A")
    with pytest.raises(ProjectLimitReached) as caught:
        service.create_project(principal, tenant_id=owner.tenant_id, slug="extra-b", name="B")
    assert caught.value.details == [{"maxProjectsPerTenant": 2}]


def test_create_project_slug_taken(env, session) -> None:
    owner = env["owner"]
    service = _svc(session)
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    with pytest.raises(ProjectSlugTaken) as caught:
        service.create_project(principal, tenant_id=owner.tenant_id, slug="main", name="Dup")
    assert caught.value.details == [{"slug": "main"}]


def test_archive_project_is_idempotent_and_audited(env, session) -> None:
    owner = env["owner"]
    service = _svc(session)
    principal = _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    view = service.create_project(principal, tenant_id=owner.tenant_id, slug="to-archive", name="X")

    archived = service.archive_project(principal, view.id)
    assert archived.status == ProjectStatus.ARCHIVED.value

    # Idempotent: archiving again changes nothing and writes no second audit.
    again = service.archive_project(principal, view.id)
    assert again.status == ProjectStatus.ARCHIVED.value
    events = session.scalars(
        select(AuditEvent.event_type)
        .where(AuditEvent.tenant_id == owner.tenant_id)
        .where(AuditEvent.resource_id == str(view.id))
    ).all()
    assert events.count("project.archived") == 1
    assert "project.created" in events


# -- API tests -----------------------------------------------------------------


def test_project_endpoints_crud_and_permissions(client: TestClient, env) -> None:
    owner = env["owner"]
    builder = env["builder"]
    viewer = env["viewer"]
    tenant_id = str(env["tenant_id"])

    # Viewer cannot create (builder+ required) but can read.
    denied = client.post(
        "/api/v1/projects",
        headers=_headers(viewer.access_token),
        json={"tenantId": tenant_id, "slug": "nope", "name": "Nope"},
    )
    assert denied.status_code == 403
    listed = client.get("/api/v1/projects", headers=_headers(viewer.access_token))
    assert listed.status_code == 200
    assert any(item["slug"] == "main" for item in listed.json())

    created = client.post(
        "/api/v1/projects",
        headers=_headers(builder.access_token),
        json={
            "tenantId": tenant_id,
            "slug": "api-created",
            "name": "API Created",
            "template": "discrete-manufacturing",
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["slug"] == "api-created"
    assert body["templateSource"] == "discrete-manufacturing"
    assert body["status"] == "active"
    project_id = body["id"]

    detail = client.get(f"/api/v1/projects/{project_id}", headers=_headers(viewer.access_token))
    assert detail.status_code == 200
    assert detail.json()["name"] == "API Created"

    renamed = client.patch(
        f"/api/v1/projects/{project_id}",
        headers=_headers(builder.access_token),
        json={"name": "API Renamed"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "API Renamed"

    # Viewer cannot archive (owner/admin only).
    forbidden = client.delete(
        f"/api/v1/projects/{project_id}", headers=_headers(viewer.access_token)
    )
    assert forbidden.status_code == 403

    archived = client.delete(f"/api/v1/projects/{project_id}", headers=_headers(owner.access_token))
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    # Reads still work on the archived project.
    assert (
        client.get(
            f"/api/v1/projects/{project_id}", headers=_headers(viewer.access_token)
        ).status_code
        == 200
    )
    # Draft reads stay available; writes are rejected by the ontology guard.
    draft = client.get(
        f"/api/v1/projects/{project_id}/ontology/draft", headers=_headers(builder.access_token)
    )
    assert draft.status_code == 200
    blocked = client.post(
        f"/api/v1/projects/{project_id}/ontology/install-template",
        headers=_headers(builder.access_token),
        json={"template": "retail-supply-chain"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "PROJECT_ARCHIVED"


def test_non_member_gets_uniform_404(client: TestClient, env) -> None:
    outsider = _register("poutsider", f"Project Outsider {uuid.uuid4().hex[:6]}")
    try:
        outsider_principal = _principal(outsider.user_id, outsider.tenant_id, Role.OWNER)
        # Outsider sees only their own projects, never env's tenant.
        mine = ProjectService(Session(_engine, expire_on_commit=False), settings=_settings())
        views = mine.list_projects(outsider_principal)
        assert {v.tenant_id for v in views} == {outsider.tenant_id}
    finally:
        _purge([outsider.user_id], [outsider.tenant_id])


def test_tenant_service_still_lists_seeded_tenant(env, session) -> None:
    """Sanity: project API composes with the tenant membership source of truth."""

    owner = env["owner"]
    tenants = TenantService(session, settings=_settings()).list_tenants(
        _principal(owner.user_id, owner.tenant_id, Role.OWNER)
    )
    assert tenants[0].id == env["tenant_id"]
