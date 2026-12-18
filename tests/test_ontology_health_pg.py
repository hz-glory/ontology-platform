"""PostgreSQL tests for ontology health insights (E3)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.knowledge_page_service import KnowledgePageService
from odp_db.models import Project, Tenant
from odp_db.ontology_health_service import OntologyHealthService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run ontology health PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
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
        subject="health-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"health-{tenant_id.hex[:12]}", name="Health Tenant"))
        session.flush()
        session.add(Project(id=project_id, tenant_id=tenant_id, slug="demo", name="Demo"))
        session.commit()
    with _session() as session:
        ontology = OntologyService(session)
        pack = load_document(PACK_PATH)
        pack["spec"]["knowledgePages"] = [
            {
                "apiName": "revenueDefinition",
                "displayName": "Revenue definition",
                "body": "Net revenue definition",
                "synonyms": ["revenue"],
                "status": "certified",
                "certifiedBy": "finance",
            },
            {
                "apiName": "unusedDefinition",
                "displayName": "Unused definition",
                "body": "Never retrieved",
                "synonyms": ["unused"],
                "status": "certified",
                "certifiedBy": "finance",
            },
        ]
        install = ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_health_report_reflects_usage_and_gaps(context: Context) -> None:
    with _session() as session:
        service = KnowledgePageService(session)
        service.search(context.project_id, "revenue", context.principal)
        service.submit_feedback(context.project_id, "revenueDefinition", True, None, context.principal)
        service.create_page(
            context.project_id,
            api_name="learnedDefinition",
            display_name="Learned definition",
            body="From an agent",
            synonyms=["learned"],
            source="copilot",
            source_refs=[],
            principal=context.principal,
        )
    with _session() as session:
        report = OntologyHealthService(session).report(context.project_id, context.principal)
        assert report["summary"]["certifiedPages"] == 2
        assert report["summary"]["draftPages"] == 1
        assert report["summary"]["retrievals"] >= 1
        revenue = next(page for page in report["pages"] if page["apiName"] == "revenueDefinition")
        assert revenue["citations"] >= 1 and revenue["useful"] == 1
        kinds = {suggestion["kind"] for suggestion in report["suggestions"]}
        assert {"low_usage", "draft_review"} <= kinds
