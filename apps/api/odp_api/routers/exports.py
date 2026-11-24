"""Project and tenant export jobs: create, poll status, download artifact."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from sqlalchemy import select

from odp_api.dependencies import (
    ExportServiceDep,
    PrincipalDep,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import ExportJobListResponse, ExportJobResponse
from odp_core.auth import Principal
from odp_db.export_service import ExportNotFound, ExportService
from odp_db.models import ExportJob, Project
from odp_db.ontology_service import ProjectNotFound

router = APIRouter(
    prefix="/api/v1",
    tags=["exports"],
    responses=ERROR_RESPONSES,
)


def _response(job: ExportJob) -> ExportJobResponse:
    return ExportJobResponse(
        id=job.id,
        tenant_id=job.tenant_id,
        project_id=job.project_id,
        scope=job.scope,
        status=job.status,
        requested_by=job.requested_by,
        artifact_name=job.artifact_name,
        stats=dict(job.stats_json or {}),
        error=job.error,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _project_tenant_id(
    service: ExportService, project_id: UUID, principal: Principal
) -> UUID:
    """Resolve the project's tenant without leaking cross-tenant existence."""

    project = service.session.scalar(select(Project).where(Project.id == project_id))
    if project is None:
        raise ProjectNotFound(project_id)
    if principal.tenant_id is not None and project.tenant_id != principal.tenant_id:
        raise ProjectNotFound(project_id)
    return project.tenant_id


def _project_job(
    service: ExportService, project_id: UUID, export_id: UUID, principal: Principal
) -> ExportJob:
    job = service.get_export(
        _project_tenant_id(service, project_id, principal), export_id, principal
    )
    if job.project_id != project_id:
        raise ExportNotFound(export_id)
    return job


@router.post(
    "/projects/{project_id}/export",
    response_model=ExportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_project_export(
    project_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> ExportJobResponse:
    return _response(service.create_project_export(project_id, principal))


@router.get(
    "/projects/{project_id}/exports/{export_id}",
    response_model=ExportJobResponse,
)
def get_project_export(
    project_id: UUID,
    export_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> ExportJobResponse:
    return _response(_project_job(service, project_id, export_id, principal))


@router.get(
    "/projects/{project_id}/exports/{export_id}/download",
)
def download_project_export(
    project_id: UUID,
    export_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> FileResponse:
    job = _project_job(service, project_id, export_id, principal)
    return FileResponse(
        service.artifact_path(job),
        media_type="application/zip",
        filename=job.artifact_name or "export.zip",
    )


@router.post(
    "/tenants/{tenant_id}/export",
    response_model=ExportJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def create_tenant_export(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> ExportJobResponse:
    return _response(service.create_tenant_export(tenant_id, principal))


@router.get(
    "/tenants/{tenant_id}/exports",
    response_model=ExportJobListResponse,
)
def list_tenant_exports(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> ExportJobListResponse:
    return ExportJobListResponse(
        items=[_response(job) for job in service.list_exports(tenant_id, principal)]
    )


@router.get(
    "/tenants/{tenant_id}/exports/{export_id}",
    response_model=ExportJobResponse,
)
def get_tenant_export(
    tenant_id: UUID,
    export_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> ExportJobResponse:
    return _response(service.get_export(tenant_id, export_id, principal))


@router.get(
    "/tenants/{tenant_id}/exports/{export_id}/download",
)
def download_tenant_export(
    tenant_id: UUID,
    export_id: UUID,
    principal: PrincipalDep,
    service: ExportServiceDep,
) -> FileResponse:
    job = service.get_export(tenant_id, export_id, principal)
    return FileResponse(
        service.artifact_path(job),
        media_type="application/zip",
        filename=job.artifact_name or "export.zip",
    )
