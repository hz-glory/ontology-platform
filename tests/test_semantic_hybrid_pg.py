"""PostgreSQL tests for hybrid retrieval, concept expansion and golden eval."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.embedding_service import SemanticInvalidQuery, SemanticSearchService
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService
from odp_db.semantic_eval import (
    SemanticEvalCase,
    SemanticEvalSuite,
    run_semantic_eval,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run hybrid retrieval PostgreSQL tests",
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _refund(primary_key: str, reason: str, status: str = "pending") -> dict[str, object]:
    return {
        "refundId": primary_key,
        "refundNumber": f"REF-{primary_key}",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": status,
        "reason": reason,
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        inspector = inspect(connection)
        for table in ("object_types_index", "object_embeddings"):
            if not inspector.has_table(table):
                pytest.skip("semantic migrations are not applied to ODP_TEST_DATABASE_URL")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="hybrid-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"hybrid-{tenant_id.hex[:12]}", name="Hybrid Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"hybrid-{project_id.hex[:12]}",
                name="Hybrid Project",
            )
        )
        session.commit()
    with _session() as session:
        pack = load_document(PACK_PATH)
        pack["spec"]["semanticConcepts"] = [
            {
                "apiName": "surfaceScratchConcept",
                "displayName": "表面划伤",
                "description": "表面划痕刮擦类缺陷",
                "objectType": "Refund",
                "property": "reason",
                "terms": ["表面划伤", "刮擦", "scratch", "D-SURF"],
            }
        ]
        service = OntologyService(session)
        install = service.import_pack(project_id, pack, None, principal)
        service.publish(project_id, install.revision, principal)
    with _session() as session:
        objects = ObjectService(session)
        for index, (key, reason) in enumerate(
            (
                ("RF-001", "电气接线错误导致故障"),
                ("RF-002", "物料短缺等待补货"),
                ("RF-003", "表面划伤需要返修"),
            ),
            1,
        ):
            objects.create_object(
                project_id,
                "Refund",
                _refund(key, reason),
                principal,
                idempotency_key=f"hybrid-seed-{index}",
            )
    try:
        yield Context(tenant_id, project_id, principal)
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


def _reindex(context: Context) -> None:
    with _session() as session:
        SemanticSearchService(session).reindex_object_type(
            context.project_id, "Refund", context.principal
        )


def test_hybrid_expands_concepts_and_reports_signals(context: Context) -> None:
    _reindex(context)
    with _session() as session:
        result = SemanticSearchService(session).search(
            context.project_id, "Refund", "刮擦", context.principal, limit=2, mode="hybrid"
        )
    assert result.mode == "hybrid"
    assert [hit.view.primary_key for hit in result.items][0] == "RF-003"
    assert [concept.api_name for concept in result.matched_concepts] == ["surfaceScratchConcept"]
    assert "scratch" in result.matched_concepts[0].terms
    top = result.items[0]
    assert "vectorScore" in top.signals and "bm25Score" in top.signals


def test_bm25_mode_works_without_embeddings(context: Context) -> None:
    with _session() as session:
        result = SemanticSearchService(session).search(
            context.project_id, "Refund", "电气接线错误", context.principal, limit=3, mode="bm25"
        )
    assert result.mode == "bm25"
    assert [hit.view.primary_key for hit in result.items][0] == "RF-001"
    assert all("vectorScore" not in hit.signals for hit in result.items)


def test_vector_mode_keeps_original_ranking(context: Context) -> None:
    _reindex(context)
    with _session() as session:
        result = SemanticSearchService(session).search(
            context.project_id, "Refund", "表面划伤", context.principal, limit=3, mode="vector"
        )
    assert result.mode == "vector"
    assert [hit.view.primary_key for hit in result.items][0] == "RF-003"
    assert result.matched_concepts == ()


def test_golden_eval_shows_hybrid_improvement(context: Context) -> None:
    _reindex(context)
    suite = SemanticEvalSuite(
        name="scratch-retrieval",
        description="Synonym retrieval over the scratch fixture.",
        cases=(
            SemanticEvalCase(
                id="synonym",
                query="刮擦",
                object_type="Refund",
                expected_primary_keys=("RF-003",),
            ),
            SemanticEvalCase(
                id="literal",
                query="表面划伤",
                object_type="Refund",
                expected_primary_keys=("RF-003",),
            ),
        ),
    )
    with _session() as session:
        report = run_semantic_eval(
            session, context.project_id, suite, context.principal, limit=2
        )
    assert report.passed
    assert report.recall_delta > 0
    assert report.modes["hybrid"].recall_at_k > report.modes["vector"].recall_at_k
    assert report.to_dict()["modes"]["hybrid"]["cases"][0]["matchedConcepts"]


def test_invalid_mode_is_rejected(context: Context) -> None:
    with _session() as session, pytest.raises(SemanticInvalidQuery):
        SemanticSearchService(session).search(
            context.project_id, "Refund", "刮擦", context.principal, mode="magic"
        )
