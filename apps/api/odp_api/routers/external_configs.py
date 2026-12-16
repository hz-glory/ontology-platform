"""FDE external app/pipeline configs and branch review (D10)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import ExternalConfigServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.external_config_schemas import (
    ExternalConfigListResponse,
    ExternalConfigRequest,
    ExternalConfigResponse,
    ExternalPlanResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["external-configs"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/external-configs",
    response_model=ExternalConfigListResponse,
)
def list_external_configs(
    project_id: UUID,
    principal: PrincipalDep,
    service: ExternalConfigServiceDep,
) -> ExternalConfigListResponse:
    return ExternalConfigListResponse(
        items=[ExternalConfigResponse(**item) for item in service.list_configs(project_id, principal)]
    )


@router.post(
    "/projects/{project_id}/external-configs",
    response_model=ExternalConfigResponse,
)
def upsert_external_config(
    project_id: UUID,
    payload: ExternalConfigRequest,
    principal: PrincipalDep,
    service: ExternalConfigServiceDep,
) -> ExternalConfigResponse:
    return ExternalConfigResponse(
        **service.upsert_config(
            project_id, payload.kind, payload.slug, payload.config, principal
        )
    )


@router.get(
    "/projects/{project_id}/ontology/branches/{branch_id}/external-plan",
    response_model=ExternalPlanResponse,
)
def external_plan(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: ExternalConfigServiceDep,
) -> ExternalPlanResponse:
    return ExternalPlanResponse(**service.branch_plan(project_id, branch_id, principal))


@router.post(
    "/projects/{project_id}/ontology/branches/{branch_id}/external-plan/review",
    response_model=ExternalPlanResponse,
)
def review_external_plan(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: ExternalConfigServiceDep,
) -> ExternalPlanResponse:
    return ExternalPlanResponse(**service.review_branch(project_id, branch_id, principal))
