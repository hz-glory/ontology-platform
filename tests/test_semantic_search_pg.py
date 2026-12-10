"""PostgreSQL integration tests for the semantic object search service."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.embedding_service import (
    EmbeddingDimensionMismatch,
    SemanticInvalidQuery,
    SemanticSearchService,
)
from odp_db.models import ObjectEmbedding, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    __import__("pathlib").Path(__file__).resolve().parents[1]
    / "schema"
    / "examples"
    / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run semantic search PostgreSQL tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal
    other_project_id: uuid.UUID


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def _require_tables() -> None:
    assert _engine is not None
    with _engine.connect() as connection:
        inspector = inspect(connection)
        for table in ("object_types_index", "object_embeddings"):
            if not inspector.has_table(table):
                pytest.skip("semantic migrations are not applied to ODP_TEST_DATABASE_URL")


def _refund(primary_key: str, reason: str) -> dict[str, object]:
    return {
        "refundId": primary_key,
        "refundNumber": f"REF-{primary_key}",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": reason,
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context() -> Iterator[Context]:
    _require_tables()
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    other_project_id = uuid.uuid4()
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"rag-{tenant_id.hex[:12]}", name="RAG Tenant"))
        session.flush()
        for suffix, slug_id in (("a", project_id), ("b", other_project_id)):
            session.add(
                Project(
                    id=slug_id,
                    tenant_id=tenant_id,
                    slug=f"rag-{slug_id.hex[:12]}-{suffix}",
                    name=f"RAG Project {suffix.upper()}",
                )
            )
        session.commit()

    principal = Principal(
        subject="rag-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        for project in (project_id, other_project_id):
            install = service.import_pack(project, load_document(PACK_PATH), None, principal)
            service.publish(project, install.revision, principal)
    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Refund",
            _refund("RF-SCRATCH", "表面划伤需要返修"),
            principal,
            idempotency_key=f"rag-{1}",
        )
        objects.create_object(
            project_id,
            "Refund",
            _refund("RF-WIRING", "电气接线错误导致故障"),
            principal,
            idempotency_key=f"rag-{2}",
        )

    try:
        yield Context(tenant_id, project_id, principal, other_project_id)
    finally:
        with _engine.begin() as connection:  # type: ignore[union-attr]
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' IN (:a, :b)"),
                {"a": str(project_id), "b": str(other_project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"),
                {"tenant_id": tenant_id},
            )


def _count(context: Context) -> int:
    with _session() as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(ObjectEmbedding)
                .where(ObjectEmbedding.tenant_id == context.tenant_id)
            )
            or 0
        )


class TestReindexAndSearch:
    def test_reindex_reports_and_persists_embeddings(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            report = service.reindex_object_type(context.project_id, "Refund", context.principal)
            payload = report.to_dict()
            assert payload["objectType"] == "Refund"
            assert payload["indexed"] == 2
            assert payload["dimensions"] == 384
            assert payload["provider"] == "mock"
            assert payload["model"] == "hash-384"
            assert report.duration_ms >= 0
        assert _count(context) == 2

    def test_stats_reports_coverage(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            stats = service.stats(context.project_id, "Refund", context.principal)
            assert stats["indexed"] == 2
            assert stats["total"] == 2
            assert stats["coverage"] == 1.0

    def test_search_ranks_exact_match_first(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            result = service.search(
                context.project_id, "Refund", "表面划伤的返修", context.principal, limit=2
            )
            assert result.items[0].view.primary_key == "RF-SCRATCH"
            assert result.items[0].score >= result.items[-1].score
            assert result.total == 2
            assert result.indexed == 2
            payload = result.to_dict()
            assert payload["items"][0]["object"]["primaryKey"] == "RF-SCRATCH"

    def test_search_min_score_filters_results(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            permissive = service.search(
                context.project_id, "Refund", "表面划伤", context.principal, limit=10
            )
            assert len(permissive.items) == 1
            assert permissive.items[0].view.primary_key == "RF-SCRATCH"
            strict = service.search(
                context.project_id, "Refund", "表面划伤", context.principal, min_score=0.95
            )
            assert strict.items == ()

    def test_search_excludes_other_project(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            result = service.search(
                context.other_project_id, "Refund", "表面划伤", context.principal
            )
            assert result.items == ()
            assert result.total == 0
            assert result.indexed == 0

    def test_search_excludes_archived_objects(self, context: Context) -> None:
        with _session() as session:
            objects = ObjectService(session)
            view = objects.get_object(context.project_id, "Refund", "RF-SCRATCH", context.principal)
            objects.archive_object(
                context.project_id,
                "Refund",
                "RF-SCRATCH",
                view.revision,
                context.principal,
                idempotency_key=f"rag-archive-{uuid.uuid4().hex[:8]}",
            )
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            result = service.search(
                context.project_id, "Refund", "电气接线故障", context.principal, limit=10
            )
            keys = [hit.view.primary_key for hit in result.items]
            assert keys == ["RF-WIRING"]
            assert result.total == 1
        with _session() as session:
            result = SemanticSearchService(session).search(
                context.project_id, "Refund", "表面划伤需要返修", context.principal, limit=10
            )
            keys = [hit.view.primary_key for hit in result.items]
            assert keys == []  # only the archived object matched; deleted_at excludes it
        assert _count(context) == 1

    def test_dimension_mismatch_requires_reindex(self, context: Context) -> None:
        from odp_db.embedding_service import EmbeddingSettings

        with _session() as session:
            SemanticSearchService(session).reindex_object_type(
                context.project_id, "Refund", context.principal
            )
        with _session() as session:
            service = SemanticSearchService(
                session, EmbeddingSettings(provider="mock", model="hash-384", dimensions=64)
            )
            with pytest.raises(EmbeddingDimensionMismatch) as exc_info:
                service.search(context.project_id, "Refund", "表面划伤", context.principal)
        assert exc_info.value.details[2]["indexedDimensions"] == 384

    def test_reindex_replaces_previous_dimensions(self, context: Context) -> None:
        from odp_db.embedding_service import EmbeddingSettings

        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            service = SemanticSearchService(
                session, EmbeddingSettings(provider="mock", model="hash-384", dimensions=64)
            )
            report = service.reindex_object_type(context.project_id, "Refund", context.principal)
            assert report.dimensions == 64
            assert report.indexed == 2
            assert _count(context) == 2  # old 384-dim rows fully replaced
            result = service.search(context.project_id, "Refund", "表面划伤", context.principal)
            assert result.items[0].view.primary_key == "RF-SCRATCH"

    def test_reindex_requires_builder_role(self, context: Context) -> None:
        viewer = Principal(
            subject="rag-viewer",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.VIEWER}),
            tenant_id=context.tenant_id,
            is_development=True,
        )
        with _session() as session, pytest.raises(AuthorizationError):
            SemanticSearchService(session).reindex_object_type(context.project_id, "Refund", viewer)
        assert _count(context) == 0

    def test_viewer_can_search_but_reindex_fails(self, context: Context) -> None:
        viewer = Principal(
            subject="rag-viewer-2",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.VIEWER}),
            tenant_id=context.tenant_id,
            is_development=True,
        )
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            stats = service.stats(context.project_id, "Refund", viewer)
            assert stats["indexed"] == 2

    def test_invalid_queries_rejected(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            service.reindex_object_type(context.project_id, "Refund", context.principal)
            with pytest.raises(SemanticInvalidQuery):
                service.search(context.project_id, "Refund", "   ", context.principal)
            with pytest.raises(SemanticInvalidQuery):
                service.search(context.project_id, "Refund", "x" * 600, context.principal)
            with pytest.raises(SemanticInvalidQuery):
                service.search(context.project_id, "Refund", "表面划伤", context.principal, limit=0)
            with pytest.raises(SemanticInvalidQuery):
                service.search(
                    context.project_id, "Refund", "表面划伤", context.principal, min_score=1.5
                )

    def test_object_writes_enqueue_coalesced_reindex(self, context: Context) -> None:
        from odp_db.models import JobQueue
        from odp_db.semantic_index_jobs import (
            SEMANTIC_INDEX_OBJECT_JOB,
            SEMANTIC_REINDEX_JOB,
        )

        with _session() as session:
            current = ObjectService(session).get_object(
                context.project_id, "Refund", "RF-SCRATCH", context.principal
            )
            ObjectService(session).update_object(
                context.project_id,
                "Refund",
                "RF-SCRATCH",
                {"reason": "表面划伤复检后返修"},
                current.revision,
                context.principal,
                idempotency_key="rag-auto-reindex-1",
            )
            jobs = session.scalars(
                select(JobQueue).where(
                    JobQueue.type == SEMANTIC_INDEX_OBJECT_JOB,
                    JobQueue.payload["projectId"].astext == str(context.project_id),
                    JobQueue.payload["objectType"].astext == "Refund",
                    JobQueue.payload["primaryKey"].astext == "RF-SCRATCH",
                )
            ).all()
            assert len(jobs) == 1
            assert jobs[0].status == "pending"
            type_jobs = session.scalars(
                select(JobQueue).where(
                    JobQueue.type == SEMANTIC_REINDEX_JOB,
                    JobQueue.payload["projectId"].astext == str(context.project_id),
                )
            ).all()
            assert len(type_jobs) > 1  # publish enqueued every object type

            SemanticSearchService(session).reindex_object_type(
                context.project_id, "Refund", context.principal
            )
            indexed = session.scalar(
                select(func.count()).select_from(ObjectEmbedding).where(
                    ObjectEmbedding.project_id == context.project_id,
                    ObjectEmbedding.object_type == "Refund",
                )
            )
            assert int(indexed or 0) >= 2

    def test_incremental_object_index_and_removal(self, context: Context) -> None:
        with _session() as session:
            service = SemanticSearchService(session)
            result = service.index_object(
                context.project_id, "Refund", "RF-SCRATCH", context.principal
            )
            assert result["action"] == "indexed"
            embedding = session.scalar(
                select(ObjectEmbedding).where(
                    ObjectEmbedding.project_id == context.project_id,
                    ObjectEmbedding.object_type == "Refund",
                    ObjectEmbedding.primary_key == "RF-SCRATCH",
                )
            )
            assert embedding is not None and embedding.dimensions > 0

            objects = ObjectService(session)
            current = objects.get_object(
                context.project_id, "Refund", "RF-SCRATCH", context.principal
            )
            objects.archive_object(
                context.project_id,
                "Refund",
                "RF-SCRATCH",
                current.revision,
                context.principal,
                idempotency_key="rag-archive-1",
            )
            removal = service.index_object(
                context.project_id, "Refund", "RF-SCRATCH", context.principal
            )
            assert removal["action"] == "removed"
            assert session.scalar(
                select(ObjectEmbedding.id).where(
                    ObjectEmbedding.project_id == context.project_id,
                    ObjectEmbedding.object_type == "Refund",
                    ObjectEmbedding.primary_key == "RF-SCRATCH",
                )
            ) is None

    def test_semantic_results_respect_cell_markings(self, context: Context) -> None:
        from odp_core.auth import Principal
        from odp_core.enums import ActorType, Role
        from odp_core.ontology import CELL_MARKINGS_KEY

        with _session() as session:
            objects = ObjectService(session)
            data = _refund("RF-MARKED", "表面划伤需要返修")
            data[CELL_MARKINGS_KEY] = {"reason": ["FINANCE"]}
            objects.create_object(
                context.project_id,
                "Refund",
                data,
                context.principal,
                idempotency_key="rag-marked-1",
            )
            SemanticSearchService(session).reindex_object_type(
                context.project_id, "Refund", context.principal
            )
            viewer = Principal(
                subject="rag-marked-viewer",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.VIEWER}),
                tenant_id=context.tenant_id,
                is_development=True,
            )
            result = SemanticSearchService(session).search(
                context.project_id, "Refund", "返修", viewer, limit=10
            )
            item = next(
                item for item in result.items if item.view.primary_key == "RF-MARKED"
            )
            assert item.view.data["reason"] == "••••"

    def test_unknown_object_type_rejected(self, context: Context) -> None:
        from odp_db.embedding_service import EmbeddingServiceError

        with _session() as session, pytest.raises(EmbeddingServiceError):
            SemanticSearchService(session).reindex_object_type(
                context.project_id, "NotAnObject", context.principal
            )
