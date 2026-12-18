"""Tenant data residency configuration endpoints (stage C)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.data_residency_schemas import DataResidencyRequest, DataResidencyResponse
from odp_api.dependencies import DataResidencyServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["data-residency"],
    responses=ERROR_RESPONSES,
)


@router.get("/tenants/{tenant_id}/data-residency", response_model=DataResidencyResponse)
def get_data_residency(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: DataResidencyServiceDep,
) -> DataResidencyResponse:
    return DataResidencyResponse(**service.report(tenant_id, principal))


@router.put("/tenants/{tenant_id}/data-residency", response_model=DataResidencyResponse)
def put_data_residency(
    tenant_id: UUID,
    payload: DataResidencyRequest,
    principal: PrincipalDep,
    service: DataResidencyServiceDep,
) -> DataResidencyResponse:
    return DataResidencyResponse(
        **service.configure(
            tenant_id,
            data_region=payload.data_region,
            override=payload.override,
            principal=principal,
        )
    )
