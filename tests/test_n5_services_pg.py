"""PostgreSQL acceptance for N5 agent lifecycle, eval experiments and documents."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.agent_eval_service import AgentEvalService
from odp_db.agent_service import AgentService
from odp_db.attachment_service import AttachmentService
from odp_db.document_intelligence_service import (
    DocumentExtractionUnsupported,
    DocumentIntelligenceService,
)
from odp_db.models import (
    AgentEvalExperiment,
    Project,
    Tenant,
)
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run PostgreSQL N5 tests"
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        inspector = inspect(connection)
        for table in ("agent_threads", "agent_eval_experiments", "document_chunks"):
            if not inspector.has_table(table):
                pytest.skip("N5 migrations are not applied to ODP_TEST_DATABASE_URL")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="n5-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )
    from odp_core.ontology import load_document

    pack = load_document(PACK_PATH)
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"n5-{tenant_id.hex[:10]}", name="N5 Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"n5-{project_id.hex[:10]}",
                name="N5 Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, 1, principal)
        ObjectService(session).create_object(
            project_id,
            "Refund",
            {
                "refundId": "RF-1",
                "refundNumber": "REF-1",
                "amount": {"amount": "10.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged",
                "requestedAt": "2026-10-28T10:00:00Z",
                "orderId": "O-1",
            },
            principal,
            idempotency_key="n5-refund",
        )
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )


def test_thread_lifecycle_and_run_history(context: Context) -> None:
    with _session() as session:
        service = AgentService(session)
        thread = service.create_thread(context.project_id, "原始标题", context.principal)
        assert thread.status == "active"

        renamed = service.rename_thread(
            context.project_id, thread.id, "重命名会话", context.principal
        )
        assert renamed.title == "重命名会话"

        archived = service.archive_thread(
            context.project_id, thread.id, context.principal
        )
        assert archived.status == "archived"
        assert archived.archived_at is not None
        assert all(
            item.id != thread.id
            for item in service.list_threads(context.project_id, context.principal)
        )
        assert any(
            item.id == thread.id
            for item in service.list_threads(
                context.project_id, context.principal, include_archived=True
            )
        )
        assert service.list_thread_runs(context.project_id, thread.id, context.principal) == ()


def test_eval_experiment_persists_and_compares(context: Context) -> None:
    with _session() as session:
        service = AgentEvalService(session)
        first = service.run_experiment(
            context.project_id, context.principal, suite="retail-supply-chain", name="baseline"
        )
        second = service.run_experiment(
            context.project_id,
            context.principal,
            suite="retail-supply-chain",
            name="candidate",
            baseline_id=uuid.UUID(first["id"]),
        )
        assert first["summary"]["total"] >= 1
        assert second["baselineId"] == first["id"]
        comparison = service.compare(
            context.project_id, uuid.UUID(first["id"]), uuid.UUID(second["id"]), context.principal
        )
        assert comparison["changes"] == []
        assert comparison["summary"]["fixed"] == 0
        assert (
            session.scalar(
                select(AgentEvalExperiment).where(
                    AgentEvalExperiment.id == uuid.UUID(second["id"])
                )
            )
            is not None
        )


def test_document_indexing_and_search(context: Context) -> None:
    content = (
        "质量事故复盘\n"
        "批次 BAT-1 在 2026-11-01 发现表面划伤缺陷，原因是刀具磨损。\n"
        "处置措施：更换刀具并复检同批次产品。\n" * 12
    ).encode("utf-8")
    with _session() as session:
        objects = AttachmentService(session)
        attachment = objects.upload(
            context.project_id,
            "Refund",
            "RF-1",
            "quality-note.txt",
            "text/plain",
            content,
            context.principal,
        )
        documents = DocumentIntelligenceService(session)
        indexed = documents.index_attachment(
            context.project_id, uuid.UUID(attachment["id"]), context.principal
        )
        assert indexed["chunks"] >= 1

        result = documents.search(
            context.project_id, "表面划伤的处置措施", context.principal, limit=3
        )
        assert len(result["items"]) >= 1
        assert result["items"][0]["attachmentId"] == attachment["id"]

        listed = documents.list_indexed(context.project_id, context.principal)
        assert [item["attachmentId"] for item in listed] == [attachment["id"]]

        pdf = objects.upload(
            context.project_id,
            "Refund",
            "RF-1",
            "scan.pdf",
            "application/pdf",
            b"%PDF-1.4 fake",
            context.principal,
        )
        with pytest.raises(DocumentExtractionUnsupported):
            documents.index_attachment(
                context.project_id, uuid.UUID(pdf["id"]), context.principal
            )
