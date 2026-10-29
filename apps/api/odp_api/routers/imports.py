"""CSV import preview, job lifecycle, cancellation, and error downloads."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, File, Form, Query, Response, UploadFile, status

from odp_api.dependencies import ImportServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES, ApiError
from odp_api.schemas import (
    ImportErrorResponse,
    ImportJobListResponse,
    ImportJobResponse,
    ImportPreviewIssue,
    ImportPreviewResponse,
    ImportPreviewRowResponse,
)
from odp_core.settings import get_settings
from odp_db.import_service import ImportJobView, ImportPreview

router = APIRouter(
    prefix="/api/v1",
    tags=["imports"],
    responses=ERROR_RESPONSES,
)


@router.post(
    "/projects/{project_id}/imports/preview",
    response_model=ImportPreviewResponse,
)
def preview_import_endpoint(
    project_id: UUID,
    file: Annotated[UploadFile, File()],
    object_type: Annotated[str, Form(alias="objectType")],
    principal: PrincipalDep,
    service: ImportServiceDep,
    mapping: Annotated[str | None, Form()] = None,
) -> ImportPreviewResponse:
    content = _read_upload(file)
    preview = service.preview_import(
        project_id,
        object_type,
        file.filename or "import.csv",
        content,
        _parse_mapping(mapping),
        principal,
    )
    return _preview_response(preview)


@router.post(
    "/projects/{project_id}/imports",
    response_model=ImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_import_endpoint(
    project_id: UUID,
    file: Annotated[UploadFile, File()],
    object_type: Annotated[str, Form(alias="objectType")],
    principal: PrincipalDep,
    service: ImportServiceDep,
    mapping: Annotated[str | None, Form()] = None,
    mode: Annotated[Literal["insert", "upsert"], Form()] = "insert",
    materialize_links: Annotated[bool, Form(alias="materializeLinks")] = False,
) -> ImportJobResponse:
    content = _read_upload(file)
    job = service.create_import(
        project_id,
        object_type,
        file.filename or "import.csv",
        content,
        _parse_mapping(mapping),
        mode,
        materialize_links,
        principal,
    )
    return _job_response(job)


@router.get(
    "/projects/{project_id}/imports",
    response_model=ImportJobListResponse,
)
def list_imports_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: ImportServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[str | None, Query(alias="status", max_length=24)] = None,
) -> ImportJobListResponse:
    page = service.list_imports(
        project_id,
        principal,
        limit=limit,
        offset=offset,
        status=status_filter,
    )
    return ImportJobListResponse(
        items=[_job_response(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/imports/{import_id}",
    response_model=ImportJobResponse,
)
def get_import_endpoint(
    project_id: UUID,
    import_id: UUID,
    principal: PrincipalDep,
    service: ImportServiceDep,
) -> ImportJobResponse:
    return _job_response(service.get_import(project_id, import_id, principal))


@router.post(
    "/projects/{project_id}/imports/{import_id}/cancel",
    response_model=ImportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def cancel_import_endpoint(
    project_id: UUID,
    import_id: UUID,
    principal: PrincipalDep,
    service: ImportServiceDep,
) -> ImportJobResponse:
    return _job_response(service.cancel_import(project_id, import_id, principal))


@router.get(
    "/projects/{project_id}/imports/{import_id}/errors.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "Row-level import errors"}},
)
def download_import_errors_endpoint(
    project_id: UUID,
    import_id: UUID,
    principal: PrincipalDep,
    service: ImportServiceDep,
) -> Response:
    content = service.error_report_csv(project_id, import_id, principal)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="import-{import_id}-errors.csv"',
        },
    )


def _read_upload(file: UploadFile) -> bytes:
    limit = get_settings().import_max_bytes
    file.file.seek(0)
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise ApiError(
            "IMPORT_TOO_LARGE",
            f"CSV file is larger than the {limit} byte limit",
            status_code=413,
        )
    return content


def _parse_mapping(value: str | None) -> dict[str, str] | None:
    if value is None or not value.strip():
        return None
    try:
        payload: Any = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ApiError(
            "IMPORT_MAPPING_INVALID",
            "mapping must be a JSON object of column to property names",
            status_code=422,
            details=[{"path": "mapping", "message": str(exc)}],
        ) from exc
    if not isinstance(payload, dict):
        raise ApiError(
            "IMPORT_MAPPING_INVALID",
            "mapping must be a JSON object of column to property names",
            status_code=422,
        )
    mapping: dict[str, str] = {}
    for column, property_name in payload.items():
        if not isinstance(column, str) or not isinstance(property_name, str):
            raise ApiError(
                "IMPORT_MAPPING_INVALID",
                "mapping keys and values must be strings",
                status_code=422,
            )
        mapping[column] = property_name
    return mapping


def _preview_response(preview: ImportPreview) -> ImportPreviewResponse:
    return ImportPreviewResponse(
        columns=list(preview.columns),
        total_rows=preview.total_rows,
        mapping=dict(preview.mapping),
        suggested_mapping=dict(preview.suggested_mapping),
        rows=[
            ImportPreviewRowResponse(
                row_number=row.row_number,
                line_number=row.line_number,
                values=row.values,
                issues=[
                    ImportPreviewIssue(
                        code=str(issue.get("code", "")),
                        message=str(issue.get("message", "")),
                        column=_optional_str(issue.get("column")),
                        property=_optional_str(issue.get("property")),
                    )
                    for issue in row.issues
                ],
            )
            for row in preview.rows
        ],
    )


def _job_response(job: ImportJobView) -> ImportJobResponse:
    errors = [
        ImportErrorResponse(
            id=error.id,
            row_number=error.row_number,
            line_number=error.line_number,
            column=error.column_name,
            property=error.property_name,
            code=error.code,
            message=error.message,
            raw_value=error.raw_value,
            created_at=error.created_at,
        )
        for error in job.errors
    ]
    return ImportJobResponse(
        id=job.id,
        project_id=job.project_id,
        object_type=job.object_type,
        status=job.status,
        mode=job.mode,
        filename=job.filename,
        file_size=job.file_size,
        row_count=job.row_count,
        mapping=job.mapping,
        options=job.options,
        stats=job.stats,
        error=job.error,
        requested_by=job.requested_by_subject,
        cancel_requested_at=job.cancel_requested_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        expires_at=job.expires_at,
        file_purged_at=job.file_purged_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
        errors=errors,
        error_count=job.error_count,
    )


def _optional_str(value: Any) -> str | None:
    return str(value) if value is not None else None
