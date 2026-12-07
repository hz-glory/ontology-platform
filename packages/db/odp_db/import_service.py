"""CSV import jobs, row validation, upsert, and relationship materialization."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import Any, Literal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role_or_grant_scope
from odp_core.csv_import import (
    CellIssue,
    CsvDocument,
    CsvImportError,
    CsvRow,
    MappingIssue,
    map_row,
    parse_csv,
    reverse_mapping,
    suggest_mapping,
    validate_mapping,
)
from odp_core.enums import (
    BUILDER_ROLES,
    ActorType,
    GrantScope,
    OntologyVersionStatus,
    ProjectStatus,
)
from odp_core.ids import uuid7
from odp_core.ontology import evaluate_write_quality
from odp_core.settings import get_settings
from odp_core.storage import LocalObjectStorage, ObjectStorage
from odp_db.models import (
    AuditEvent,
    ImportJob,
    ImportJobError,
    JobQueue,
    LinkTypeIndex,
    ObjectLink,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    OutboxEvent,
    Project,
)
from odp_db.object_service import (
    ObjectValidationIssue,
    _search_vector_expression,
    build_object_data,
    property_map,
    quality_rules_for,
    shared_types_for,
    title_for,
)
from odp_db.ontology_service import (
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectArchived,
    ProjectNotFound,
)
from odp_db.quality_gate_service import quarantine_payload
from odp_db.semantic_index_jobs import enqueue_semantic_reindex

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = frozenset({"succeeded", "partial", "failed", "cancelled"})


class ImportServiceError(OntologyServiceError):
    code = "IMPORT_ERROR"
    status_code = 400


class ImportNotFound(ImportServiceError):
    code = "IMPORT_NOT_FOUND"
    status_code = 404

    def __init__(self, import_id: uuid.UUID) -> None:
        super().__init__(
            "import job not found",
            details=[{"importId": str(import_id)}],
        )


class ImportTooLarge(ImportServiceError):
    code = "IMPORT_TOO_LARGE"
    status_code = 413


class ImportInvalidFile(ImportServiceError):
    code = "IMPORT_INVALID_FILE"
    status_code = 422


class ImportMappingInvalid(ImportServiceError):
    code = "IMPORT_MAPPING_INVALID"
    status_code = 422

    def __init__(self, issues: list[MappingIssue]) -> None:
        super().__init__(
            "CSV column mapping is invalid",
            details=[
                {
                    "code": issue.code,
                    "message": issue.message,
                    "column": issue.column,
                    "property": issue.property_name,
                }
                for issue in issues
            ],
        )
        self.issues = issues


class ImportNotCancellable(ImportServiceError):
    code = "IMPORT_NOT_CANCELLABLE"
    status_code = 409

    def __init__(self, status: str) -> None:
        super().__init__(
            "import job has already finished",
            details=[{"status": status}],
        )


@dataclass(frozen=True, slots=True)
class ImportErrorView:
    id: uuid.UUID
    row_number: int
    line_number: int | None
    column_name: str | None
    property_name: str | None
    code: str
    message: str
    raw_value: str | None
    created_at: datetime

    @classmethod
    def from_record(cls, record: ImportJobError) -> ImportErrorView:
        return cls(
            id=record.id,
            row_number=record.row_number,
            line_number=record.line_number,
            column_name=record.column_name,
            property_name=record.property_name,
            code=record.code,
            message=record.message,
            raw_value=record.raw_value,
            created_at=_to_utc_required(record.created_at),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "rowNumber": self.row_number,
            "lineNumber": self.line_number,
            "column": self.column_name,
            "property": self.property_name,
            "code": self.code,
            "message": self.message,
            "rawValue": self.raw_value,
            "createdAt": _isoformat(self.created_at),
        }


@dataclass(frozen=True, slots=True)
class ImportJobView:
    id: uuid.UUID
    project_id: uuid.UUID
    object_type: str
    status: str
    mode: str
    filename: str
    file_size: int
    row_count: int
    mapping: dict[str, str]
    options: dict[str, Any]
    stats: dict[str, Any]
    error: str | None
    requested_by_subject: str | None
    cancel_requested_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    expires_at: datetime
    file_purged_at: datetime | None
    created_at: datetime
    updated_at: datetime
    errors: tuple[ImportErrorView, ...] = ()
    error_count: int = 0

    @classmethod
    def from_record(
        cls,
        record: ImportJob,
        *,
        errors: tuple[ImportErrorView, ...] = (),
        error_count: int = 0,
    ) -> ImportJobView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            object_type=record.object_type,
            status=record.status,
            mode=record.mode,
            filename=record.filename,
            file_size=record.file_size,
            row_count=record.row_count,
            mapping={str(key): str(value) for key, value in record.mapping.items()},
            options=copy.deepcopy(record.options),
            stats=copy.deepcopy(record.stats),
            error=record.error,
            requested_by_subject=record.requested_by_subject,
            cancel_requested_at=_to_utc(record.cancel_requested_at),
            started_at=_to_utc(record.started_at),
            finished_at=_to_utc(record.finished_at),
            expires_at=_to_utc_required(record.expires_at),
            file_purged_at=_to_utc(record.file_purged_at),
            created_at=_to_utc_required(record.created_at),
            updated_at=_to_utc_required(record.updated_at),
            errors=errors,
            error_count=error_count,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "objectType": self.object_type,
            "status": self.status,
            "mode": self.mode,
            "filename": self.filename,
            "fileSize": self.file_size,
            "rowCount": self.row_count,
            "mapping": dict(self.mapping),
            "options": copy.deepcopy(self.options),
            "stats": copy.deepcopy(self.stats),
            "error": self.error,
            "requestedBy": self.requested_by_subject,
            "cancelRequestedAt": _isoformat(self.cancel_requested_at),
            "startedAt": _isoformat(self.started_at),
            "finishedAt": _isoformat(self.finished_at),
            "expiresAt": _isoformat(self.expires_at),
            "filePurgedAt": _isoformat(self.file_purged_at),
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
            "errors": [error.to_dict() for error in self.errors],
            "errorCount": self.error_count,
        }


@dataclass(frozen=True, slots=True)
class ImportPreviewRow:
    row_number: int
    line_number: int
    values: dict[str, Any]
    issues: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rowNumber": self.row_number,
            "lineNumber": self.line_number,
            "values": copy.deepcopy(self.values),
            "issues": [dict(issue) for issue in self.issues],
        }


@dataclass(frozen=True, slots=True)
class ImportPreview:
    columns: tuple[str, ...]
    total_rows: int
    mapping: dict[str, str]
    suggested_mapping: dict[str, str]
    rows: tuple[ImportPreviewRow, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": list(self.columns),
            "totalRows": self.total_rows,
            "mapping": dict(self.mapping),
            "suggestedMapping": dict(self.suggested_mapping),
            "rows": [row.to_dict() for row in self.rows],
        }


@dataclass(frozen=True, slots=True)
class ImportPage:
    items: tuple[ImportJobView, ...]
    total: int
    limit: int
    offset: int


@dataclass(slots=True)
class _ImportStats:
    total_rows: int
    processed_rows: int = 0
    created: int = 0
    updated: int = 0
    failed: int = 0
    links_created: int = 0
    links_deleted: int = 0
    links_skipped: int = 0
    link_errors: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "totalRows": self.total_rows,
            "processedRows": self.processed_rows,
            "created": self.created,
            "updated": self.updated,
            "failed": self.failed,
            "linksCreated": self.links_created,
            "linksDeleted": self.links_deleted,
            "linksSkipped": self.links_skipped,
            "linkErrors": self.link_errors,
        }


@dataclass(frozen=True, slots=True)
class _RowOutcome:
    outcome: Literal["created", "updated", "failed"]
    object_id: uuid.UUID | None = None
    errors: tuple[ImportJobError, ...] = ()


def _to_utc_required(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_utc(value: datetime | None) -> datetime | None:
    return _to_utc_required(value) if value is not None else None


def _isoformat(value: datetime | None) -> str | None:
    normalized = _to_utc(value)
    return normalized.isoformat() if normalized is not None else None


def _as_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _row_error(
    job: ImportJob,
    row: CsvRow,
    *,
    code: str,
    message: str,
    column: str | None = None,
    property_name: str | None = None,
    raw_value: str | None = None,
) -> ImportJobError:
    return ImportJobError(
        tenant_id=job.tenant_id,
        project_id=job.project_id,
        import_job_id=job.id,
        row_number=row.row_number,
        line_number=row.line_number,
        column_name=column,
        property_name=property_name,
        code=code,
        message=message[:1024],
        raw_value=raw_value[:4096] if raw_value is not None else None,
    )


class ImportService:
    """Project-scoped CSV import orchestration and worker entry points."""

    def __init__(self, session: Session, storage: ObjectStorage | None = None) -> None:
        self.session = session
        self.storage = storage or LocalObjectStorage()

    # ------------------------------------------------------------------
    # Preview and job creation
    # ------------------------------------------------------------------

    def preview_import(
        self,
        project_id: uuid.UUID,
        object_type: str,
        filename: str,
        content: bytes,
        mapping: dict[str, str] | None,
        principal: Principal,
    ) -> ImportPreview:
        self._require_builder(principal)
        project = self._active_project(project_id, principal)
        version = self._published_version(project)
        type_index = self._object_type_index(version, object_type)
        self._safe_filename(filename)
        document = self._parse_content(content, mapping, type_index)
        resolved = self._resolve_mapping(mapping, document.columns, type_index.config_json)
        shared_types = shared_types_for(version)
        reverse = reverse_mapping(resolved)

        rows = tuple(
            self._preview_row(
                row,
                resolved,
                reverse,
                type_index,
                shared_types,
                quality_rules=quality_rules_for(version),
            )
            for row in document.rows[:10]
        )
        return ImportPreview(
            columns=document.columns,
            total_rows=len(document.rows),
            mapping=resolved,
            suggested_mapping=suggest_mapping(document.columns, type_index.config_json),
            rows=rows,
        )

    def create_import(
        self,
        project_id: uuid.UUID,
        object_type: str,
        filename: str,
        content: bytes,
        mapping: dict[str, str] | None,
        mode: Literal["insert", "upsert"],
        materialize_links: bool,
        principal: Principal,
    ) -> ImportJobView:
        self._require_builder(principal)
        project = self._active_project(project_id, principal)
        version = self._published_version(project)
        type_index = self._object_type_index(version, object_type)
        safe_filename = self._safe_filename(filename)
        document = self._parse_content(content, mapping, type_index)
        resolved = self._resolve_mapping(mapping, document.columns, type_index.config_json)

        now = datetime.now(UTC)
        job_id = uuid7()
        storage_key = f"{project.tenant_id}/{project.id}/{job_id}.csv"
        settings = get_settings()
        self.storage.put(storage_key, content)

        try:
            job = ImportJob(
                id=job_id,
                tenant_id=project.tenant_id,
                project_id=project.id,
                object_type=object_type,
                status="queued",
                mode=mode,
                filename=safe_filename,
                storage_key=storage_key,
                file_size=len(content),
                file_sha256=hashlib.sha256(content).hexdigest(),
                row_count=len(document.rows),
                mapping=resolved,
                options={"materializeLinks": materialize_links},
                stats=_ImportStats(total_rows=len(document.rows)).to_dict(),
                requested_by_subject=principal.subject,
                requested_by_actor_type=principal.actor_type.value,
                requested_by_actor_id=principal.actor_id,
                expires_at=now + timedelta(days=settings.import_retention_days),
                created_at=now,
                updated_at=now,
            )
            self.session.add(job)
            self.session.flush()

            queue_job = JobQueue(
                type="import_csv",
                payload={"importJobId": str(job.id)},
                status="pending",
                available_at=now,
                created_at=now,
            )
            self.session.add(queue_job)
            self.session.flush()
            job.queue_job_id = queue_job.id

            self._audit_job(
                project,
                principal,
                job,
                event_type="import.queued",
                metadata={
                    "objectType": object_type,
                    "mode": mode,
                    "rowCount": len(document.rows),
                    "filename": safe_filename,
                },
            )
            self.session.commit()
        except Exception:
            self.session.rollback()
            self.storage.delete(storage_key)
            raise

        return ImportJobView.from_record(job)

    # ------------------------------------------------------------------
    # Reads and cancellation
    # ------------------------------------------------------------------

    def list_imports(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
    ) -> ImportPage:
        self._require_builder(principal)
        self._validate_page(limit, offset)
        project = self._project(project_id, principal)
        filters = [ImportJob.project_id == project.id]
        if status is not None:
            filters.append(ImportJob.status == status)
        total = self.session.scalar(select(func.count()).select_from(ImportJob).where(*filters))
        rows = self.session.scalars(
            select(ImportJob)
            .where(*filters)
            .order_by(ImportJob.created_at.desc(), ImportJob.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return ImportPage(
            items=tuple(ImportJobView.from_record(row) for row in rows),
            total=int(total or 0),
            limit=limit,
            offset=offset,
        )

    def get_import(
        self,
        project_id: uuid.UUID,
        import_id: uuid.UUID,
        principal: Principal,
        *,
        error_limit: int = 100,
    ) -> ImportJobView:
        self._require_builder(principal)
        project = self._project(project_id, principal)
        job = self._job(project, import_id)
        return self._job_view(job, error_limit=error_limit)

    def cancel_import(
        self,
        project_id: uuid.UUID,
        import_id: uuid.UUID,
        principal: Principal,
    ) -> ImportJobView:
        self._require_builder(principal)
        project = self._active_project(project_id, principal)
        job = self.session.scalar(
            select(ImportJob)
            .where(ImportJob.id == import_id, ImportJob.project_id == project.id)
            .with_for_update()
        )
        if job is None:
            raise ImportNotFound(import_id)
        if job.status in TERMINAL_STATUSES:
            raise ImportNotCancellable(job.status)

        now = datetime.now(UTC)
        job.cancel_requested_at = now
        job.updated_at = now
        if job.status == "queued":
            job.status = "cancelled"
            job.finished_at = now
            job.expires_at = now + timedelta(days=get_settings().import_retention_days)
            if job.queue_job_id is not None:
                self.session.execute(
                    update(JobQueue)
                    .where(JobQueue.id == job.queue_job_id)
                    .values(status="cancelled", completed_at=now)
                )
        self._audit_job(
            project,
            principal,
            job,
            event_type="import.cancel_requested",
            metadata={"status": job.status},
        )
        self.session.commit()
        return self._job_view(job, error_limit=100)

    def error_report_csv(
        self,
        project_id: uuid.UUID,
        import_id: uuid.UUID,
        principal: Principal,
    ) -> str:
        self._require_builder(principal)
        project = self._project(project_id, principal)
        self._job(project, import_id)
        errors = self.session.scalars(
            select(ImportJobError)
            .where(ImportJobError.import_job_id == import_id)
            .order_by(ImportJobError.row_number, ImportJobError.id)
        )
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "line_number",
                "row_number",
                "column",
                "property",
                "code",
                "message",
                "raw_value",
            ]
        )
        for error in errors:
            writer.writerow(
                [
                    error.line_number,
                    error.row_number,
                    _csv_safe(error.column_name),
                    _csv_safe(error.property_name),
                    error.code,
                    _csv_safe(error.message),
                    _csv_safe(error.raw_value),
                ]
            )
        return buffer.getvalue()

    # ------------------------------------------------------------------
    # Worker execution
    # ------------------------------------------------------------------

    def run_import(self, import_id: uuid.UUID) -> None:
        """Execute one import job. Safe to call from the worker or tests."""

        job = self.session.get(ImportJob, import_id)
        if job is None or job.status in TERMINAL_STATUSES:
            return
        stats = _ImportStats(
            total_rows=job.row_count,
            processed_rows=int(job.stats.get("processedRows", 0)),
            created=int(job.stats.get("created", 0)),
            updated=int(job.stats.get("updated", 0)),
            failed=int(job.stats.get("failed", 0)),
        )

        try:
            if job.status == "queued":
                job.status = "running"
                job.started_at = datetime.now(UTC)
                job.updated_at = job.started_at
                self._audit_job(
                    self._project_for_job(job),
                    self._principal_for_job(job),
                    job,
                    event_type="import.started",
                    metadata={"objectType": job.object_type},
                )
                self.session.commit()

            project = self._project_for_job(job)
            principal = self._principal_for_job(job)
            version = self._published_version(project)
            type_index = self._object_type_index(version, job.object_type)
            shared_types = shared_types_for(version)
            mapping = {str(key): str(value) for key, value in job.mapping.items()}
            reverse = reverse_mapping(mapping)

            try:
                content = self.storage.get(job.storage_key)
            except FileNotFoundError as exc:
                raise ImportInvalidFile("stored CSV file is missing", details=[]) from exc

            document = parse_csv(content, max_rows=get_settings().import_max_rows)
            mapping_issues = validate_mapping(mapping, document.columns, type_index.config_json)
            if mapping_issues:
                raise ImportMappingInvalid(mapping_issues)

            stats.total_rows = len(document.rows)
            job.row_count = len(document.rows)
            self._set_progress(job, stats)
            self.session.commit()

            object_ids: list[uuid.UUID] = []
            pending_errors: list[ImportJobError] = []
            page_size = get_settings().import_page_size
            cancelled = False

            for row in document.rows:
                if row.row_number % 50 == 0 and self._is_cancel_requested(job.id):
                    cancelled = True
                    break

                outcome = self._process_row(
                    job,
                    project,
                    principal,
                    type_index,
                    shared_types,
                    row,
                    mapping,
                    reverse,
                    job.mode,
                    len(document.columns),
                    quality_rules=quality_rules_for(version),
                )
                stats.processed_rows += 1
                if outcome.outcome == "created":
                    stats.created += 1
                    if outcome.object_id is not None:
                        object_ids.append(outcome.object_id)
                elif outcome.outcome == "updated":
                    stats.updated += 1
                    if outcome.object_id is not None:
                        object_ids.append(outcome.object_id)
                else:
                    stats.failed += 1

                pending_errors.extend(outcome.errors)
                if len(pending_errors) >= page_size:
                    self.session.add_all(pending_errors)
                    pending_errors.clear()
                    self._set_progress(job, stats)
                    self.session.commit()

                if stats.processed_rows % page_size == 0:
                    self.session.add_all(pending_errors)
                    pending_errors.clear()
                    self._set_progress(job, stats)
                    self.session.commit()

            if pending_errors:
                self.session.add_all(pending_errors)
            self._set_progress(job, stats)
            self.session.commit()

            if cancelled or self._is_cancel_requested(job.id):
                self._finish_job(job, "cancelled", stats)
                return

            if job.options.get("materializeLinks") and object_ids:
                try:
                    self._materialize_links(
                        job,
                        project,
                        version,
                        object_ids,
                        stats,
                    )
                except Exception as exc:  # pragma: no cover - defensive worker path
                    logger.exception("import.link_materialization_failed")
                    stats.link_errors += 1
                    job.error = f"link materialization failed: {exc}"[:2048]
                self._set_progress(job, stats)
                self.session.commit()

            status = "succeeded"
            if stats.failed:
                status = "partial" if stats.created + stats.updated else "failed"
            enqueue_semantic_reindex(self.session, project.id, job.object_type)
            self._finish_job(job, status, stats)
        except Exception as exc:
            logger.exception("import.failed import_id=%s", import_id)
            self.session.rollback()
            self._mark_failed(import_id, stats, exc)

    def materialize_links_for_type(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        object_ids: list[uuid.UUID] | None = None,
    ) -> int:
        """Rebuild foreign-key relationships for an object type."""

        self._require_builder(principal)
        project = self._project(project_id, principal)
        version = self._published_version(project)
        type_index = self._object_type_index(version, object_type)
        if object_ids is None:
            object_ids = list(
                self.session.scalars(
                    select(ObjectRecord.id).where(
                        ObjectRecord.project_id == project.id,
                        ObjectRecord.object_type == type_index.api_name,
                        ObjectRecord.deleted_at.is_(None),
                    )
                )
            )
        stats = _ImportStats(total_rows=0)
        self._materialize_links_for_ids(project, version, object_type, object_ids, stats)
        self.session.commit()
        return stats.links_created

    def purge_expired_files(self, *, limit: int = 500) -> int:
        """Delete stored CSV files whose retention window has elapsed.

        Import jobs and their row errors stay in PostgreSQL so history and the
        downloadable error report remain available; only the uploaded file is
        removed. ``file_purged_at`` makes the sweep idempotent.
        """

        now = datetime.now(UTC)
        jobs = self.session.scalars(
            select(ImportJob)
            .where(
                ImportJob.file_purged_at.is_(None),
                ImportJob.status.in_(TERMINAL_STATUSES),
                ImportJob.expires_at <= now,
            )
            .order_by(ImportJob.expires_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        purged = 0
        for job in jobs:
            try:
                self.storage.delete(job.storage_key)
            except Exception:
                logger.exception("import.storage_delete_failed import_id=%s", job.id)
                continue
            job.file_purged_at = now
            job.updated_at = now
            purged += 1
        self.session.commit()
        return purged

    # ------------------------------------------------------------------
    # Row processing
    # ------------------------------------------------------------------

    def _process_row(
        self,
        job: ImportJob,
        project: Project,
        principal: Principal,
        type_index: ObjectTypeIndex,
        shared_types: dict[str, dict[str, Any]],
        row: CsvRow,
        mapping: dict[str, str],
        reverse: dict[str, str],
        mode: str,
        expected_columns: int,
        quality_rules: Sequence[dict[str, Any]] = (),
    ) -> _RowOutcome:
        if row.column_count != expected_columns:
            return _RowOutcome(
                "failed",
                errors=(
                    _row_error(
                        job,
                        row,
                        code="COLUMN_COUNT_MISMATCH",
                        message=(
                            f"row has {row.column_count} columns; "
                            f"header has {expected_columns}"
                        ),
                        raw_value=",".join(row.extra_values) if row.extra_values else None,
                    ),
                ),
            )

        data, cell_issues = map_row(row, mapping, type_index.config_json, shared_types)
        errors = [
            _row_error(
                job,
                row,
                code=issue.code,
                message=issue.message,
                column=issue.column,
                property_name=issue.property_name,
                raw_value=issue.raw_value,
            )
            for issue in cell_issues
        ]
        if errors:
            return _RowOutcome("failed", errors=tuple(errors))

        primary_key_name = type_index.primary_key
        existing: ObjectRecord | None = None
        if mode == "upsert":
            candidate_key = data.get(primary_key_name)
            if candidate_key is None or candidate_key == "":
                return _RowOutcome(
                    "failed",
                    errors=(
                        _row_error(
                            job,
                            row,
                            code="REQUIRED",
                            message=f"primary key is required: {primary_key_name}",
                            column=reverse.get(primary_key_name),
                            property_name=primary_key_name,
                        ),
                    ),
                )
            existing = self.session.scalar(
                select(ObjectRecord)
                .where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == type_index.api_name,
                    ObjectRecord.primary_key == str(candidate_key),
                    ObjectRecord.deleted_at.is_(None),
                )
                .with_for_update()
            )

        if existing is not None:
            # Empty CSV cells mean "leave the existing value unchanged" for an
            # upsert; insert mode still treats them as missing required values.
            supplied = {key: value for key, value in data.items() if value is not None}
            supplied.pop(primary_key_name, None)
        else:
            supplied = dict(data)

        quarantine_violations = [
            violation
            for violation in evaluate_write_quality(
                quality_rules, type_index.api_name, data
            )
            if violation.enforcement == "quarantine"
        ]
        if quarantine_violations:
            quarantined = quarantine_payload(
                self.session,
                project,
                principal,
                object_type=type_index.api_name,
                data=data,
                violations=quarantine_violations,
                source="import",
                primary_key=str(data.get(type_index.primary_key))
                if type_index.primary_key
                else None,
            )
            return _RowOutcome(
                "failed",
                errors=(
                    _row_error(
                        job,
                        row,
                        code="QUALITY_QUARANTINED",
                        message=f"diverted to quarantine {quarantined.id}",
                    ),
                ),
            )

        validated, issues = build_object_data(
            type_index.config_json,
            shared_types,
            supplied,
            existing=copy.deepcopy(existing.data) if existing is not None else None,
            allow_form_hidden=True,
            quality_rules=quality_rules,
        )
        if issues:
            return _RowOutcome(
                "failed",
                errors=tuple(
                    self._validation_error(job, row, issue, reverse) for issue in issues
                ),
            )

        primary_key = str(validated[primary_key_name])
        if existing is None:
            duplicate_key = self.session.scalar(
                select(ObjectRecord.id).where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == type_index.api_name,
                    ObjectRecord.primary_key == primary_key,
                    ObjectRecord.deleted_at.is_(None),
                )
            )
            if duplicate_key is not None:
                return _RowOutcome(
                    "failed",
                    errors=(
                        _row_error(
                            job,
                            row,
                            code="OBJECT_ALREADY_EXISTS",
                            message="an active object with this primary key already exists",
                            column=reverse.get(primary_key_name),
                            property_name=primary_key_name,
                            raw_value=primary_key,
                        ),
                    ),
                )

        unique_issues = self._unique_issues(
            project,
            type_index,
            validated,
            exclude_id=existing.id if existing is not None else None,
        )
        if unique_issues:
            return _RowOutcome(
                "failed",
                errors=tuple(
                    self._validation_error(job, row, issue, reverse) for issue in unique_issues
                ),
            )

        now = datetime.now(UTC)
        try:
            with self.session.begin_nested():
                search_vector = _search_vector_expression(
                    property_map(type_index.config_json),
                    shared_types,
                    title_for(type_index.config_json, validated, primary_key),
                    primary_key,
                    validated,
                )
                if existing is not None:
                    before = self._object_snapshot(existing)
                    existing.data = copy.deepcopy(validated)
                    existing.title = title_for(type_index.config_json, validated, primary_key)
                    existing.search_vector = search_vector
                    existing.revision += 1
                    existing.updated_at = now
                    record = existing
                    outcome: Literal["created", "updated"] = "updated"
                else:
                    before = None
                    record = ObjectRecord(
                        tenant_id=project.tenant_id,
                        project_id=project.id,
                        object_type=type_index.api_name,
                        primary_key=primary_key,
                        title=title_for(type_index.config_json, validated, primary_key),
                        data=copy.deepcopy(validated),
                        revision=1,
                        created_at=now,
                        updated_at=now,
                        search_vector=search_vector,
                    )
                    self.session.add(record)
                    outcome = "created"
                self.session.flush()
                after = self._object_snapshot(record)
                self._audit_imported(job, principal, record, before, after, row, mode)
                self._outbox_imported(job, record, after, row, mode)
        except IntegrityError:
            return _RowOutcome(
                "failed",
                errors=(
                    _row_error(
                        job,
                        row,
                        code="OBJECT_WRITE_CONFLICT",
                        message="object could not be written because a unique value is already in use",
                        column=reverse.get(primary_key_name),
                        property_name=primary_key_name,
                        raw_value=primary_key,
                    ),
                ),
            )

        return _RowOutcome(outcome, object_id=record.id)

    def _unique_issues(
        self,
        project: Project,
        type_index: ObjectTypeIndex,
        data: dict[str, Any],
        *,
        exclude_id: uuid.UUID | None,
    ) -> list[ObjectValidationIssue]:
        issues: list[ObjectValidationIssue] = []
        for name, property_config in property_map(type_index.config_json).items():
            if not property_config.get("unique"):
                continue
            value = data.get(name)
            if value is None:
                continue
            statement = select(ObjectRecord.id).where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == type_index.api_name,
                ObjectRecord.deleted_at.is_(None),
                ObjectRecord.data[name].astext == _as_text(value),
            )
            if exclude_id is not None:
                statement = statement.where(ObjectRecord.id != exclude_id)
            if self.session.scalar(statement.limit(1)) is not None:
                issues.append(
                    ObjectValidationIssue(
                        path=f"data.{name}",
                        code="DUPLICATE_VALUE",
                        message=f"value already exists for unique property: {name}",
                    )
                )
        return issues

    def _validation_error(
        self,
        job: ImportJob,
        row: CsvRow,
        issue: ObjectValidationIssue,
        reverse: dict[str, str],
    ) -> ImportJobError:
        property_name = _issue_property(issue.path)
        column = reverse.get(property_name) if property_name is not None else None
        raw_value = row.values.get(column) if column is not None else None
        return _row_error(
            job,
            row,
            code=issue.code,
            message=issue.message,
            column=column,
            property_name=property_name,
            raw_value=raw_value,
        )

    # ------------------------------------------------------------------
    # Relationship materialization
    # ------------------------------------------------------------------

    def _materialize_links(
        self,
        job: ImportJob,
        project: Project,
        version: OntologyVersion,
        object_ids: list[uuid.UUID],
        stats: _ImportStats,
    ) -> None:
        self._materialize_links_for_ids(project, version, job.object_type, object_ids, stats)

    def _materialize_links_for_ids(
        self,
        project: Project,
        version: OntologyVersion,
        object_type: str,
        object_ids: list[uuid.UUID],
        stats: _ImportStats,
    ) -> None:
        if not object_ids:
            return
        link_types = self.session.scalars(
            select(LinkTypeIndex).where(LinkTypeIndex.version_id == version.id)
        )
        for link_type in link_types:
            foreign_key = link_type.config_json.get("foreignKey")
            if not isinstance(foreign_key, dict):
                continue
            from_property = foreign_key.get("fromProperty")
            to_property = foreign_key.get("toProperty")
            if not isinstance(from_property, str) or not isinstance(to_property, str):
                continue
            if link_type.from_type == object_type:
                side = "from"
            elif link_type.to_type == object_type:
                side = "to"
            else:
                continue

            for chunk in _chunks(object_ids, 500):
                if side == "from":
                    stats.links_deleted += self._delete_links(
                        project,
                        link_type.api_name,
                        ObjectLink.from_object_id,
                        chunk,
                    )
                else:
                    stats.links_deleted += self._delete_links(
                        project,
                        link_type.api_name,
                        ObjectLink.to_object_id,
                        chunk,
                    )
                self.session.flush()

                records = self.session.scalars(
                    select(ObjectRecord).where(
                        ObjectRecord.project_id == project.id,
                        ObjectRecord.id.in_(chunk),
                        ObjectRecord.deleted_at.is_(None),
                    )
                )
                for record in records:
                    if side == "from":
                        value = record.data.get(from_property)
                        if value is None or isinstance(value, (dict, list)):
                            continue
                        targets = self.session.scalars(
                            select(ObjectRecord).where(
                                ObjectRecord.project_id == project.id,
                                ObjectRecord.object_type == link_type.to_type,
                                ObjectRecord.deleted_at.is_(None),
                                ObjectRecord.data[to_property].astext == _as_text(value),
                            )
                        )
                        for target in targets:
                            self._create_link(
                                project,
                                link_type,
                                record,
                                target,
                                stats,
                            )
                    else:
                        value = record.data.get(to_property)
                        if value is None or isinstance(value, (dict, list)):
                            continue
                        sources = self.session.scalars(
                            select(ObjectRecord).where(
                                ObjectRecord.project_id == project.id,
                                ObjectRecord.object_type == link_type.from_type,
                                ObjectRecord.deleted_at.is_(None),
                                ObjectRecord.data[from_property].astext == _as_text(value),
                            )
                        )
                        for source in sources:
                            self._create_link(
                                project,
                                link_type,
                                source,
                                record,
                                stats,
                            )

    def _delete_links(
        self,
        project: Project,
        link_type: str,
        anchor_column: Any,
        object_ids: list[uuid.UUID],
    ) -> int:
        count = self.session.scalar(
            select(func.count())
            .select_from(ObjectLink)
            .where(
                ObjectLink.project_id == project.id,
                ObjectLink.link_type == link_type,
                anchor_column.in_(object_ids),
            )
        )
        self.session.execute(
            delete(ObjectLink).where(
                ObjectLink.project_id == project.id,
                ObjectLink.link_type == link_type,
                anchor_column.in_(object_ids),
            )
        )
        return int(count or 0)

    def _create_link(
        self,
        project: Project,
        link_type: LinkTypeIndex,
        from_object: ObjectRecord,
        to_object: ObjectRecord,
        stats: _ImportStats,
    ) -> None:
        filters = [
            ObjectLink.project_id == project.id,
            ObjectLink.link_type == link_type.api_name,
            ObjectLink.from_object_id == from_object.id,
            ObjectLink.to_object_id == to_object.id,
        ]
        if self.session.scalar(select(ObjectLink.id).where(*filters).limit(1)) is not None:
            return
        if link_type.cardinality == "one_to_one":
            conflict = self.session.scalar(
                select(ObjectLink.id)
                .where(
                    ObjectLink.project_id == project.id,
                    ObjectLink.link_type == link_type.api_name,
                    or_(
                        ObjectLink.from_object_id == from_object.id,
                        ObjectLink.to_object_id == to_object.id,
                    ),
                )
                .limit(1)
            )
            if conflict is not None:
                stats.links_skipped += 1
                return
        try:
            with self.session.begin_nested():
                self.session.add(
                    ObjectLink(
                        tenant_id=project.tenant_id,
                        project_id=project.id,
                        link_type=link_type.api_name,
                        from_object_id=from_object.id,
                        to_object_id=to_object.id,
                    )
                )
                self.session.flush()
            stats.links_created += 1
        except IntegrityError:
            stats.links_skipped += 1

    # ------------------------------------------------------------------
    # Job lifecycle
    # ------------------------------------------------------------------

    def _finish_job(self, job: ImportJob, status: str, stats: _ImportStats) -> None:
        project = self._project_for_job(job)
        principal = self._principal_for_job(job)
        now = datetime.now(UTC)
        job.status = status
        job.stats = stats.to_dict()
        job.finished_at = now
        job.updated_at = now
        # The retention clock starts when the job finishes; the upload itself
        # may sit queued for a while before a worker picks it up.
        job.expires_at = now + timedelta(days=get_settings().import_retention_days)
        self._audit_job(
            project,
            principal,
            job,
            event_type="import.completed",
            metadata={"status": status, "stats": stats.to_dict()},
        )
        self.session.add(
            OutboxEvent(
                tenant_id=job.tenant_id,
                project_id=job.project_id,
                topic="import.completed",
                payload={
                    "importId": str(job.id),
                    "objectType": job.object_type,
                    "status": status,
                    "stats": stats.to_dict(),
                },
                idempotency_key=f"import:{job.id}:completed",
            )
        )
        self.session.commit()

    def _mark_failed(self, import_id: uuid.UUID, stats: _ImportStats, exc: Exception) -> None:
        job = self.session.get(ImportJob, import_id)
        if job is None or job.status in TERMINAL_STATUSES:
            return
        now = datetime.now(UTC)
        job.status = "failed"
        job.stats = stats.to_dict()
        job.error = f"{type(exc).__name__}: {exc}"[:2048]
        job.finished_at = now
        job.updated_at = now
        job.expires_at = now + timedelta(days=get_settings().import_retention_days)
        # A deleted project/cascade removes the import row; keep the attempt
        # robust even if only the audit context is missing.
        project = self.session.get(Project, job.project_id)
        if project is not None:
            self._audit_job(
                project,
                self._principal_for_job(job),
                job,
                event_type="import.completed",
                metadata={"status": "failed", "stats": stats.to_dict(), "error": job.error},
            )
        try:
            self.session.commit()
        except Exception:
            logger.exception("import.failed_status_write_failed import_id=%s", import_id)

    def _set_progress(self, job: ImportJob, stats: _ImportStats) -> None:
        job.stats = stats.to_dict()
        job.updated_at = datetime.now(UTC)

    def _is_cancel_requested(self, import_id: uuid.UUID) -> bool:
        return (
            self.session.scalar(
                select(ImportJob.cancel_requested_at).where(ImportJob.id == import_id)
            )
            is not None
        )

    # ------------------------------------------------------------------
    # Audit, outbox, and shared helpers
    # ------------------------------------------------------------------

    def _audit_imported(
        self,
        job: ImportJob,
        principal: Principal,
        record: ObjectRecord,
        before: dict[str, Any] | None,
        after: dict[str, Any],
        row: CsvRow,
        mode: str,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=job.tenant_id,
                project_id=job.project_id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                grant_id=principal.grant_id,
                event_type="object.imported",
                resource_type="object",
                resource_id=str(record.id),
                before=before,
                after=after,
                event_metadata={
                    "importJobId": str(job.id),
                    "rowNumber": row.row_number,
                    "lineNumber": row.line_number,
                    "mode": mode,
                    "objectType": job.object_type,
                    "primaryKey": record.primary_key,
                },
            )
        )

    def _outbox_imported(
        self,
        job: ImportJob,
        record: ObjectRecord,
        after: dict[str, Any],
        row: CsvRow,
        mode: str,
    ) -> None:
        self.session.add(
            OutboxEvent(
                tenant_id=job.tenant_id,
                project_id=job.project_id,
                topic="object.imported",
                payload={
                    "action": f"system:import:{job.object_type}",
                    "object": after,
                    "importId": str(job.id),
                    "rowNumber": row.row_number,
                    "mode": mode,
                },
                idempotency_key=f"import:{job.id}:{row.row_number}",
            )
        )

    def _audit_job(
        self,
        project: Project,
        principal: Principal,
        job: ImportJob,
        *,
        event_type: str,
        metadata: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                grant_id=principal.grant_id,
                event_type=event_type,
                resource_type="import_job",
                resource_id=str(job.id),
                event_metadata=metadata,
            )
        )

    def _object_snapshot(self, record: ObjectRecord) -> dict[str, Any]:
        return {
            "id": str(record.id),
            "objectType": record.object_type,
            "primaryKey": record.primary_key,
            "title": record.title,
            "data": copy.deepcopy(record.data),
            "revision": record.revision,
            "deletedAt": _isoformat(record.deleted_at),
        }

    def _parse_content(
        self,
        content: bytes,
        mapping: dict[str, str] | None,
        type_index: ObjectTypeIndex,
    ) -> CsvDocument:
        settings = get_settings()
        if len(content) > settings.import_max_bytes:
            raise ImportTooLarge(
                f"CSV file is larger than the {settings.import_max_bytes} byte limit"
            )
        try:
            document = parse_csv(content, max_rows=settings.import_max_rows)
        except CsvImportError as exc:
            error_class = ImportTooLarge if exc.code == "TOO_MANY_ROWS" else ImportInvalidFile
            raise error_class(
                exc.message,
                details=[
                    {
                        "code": exc.code,
                        "column": exc.column,
                        "rowNumber": exc.row_number,
                    }
                ],
            ) from exc
        if not document.rows:
            raise ImportInvalidFile(
                "CSV file has no data rows",
                details=[{"code": "NO_DATA_ROWS"}],
            )
        return document

    def _resolve_mapping(
        self,
        mapping: dict[str, str] | None,
        columns: tuple[str, ...],
        config: dict[str, Any],
    ) -> dict[str, str]:
        resolved = mapping or suggest_mapping(columns, config)
        issues = validate_mapping(resolved, columns, config)
        if issues:
            raise ImportMappingInvalid(issues)
        return {str(key): str(value) for key, value in resolved.items()}

    def _preview_row(
        self,
        row: CsvRow,
        mapping: dict[str, str],
        reverse: dict[str, str],
        type_index: ObjectTypeIndex,
        shared_types: dict[str, dict[str, Any]],
        quality_rules: Sequence[dict[str, Any]] = (),
    ) -> ImportPreviewRow:
        issues: list[dict[str, Any]] = []
        data, cell_issues = map_row(row, mapping, type_index.config_json, shared_types)
        for cell_issue in cell_issues:
            issues.append(self._preview_issue(cell_issue))
        validated, validation_issues = build_object_data(
            type_index.config_json,
            shared_types,
            data,
            allow_form_hidden=True,
            quality_rules=quality_rules,
        )
        for validation_issue in validation_issues:
            property_name = _issue_property(validation_issue.path)
            issues.append(
                {
                    "code": validation_issue.code,
                    "message": validation_issue.message,
                    "column": reverse.get(property_name) if property_name else None,
                    "property": property_name,
                }
            )
        return ImportPreviewRow(
            row_number=row.row_number,
            line_number=row.line_number,
            values=validated if not issues else data,
            issues=tuple(issues),
        )

    @staticmethod
    def _preview_issue(issue: CellIssue) -> dict[str, Any]:
        return {
            "code": issue.code,
            "message": issue.message,
            "column": issue.column,
            "property": issue.property_name,
        }

    def _job_view(self, job: ImportJob, *, error_limit: int) -> ImportJobView:
        error_count = self.session.scalar(
            select(func.count())
            .select_from(ImportJobError)
            .where(ImportJobError.import_job_id == job.id)
        )
        errors = tuple(
            ImportErrorView.from_record(error)
            for error in self.session.scalars(
                select(ImportJobError)
                .where(ImportJobError.import_job_id == job.id)
                .order_by(ImportJobError.row_number, ImportJobError.id)
                .limit(error_limit)
            )
        )
        return ImportJobView.from_record(job, errors=errors, error_count=int(error_count or 0))

    def _job(self, project: Project, import_id: uuid.UUID) -> ImportJob:
        job = self.session.scalar(
            select(ImportJob).where(
                ImportJob.id == import_id,
                ImportJob.project_id == project.id,
                ImportJob.tenant_id == project.tenant_id,
            )
        )
        if job is None:
            raise ImportNotFound(import_id)
        return job

    def _project_for_job(self, job: ImportJob) -> Project:
        project = self.session.get(Project, job.project_id)
        if project is None:
            raise ProjectNotFound(job.project_id)
        return project

    def _principal_for_job(self, job: ImportJob) -> Principal:
        try:
            actor_type = ActorType(job.requested_by_actor_type or ActorType.SYSTEM.value)
        except ValueError:
            actor_type = ActorType.SYSTEM
        return Principal(
            subject=job.requested_by_subject or "import-worker",
            actor_type=actor_type,
            roles=frozenset(),
            tenant_id=job.tenant_id,
            actor_id=job.requested_by_actor_id,
        )

    def _published_version(self, project: Project) -> OntologyVersion:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            raise OntologyNotPublished(project.id)
        return version

    def _object_type_index(self, version: OntologyVersion, object_type: str) -> ObjectTypeIndex:
        index = self.session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name == object_type,
            )
        )
        if index is None:
            raise ObjectTypeNotFound(object_type)
        return index

    def _project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool = False,
    ) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        if lock:
            statement = statement.with_for_update()
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active_project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        project = self._project(project_id, principal)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ProjectArchived(project_id)
        return project

    @staticmethod
    def _require_builder(principal: Principal) -> None:
        require_role_or_grant_scope(principal, BUILDER_ROLES, GrantScope.DATA_IMPORT)

    @staticmethod
    def _validate_page(limit: int, offset: int) -> None:
        if limit < 1 or limit > 200:
            raise ImportServiceError("limit must be between 1 and 200")
        if offset < 0:
            raise ImportServiceError("offset must be zero or greater")

    @staticmethod
    def _safe_filename(filename: str) -> str:
        name = PurePath(filename or "import.csv").name
        if not name.casefold().endswith(".csv"):
            raise ImportInvalidFile("only .csv files can be imported")
        if len(name) > 255:
            raise ImportInvalidFile("file name is too long")
        return name


def _issue_property(path: str) -> str | None:
    if not path.startswith("data."):
        return None
    remainder = path[len("data.") :]
    for separator in (".", "["):
        remainder = remainder.split(separator, 1)[0]
    return remainder or None


def _chunks(values: list[uuid.UUID], size: int) -> list[list[uuid.UUID]]:
    return [values[index : index + size] for index in range(0, len(values), size)]


def _csv_safe(value: str | None) -> str:
    if value is None:
        return ""
    if value.startswith(("=", "+", "-", "@")):
        return f"'{value}"
    return value


def materialize_links_job(payload: dict[str, Any]) -> None:
    """Worker handler for a manual relationship rebuild."""

    import uuid as _uuid

    from odp_db.session import SessionLocal

    project_id = _uuid.UUID(str(payload["projectId"]))
    object_type = str(payload["objectType"])
    with SessionLocal() as session:
        project = session.get(Project, project_id)
        if project is None:
            return
        principal = Principal(
            subject="import-worker",
            actor_type=ActorType.SYSTEM,
            roles=frozenset(BUILDER_ROLES),
            tenant_id=project.tenant_id,
        )
        ImportService(session).materialize_links_for_type(project_id, object_type, principal)


def run_import_job(payload: dict[str, Any]) -> None:
    """Worker handler for ``import_csv`` queue entries."""

    from odp_db.session import SessionLocal

    import_id = uuid.UUID(str(payload["importJobId"]))
    with SessionLocal() as session:
        ImportService(session).run_import(import_id)


def purge_expired_job(payload: dict[str, Any]) -> None:
    """Worker handler for the daily ``purge_expired`` sweep.

    Only import files exist at this milestone; API keys and support grants are
    added later and will extend the same handler.
    """

    from odp_db.session import SessionLocal

    limit = int(payload.get("limit", 500))
    with SessionLocal() as session:
        ImportService(session).purge_expired_files(limit=limit)
