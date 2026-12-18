"""Tenant custom domain registration and verification (stage C)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, TenantDomainServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.tenant_domain_schemas import (
    DomainVerifyRequest,
    TenantDomainListResponse,
    TenantDomainRequest,
    TenantDomainResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["tenant-domains"],
    responses=ERROR_RESPONSES,
)


@router.get("/tenants/{tenant_id}/domains", response_model=TenantDomainListResponse)
def list_domains(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: TenantDomainServiceDep,
) -> TenantDomainListResponse:
    return TenantDomainListResponse(
        items=[TenantDomainResponse(**item) for item in service.list_domains(tenant_id, principal)]
    )


@router.post("/tenants/{tenant_id}/domains", response_model=TenantDomainResponse)
def add_domain(
    tenant_id: UUID,
    payload: TenantDomainRequest,
    principal: PrincipalDep,
    service: TenantDomainServiceDep,
) -> TenantDomainResponse:
    return TenantDomainResponse(**service.add_domain(tenant_id, payload.domain, principal))


@router.post(
    "/tenants/{tenant_id}/domains/{domain_id}/verify",
    response_model=TenantDomainResponse,
)
def verify_domain(
    tenant_id: UUID,
    domain_id: UUID,
    payload: DomainVerifyRequest,
    principal: PrincipalDep,
    service: TenantDomainServiceDep,
) -> TenantDomainResponse:
    return TenantDomainResponse(
        **service.verify_domain(tenant_id, domain_id, payload.token, principal)
    )
