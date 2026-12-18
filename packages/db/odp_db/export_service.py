"""Trackable project and tenant exports (P1-9b).

An authorized API request creates an ``ExportJob`` plus a queued worker job;
the worker writes a ZIP containing the schema pack, active objects as JSONL,
the audit trail as CSV, and a small manifest. The API then exposes status and
download without holding the request open while large datasets are scanned.
"""

from __future__ import annotations

import csv
import io
import json
import os
import uuid
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_core.ids import uuid7
from odp_db.audit_service import CSV_COLUMNS
from odp_db.data_residency_service import DataResidencyService
from odp_db.models import (
    AuditEvent,
    ExportJob,
    JobQueue,
    ObjectRecord,
    OntologyVersion,
    Project,
    Tenant,
)
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound
from odp_db.tenant_service import TenantNotFound

EXPORT_BATCH = 500


class ExportServiceError(OntologyServiceError):
    """Base error for export jobs."""


class ExportNotFound(ExportServiceError):
    code = "EXPORT_NOT_FOUND"
    status_code = 404

    def __init__(self, export_id: uuid.UUID) -> None:
        super().__init__(
            "export job not found",
            details=[{"exportId": str(export_id)}],
        )


class ExportArtifactMissing(ExportServiceError):
    code = "EXPORT_ARTIFACT_MISSING"
    status_code = 404

    def __init__(self, export_id: uuid.UUID) -> None:
        super().__init__(
            "export artifact is not available",
            details=[{"exportId": str(export_id)}],
        )


def export_dir() -> Path:
    """Artifact directory; defaults to ``var/exports`` under the repo root."""

    return Path(os.environ.get("ODP_EXPORT_DIR", "var/exports"))


def _isoformat(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if value is not None else ""


class ExportService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # API-side operations
    # ------------------------------------------------------------------

    def create_project_export(
        self, project_id: uuid.UUID, principal: Principal
    ) -> ExportJob:
        require_export_role(principal)
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None:
            raise ProjectNotFound(project_id)
        if principal.tenant_id is not None and project.tenant_id != principal.tenant_id:
            raise ProjectNotFound(project_id)
        DataResidencyService(self.session).assert_export_allowed(project.tenant_id)
        return self._create(
            scope="project",
            tenant_id=project.tenant_id,
            project_id=project.id,
            principal=principal,
        )

    def create_tenant_export(self, tenant_id: uuid.UUID, principal: Principal) -> ExportJob:
        require_export_role(principal)
        tenant = self.session.scalar(select(Tenant).where(Tenant.id == tenant_id))
        if tenant is None:
            raise TenantNotFound("tenant not found")
        if not principal.is_development and principal.tenant_id != tenant_id:
            raise TenantNotFound("tenant not found")
        DataResidencyService(self.session).assert_export_allowed(tenant.id)
        return self._create(
            scope="tenant",
            tenant_id=tenant.id,
            project_id=None,
            principal=principal,
        )

    def get_export(
        self, tenant_id: uuid.UUID, export_id: uuid.UUID, principal: Principal
    ) -> ExportJob:
        require_export_role(principal)
        job = self.session.scalar(
            select(ExportJob).where(
                ExportJob.id == export_id,
                ExportJob.tenant_id == tenant_id,
            )
        )
        if job is None:
            raise ExportNotFound(export_id)
        return job

    def list_exports(self, tenant_id: uuid.UUID, principal: Principal) -> list[ExportJob]:
        require_export_role(principal)
        return list(
            self.session.scalars(
                select(ExportJob)
                .where(ExportJob.tenant_id == tenant_id)
                .order_by(ExportJob.created_at.desc())
                .limit(50)
            )
        )

    def artifact_path(self, job: ExportJob) -> Path:
        if not job.artifact_name:
            raise ExportArtifactMissing(job.id)
        path = export_dir() / job.artifact_name
        if not path.is_file():
            raise ExportArtifactMissing(job.id)
        return path

    def _create(
        self,
        *,
        scope: str,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID | None,
        principal: Principal,
    ) -> ExportJob:
        job = ExportJob(
            id=uuid7(),
            tenant_id=tenant_id,
            project_id=project_id,
            scope=scope,
            status="queued",
            requested_by=str(principal.actor_id or principal.subject),
        )
        self.session.add(job)
        self.session.flush()
        self.session.add(
            JobQueue(
                id=uuid7(),
                type=f"export_{scope}",
                payload={
                    "exportJobId": str(job.id),
                    "tenantId": str(tenant_id),
                    "projectId": str(project_id) if project_id else None,
                },
            )
        )
        self.session.commit()
        return job

    # ------------------------------------------------------------------
    # Worker-side operation
    # ------------------------------------------------------------------

    def run_export(self, export_id: uuid.UUID) -> dict[str, Any]:
        job = self.session.scalar(select(ExportJob).where(ExportJob.id == export_id))
        if job is None:
            raise ExportNotFound(export_id)

        job.status = "running"
        job.started_at = datetime.now(UTC)
        job.error = None
        self.session.commit()

        try:
            stats = self._write_archive(job)
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)[:2000]
            job.finished_at = datetime.now(UTC)
            self.session.commit()
            raise

        job.status = "completed"
        job.finished_at = datetime.now(UTC)
        job.stats_json = stats
        self.session.commit()
        return stats

    def _write_archive(self, job: ExportJob) -> dict[str, Any]:
        target_dir = export_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        artifact_name = f"{job.id}.zip"
        final_path = target_dir / artifact_name
        temp_path = target_dir / f"{job.id}.zip.tmp"

        stats: dict[str, Any] = {
            "scope": job.scope,
            "generatedAt": _isoformat(datetime.now(UTC)),
            "objects": 0,
            "auditEvents": 0,
            "schemas": 0,
        }

        with zipfile.ZipFile(temp_path, "w", zipfile.ZIP_DEFLATED) as archive:
            if job.scope == "project":
                assert job.project_id is not None
                schema_text = self._project_schema(job.project_id)
                archive.writestr("schema.yaml", schema_text)
                stats["schemas"] = 1
                object_condition = ObjectRecord.project_id == job.project_id
                audit_condition = AuditEvent.project_id == job.project_id
            else:
                for name, text in self._tenant_schemas(job.tenant_id):
                    archive.writestr(f"schemas/{name}", text)
                    stats["schemas"] += 1
                object_condition = ObjectRecord.tenant_id == job.tenant_id
                audit_condition = AuditEvent.tenant_id == job.tenant_id

            with archive.open("objects.jsonl", "w") as handle:
                object_statement = (
                    select(ObjectRecord)
                    .where(object_condition, ObjectRecord.deleted_at.is_(None))
                    .order_by(ObjectRecord.id)
                    .execution_options(yield_per=EXPORT_BATCH)
                )
                for record in self.session.execute(object_statement).scalars():
                    row = {
                        "id": str(record.id),
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "title": record.title,
                        "data": record.data,
                        "revision": record.revision,
                        "createdAt": _isoformat(record.created_at),
                        "updatedAt": _isoformat(record.updated_at),
                    }
                    handle.write((json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8"))
                    stats["objects"] += 1

            with archive.open("audit.csv", "w") as handle:
                handle.write((",".join(CSV_COLUMNS) + "\n").encode("utf-8"))
                audit_statement = (
                    select(AuditEvent)
                    .where(audit_condition, AuditEvent.tenant_id == job.tenant_id)
                    .order_by(AuditEvent.created_at, AuditEvent.id)
                    .execution_options(yield_per=EXPORT_BATCH)
                )
                buffer = io.StringIO(newline="")
                writer = csv.writer(buffer, lineterminator="\n")
                for event in self.session.execute(audit_statement).scalars():
                    writer.writerow(
                        (
                            str(event.id),
                            _isoformat(event.created_at),
                            event.event_type,
                            event.actor_type,
                            str(event.actor_id) if event.actor_id else "",
                            event.resource_type,
                            event.resource_id or "",
                            str(event.project_id) if event.project_id else "",
                            str(event.grant_id) if event.grant_id else "",
                            event.ip or "",
                            event.user_agent or "",
                            _json(event.before),
                            _json(event.after),
                            _json(event.event_metadata),
                        )
                    )
                    if buffer.tell() >= 64 * 1024:
                        handle.write(buffer.getvalue().encode("utf-8"))
                        buffer.seek(0)
                        buffer.truncate(0)
                    stats["auditEvents"] += 1
                if buffer.tell() > 0:
                    handle.write(buffer.getvalue().encode("utf-8"))

            manifest = {
                "exportId": str(job.id),
                "scope": job.scope,
                "tenantId": str(job.tenant_id),
                "projectId": str(job.project_id) if job.project_id else None,
                "stats": stats,
            }
            archive.writestr(
                "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
            )

        temp_path.replace(final_path)
        job.artifact_name = artifact_name
        return stats

    def _project_schema(self, project_id: uuid.UUID) -> str:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(OntologyVersion.project_id == project_id)
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            return "{}\n"
        return yaml.safe_dump(version.schema_json, sort_keys=False, allow_unicode=True)

    def _tenant_schemas(self, tenant_id: uuid.UUID) -> list[tuple[str, str]]:
        projects = self.session.scalars(
            select(Project)
            .where(Project.tenant_id == tenant_id)
            .order_by(Project.slug)
        )
        items: list[tuple[str, str]] = []
        for project in projects:
            items.append(
                (
                    f"{project.slug}.yaml",
                    self._project_schema(project.id),
                )
            )
        return items


def require_export_role(principal: Principal) -> None:
    """Exports expose audit data and full object dumps; managers only."""

    require_role(principal, MANAGER_ROLES)


def run_export_job(payload: dict[str, Any]) -> None:
    """Worker handler for ``export_project`` / ``export_tenant`` queue entries."""

    from odp_db.session import SessionLocal

    export_id = uuid.UUID(str(payload["exportJobId"]))
    with SessionLocal() as session:
        ExportService(session).run_export(export_id)
