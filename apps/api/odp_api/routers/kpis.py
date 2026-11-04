"""Project KPI catalog endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import KpiServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import KpiListResponse, KpiValueResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["kpis"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/kpis",
    response_model=KpiListResponse,
)
def list_kpis_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: KpiServiceDep,
) -> KpiListResponse:
    values = service.list_kpis(project_id, principal)
    return KpiListResponse(kpis=[KpiValueResponse(**value.to_dict()) for value in values])


@router.get(
    "/projects/{project_id}/kpis/{api_name}",
    response_model=KpiValueResponse,
)
def get_kpi_endpoint(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: KpiServiceDep,
) -> KpiValueResponse:
    value = service.get_kpi(project_id, api_name, principal)
    return KpiValueResponse(**value.to_dict())
