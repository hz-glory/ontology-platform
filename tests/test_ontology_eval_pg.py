"""PostgreSQL tests for ontology A/B evaluation (E4)."""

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
from odp_db.models import Project, Tenant
from odp_db.ontology_eval_service import (
    EvalCase,
    OntologyEvalError,
    OntologyEvalService,
    load_suite,
)
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run ontology eval PG tests"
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
        subject="eval-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"eval-{tenant_id.hex[:12]}", name="Eval Tenant"))
        session.flush()
        session.add(Project(id=project_id, tenant_id=tenant_id, slug="demo", name="Demo"))
        session.commit()
    with _session() as session:
        ontology = OntologyService(session)
        pack = load_document(PACK_PATH)
        pack["spec"]["semanticConcepts"] = [
            {
                "apiName": "revenueConcept",
                "displayName": "Revenue",
                "description": "Net revenue",
                "terms": ["net revenue", "revenue"],
                "objectType": "Order",
            }
        ]
        pack["spec"]["knowledgePages"] = [
            {
                "apiName": "revenueDefinition",
                "displayName": "Revenue definition",
                "body": "Net revenue excludes refunds",
                "synonyms": ["net revenue"],
                "status": "certified",
                "certifiedBy": "finance",
            }
        ]
        install = ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id})
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_suite_loader() -> None:
    cases = load_suite()
    assert cases and all(case.expected_pages or case.expected_concepts for case in cases)


def test_ab_eval_reports_improvement_and_regressions(context: Context) -> None:
    with _session() as session:
        cases = (
            EvalCase("grounded", "net revenue definition", ("revenueDefinition",), ("revenueConcept",)),
            EvalCase("schema-only", "unknownTerm", (), ()),
        )
        report = OntologyEvalService(session).run(context.project_id, context.principal, cases=cases)
        assert report["passed"] is True
        grounded = next(item for item in report["cases"] if item["id"] == "grounded")
        assert grounded["status"] == "improved"
        assert grounded["groundedScore"] > grounded["baselineScore"]
        assert "grounded" in report["improved"]
        with pytest.raises(OntologyEvalError):
            load_suite(Path("/no/such/suite.yaml"))
