"""PostgreSQL acceptance for config-as-code object views (R3-1)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.object_view_service import ObjectViewNotFound, ObjectViewService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL object view tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="view-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"view-{tenant_id.hex[:10]}", name="View Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"view-{project_id.hex[:10]}",
                name="View Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        pack["spec"]["objectViews"] = [
            {
                "apiName": "supplierInbox",
                "displayName": "供应商收件箱",
                "objectType": "Supplier",
                "kind": "inbox",
                "columns": ["supplierId", "name", "status"],
            }
        ]
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_list_and_get_object_view(context: Context) -> None:
    with _session() as session:
        service = ObjectViewService(session)
        views = service.list_views(context.project_id, context.principal)
        assert [view["apiName"] for view in views] == ["supplierInbox"]

        view = service.get_view(context.project_id, "supplierInbox", context.principal)
        assert view["objectType"] == "Supplier"
        assert view["columns"] == ["supplierId", "name", "status"]

        with pytest.raises(ObjectViewNotFound):
            service.get_view(context.project_id, "missing", context.principal)
