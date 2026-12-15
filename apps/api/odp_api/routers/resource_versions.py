"""Fine-grained version history, diff and rollback for FDE config assets (D7)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, ResourceVersionServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.resource_version_schemas import (
    ResourceVersionDiffRequest,
    ResourceVersionDiffResponse,
    ResourceVersionEntryResponse,
    ResourceVersionListResponse,
    ResourceVersionRollbackRequest,
    ResourceVersionRollbackResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["resource-versions"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/resource-versions/{kind}/{api_name}",
    response_model=ResourceVersionListResponse,
)
def list_resource_versions(
    project_id: UUID,
    kind: str,
    api_name: str,
    principal: PrincipalDep,
    service: ResourceVersionServiceDep,
) -> ResourceVersionListResponse:
    return ResourceVersionListResponse(
        items=[
            ResourceVersionEntryResponse(**entry.to_dict())
            for entry in service.list_versions(project_id, kind, api_name, principal)
        ]
    )


@router.post(
    "/projects/{project_id}/resource-versions/{kind}/{api_name}/diff",
    response_model=ResourceVersionDiffResponse,
)
def diff_resource_versions(
    project_id: UUID,
    kind: str,
    api_name: str,
    payload: ResourceVersionDiffRequest,
    principal: PrincipalDep,
    service: ResourceVersionServiceDep,
) -> ResourceVersionDiffResponse:
    result = service.diff_versions(
        project_id,
        kind,
        api_name,
        payload.from_version,
        payload.to_version,
        principal,
    )
    return ResourceVersionDiffResponse(**result)


@router.post(
    "/projects/{project_id}/resource-versions/{kind}/{api_name}/rollback",
    response_model=ResourceVersionRollbackResponse,
)
def rollback_resource_version(
    project_id: UUID,
    kind: str,
    api_name: str,
    payload: ResourceVersionRollbackRequest,
    principal: PrincipalDep,
    service: ResourceVersionServiceDep,
) -> ResourceVersionRollbackResponse:
    result = service.rollback(
        project_id,
        kind,
        api_name,
        payload.version,
        payload.expected_revision,
        principal,
    )
    return ResourceVersionRollbackResponse(**result)
