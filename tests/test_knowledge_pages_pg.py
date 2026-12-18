"""PostgreSQL tests for governed knowledge pages and agent feedback (E1)."""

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
from odp_db.knowledge_page_service import KnowledgePageError, KnowledgePageService
from odp_db.mcp_runtime import McpRuntime
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run knowledge page PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner: Principal
    viewer: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = Principal(
        subject="knowledge-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    viewer = Principal(
        subject="knowledge-agent",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"kp-{tenant_id.hex[:12]}", name="KP Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug="demo",
                name="Demo",
            )
        )
        session.commit()
    with _session() as session:
        ontology = OntologyService(session)
        pack = load_document(PACK_PATH)
        pack["spec"]["knowledgePages"] = [
            {
                "apiName": "revenueDefinition",
                "displayName": "Revenue definition",
                "body": "Net revenue excludes refunds.",
                "synonyms": ["net revenue", "NRR"],
                "source": "finance",
                "sourceRefs": ["Order.totalAmount"],
                "status": "certified",
                "certifiedBy": "finance-steward",
            }
        ]
        install = ontology.import_pack(project_id, pack, None, owner)
        ontology.publish(project_id, install.revision, owner)
    try:
        yield Context(tenant_id, project_id, owner, viewer)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_retrieve_feedback_draft_and_certify(context: Context) -> None:
    with _session() as session:
        service = KnowledgePageService(session)
        pages = service.list_pages(context.project_id, context.viewer)
        assert [page["apiName"] for page in pages] == ["revenueDefinition"]
        hits = service.search(context.project_id, "net revenue", context.viewer)
        assert hits and hits[0]["apiName"] == "revenueDefinition"
        assert hits[0]["sourceRefs"] == ["Order.totalAmount"]

        result = service.submit_feedback(
            context.project_id, "revenueDefinition", True, "used it", context.viewer
        )
        assert result["feedback"]["useful"] == 1

        draft = service.create_page(
            context.project_id,
            api_name="activeCustomerDefinition",
            display_name="Active customer",
            body="A customer with at least one fulfilled order.",
            synonyms=["active customer"],
            source="copilot",
            source_refs=["Order.status"],
            principal=context.viewer,
        )
        assert draft["status"] == "draft"
        # Draft never enters published runtime.
        published = service.list_pages(context.project_id, context.viewer)
        assert [page["apiName"] for page in published] == ["revenueDefinition"]

        certified = service.certify_page(
            context.project_id, "activeCustomerDefinition", context.owner
        )
        assert certified["status"] == "certified"
        with pytest.raises(KnowledgePageError):
            service.create_page(
                context.project_id,
                api_name="Bad Name",
                display_name="Bad",
                body="x",
                synonyms=[],
                source=None,
                source_refs=[],
                principal=context.viewer,
            )


def test_mcp_tools_expose_knowledge_loop(context: Context) -> None:
    with _session() as session:
        runtime = McpRuntime(session)
        names = {tool.name for tool in runtime.list_tools(context.project_id, context.viewer)}
        assert {"ontology_search", "ontology_submit_feedback", "ontology_create_page"} <= names
        found = runtime.call_tool(
            context.project_id,
            "ontology_search",
            {"query": "net revenue"},
            context.viewer,
        )
        assert found["items"][0]["apiName"] == "revenueDefinition"
        feedback = runtime.call_tool(
            context.project_id,
            "ontology_submit_feedback",
            {"apiName": "revenueDefinition", "useful": True},
            context.viewer,
        )
        assert feedback["feedback"]["useful"] >= 1
        created = runtime.call_tool(
            context.project_id,
            "ontology_create_page",
            {
                "apiName": "mcpLearnedDefinition",
                "displayName": "MCP learned definition",
                "body": "Learned from an agent conversation.",
            },
            context.viewer,
        )
        assert created["status"] == "draft"
        events = session.execute(
            text(
                "SELECT event_type FROM audit_events WHERE resource_id IN "
                "('revenueDefinition', 'mcpLearnedDefinition') ORDER BY created_at"
            )
        ).scalars().all()
        assert "ontology.feedback_submitted" in events
        assert "ontology.page_draft_created" in events
