"""PostgreSQL tests for external config registry and branch review (D10)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.external_config_service import ExternalConfigError, ExternalConfigService
from odp_db.models import AuditEvent, OntologyBranch, Project, Tenant
from odp_db.ontology_branch_service import OntologyBranchService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run external config PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="external-config-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"ext-{tenant_id.hex[:12]}", name="Ext Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"ext-{project_id.hex[:12]}",
                name="Ext Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' = :pid"),
                {"pid": str(project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_external_config_registry_and_branch_review(context: Context) -> None:
    with _session() as session:
        service = ExternalConfigService(session)
        service.upsert_config(context.project_id, "app", "quality-board", {"q": 1}, context.principal)
        service.upsert_config(context.project_id, "pipeline", "mes-sync", {"cron": "0 2 * * *"}, context.principal)
        assert len(service.list_configs(context.project_id, context.principal)) == 2
        with pytest.raises(ExternalConfigError):
            service.upsert_config(context.project_id, "app", "Bad Slug", {}, context.principal)

        branch_view = OntologyBranchService(session).create_branch(
            context.project_id, "external review", context.principal
        )
        branch_id = uuid.UUID(branch_view["id"])
        branch = session.scalar(select(OntologyBranch).where(OntologyBranch.id == branch_id))
        assert branch is not None
        assert "quality-board" in branch.base_external_configs_json["app"]

        # Main side changes after branch creation.
        service.upsert_config(context.project_id, "app", "quality-board", {"q": 2}, context.principal)
        service.upsert_config(context.project_id, "app", "new-board", {"q": 3}, context.principal)
        # Branch side changes its own snapshot.
        branch.external_configs_json = {
            "app": {"quality-board": {"q": 3}, "old-board": {"q": 0}},
            "pipeline": {"mes-sync": {"cron": "0 2 * * *"}},
        }
        session.commit()

        plan = service.branch_plan(context.project_id, branch_id, context.principal)
        statuses = {
            item["slug"]: item["status"]
            for items in plan["collections"].values()
            for item in items
        }
        assert statuses["quality-board"] == "conflict"
        assert statuses["new-board"] == "main_added"
        assert statuses["old-board"] == "branch_added"
        assert plan["canMerge"] is False

        reviewed = service.review_branch(context.project_id, branch_id, context.principal)
        assert reviewed["reviewedBy"] == context.principal.subject
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.event_type == "ontology_branch.external_reviewed"
            )
        )
        assert audit is not None and str(audit.resource_id) == str(branch_id)
        assert audit.event_metadata["conflicts"]
