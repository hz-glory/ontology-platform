"""PostgreSQL tests for project and tenant export jobs (P1-9b)."""

from __future__ import annotations

import json
import os
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_core.auth import AuthorizationError, Principal
from odp_core.enums import ActorType, Role
from odp_db.audit_service import CSV_COLUMNS
from odp_db.export_service import (
    ExportNotFound,
    ExportService,
    run_export_job,
)
from odp_db.models import (
    AuditEvent,
    ExportJob,
    ObjectRecord,
    Project,
    Tenant,
)
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL export tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class ExportContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def export_context() -> Iterator[ExportContext]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="export-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"export-{tenant_id.hex[:10]}", name="Export Test")
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"export-{project_id.hex[:10]}",
                name="Export Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        install = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, install.draft.revision, principal)
        session.add(
            ObjectRecord(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                project_id=project_id,
                object_type="Order",
                primary_key="O-EXPORT-1",
                title="ORD-EXPORT-1",
                data={"orderId": "O-EXPORT-1", "status": "draft"},
                revision=1,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        )
        session.add(
            AuditEvent(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                project_id=project_id,
                actor_type=ActorType.DEVELOPMENT.value,
                actor_id=uuid.uuid4(),
                event_type="object.created",
                resource_type="object",
                resource_id="O-EXPORT-1",
                event_metadata={"objectType": "Order"},
            )
        )
        session.commit()
    try:
        yield ExportContext(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_project_export_writes_zip_artifact(
    export_context: ExportContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ODP_EXPORT_DIR", str(tmp_path))
    assert _engine is not None
    monkeypatch.setattr(
        "odp_db.session.SessionLocal",
        sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False),
    )
    with _session() as session:
        job = ExportService(session).create_project_export(
            export_context.project_id, export_context.principal
        )
        assert job.status == "queued"
        queued = session.scalar(
            text("SELECT type FROM job_queue WHERE payload->>'exportJobId' = :id"),
            {"id": str(job.id)},
        )
        assert queued == "export_project"

    # The worker handler creates its own session, mirroring production.
    run_export_job({"exportJobId": str(job.id)})

    with _session() as session:
        job = session.scalar(select(ExportJob).where(ExportJob.id == job.id))
        assert job is not None
        assert job.status == "completed"
        assert job.artifact_name == f"{job.id}.zip"
        assert job.stats_json["objects"] == 1
        assert job.stats_json["auditEvents"] >= 1
        assert job.stats_json["schemas"] == 1
        artifact = ExportService(session).artifact_path(job)
        with zipfile.ZipFile(artifact) as archive:
            assert set(archive.namelist()) == {
                "schema.yaml",
                "objects.jsonl",
                "audit.csv",
                "manifest.json",
            }
            objects = [
                json.loads(line) for line in archive.read("objects.jsonl").decode().splitlines()
            ]
            assert objects[0]["primaryKey"] == "O-EXPORT-1"
            csv_text = archive.read("audit.csv").decode()
            assert csv_text.splitlines()[0] == ",".join(CSV_COLUMNS)
            assert "object.created" in csv_text
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["scope"] == "project"
            assert manifest["projectId"] == str(export_context.project_id)


def test_tenant_export_and_access_control(
    export_context: ExportContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ODP_EXPORT_DIR", str(tmp_path))
    viewer = Principal(
        subject="export-viewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.VIEWER}),
        tenant_id=export_context.tenant_id,
        is_development=True,
    )
    with _session() as session:
        with pytest.raises(AuthorizationError):
            ExportService(session).create_tenant_export(
                export_context.tenant_id, viewer
            )
        job = ExportService(session).create_tenant_export(
            export_context.tenant_id, export_context.principal
        )
        assert job.scope == "tenant"
        assert job.project_id is None
        assert session.scalar(
            text("SELECT type FROM job_queue WHERE payload->>'exportJobId' = :id"),
            {"id": str(job.id)},
        ) == "export_tenant"

    with _session() as worker_session:
        ExportService(worker_session).run_export(job.id)

    with _session() as session:
        job = session.scalar(select(ExportJob).where(ExportJob.id == job.id))
        assert job is not None
        artifact = ExportService(session).artifact_path(job)
        with zipfile.ZipFile(artifact) as archive:
            names = archive.namelist()
            assert any(name.startswith("schemas/") for name in names)
            assert "objects.jsonl" in names
        other_tenant = uuid.uuid4()
        with pytest.raises(ExportNotFound):
            ExportService(session).get_export(
                other_tenant, job.id, export_context.principal
            )
