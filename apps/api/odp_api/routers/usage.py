"""Tenant usage reports and quota administration (stage C)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, UsageServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.usage_schemas import (
    UsageQuotaRequest,
    UsageQuotaResponse,
    UsageReportResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["usage"],
    responses=ERROR_RESPONSES,
)


@router.get("/tenants/{tenant_id}/usage", response_model=UsageReportResponse)
def usage_report(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: UsageServiceDep,
) -> UsageReportResponse:
    return UsageReportResponse(**service.report(tenant_id, principal))


@router.get("/tenants/{tenant_id}/usage-quota", response_model=UsageQuotaResponse)
def get_usage_quota(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: UsageServiceDep,
) -> UsageQuotaResponse:
    return UsageQuotaResponse(**service.get_quota_view(tenant_id, principal))


@router.put("/tenants/{tenant_id}/usage-quota", response_model=UsageQuotaResponse)
def put_usage_quota(
    tenant_id: UUID,
    payload: UsageQuotaRequest,
    principal: PrincipalDep,
    service: UsageServiceDep,
) -> UsageQuotaResponse:
    return UsageQuotaResponse(
        **service.set_quota(
            tenant_id, payload.limits, principal, enforcement=payload.enforcement
        )
    )
