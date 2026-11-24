"""Per-tenant audit retention policy, preview, and controlled pruning."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import (
    AuditRetentionServiceDep,
    PrincipalDep,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    AuditRetentionPolicyResponse,
    AuditRetentionPruneRequest,
    AuditRetentionUpdateRequest,
)
from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES
from odp_db.audit_retention_service import AuditRetentionService

router = APIRouter(
    prefix="/api/v1",
    tags=["audit-retention"],
    responses=ERROR_RESPONSES,
)


def _authorize(principal: Principal) -> None:
    require_role(principal, MANAGER_ROLES)


def _response(service: AuditRetentionService, tenant_id: UUID) -> AuditRetentionPolicyResponse:
    policy = service.get_policy(tenant_id)
    return AuditRetentionPolicyResponse(
        tenant_id=policy.tenant_id,
        retention_days=policy.retention_days,
        legal_hold=policy.legal_hold,
        updated_by=policy.updated_by,
        configured=policy.configured,
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


@router.get(
    "/tenants/{tenant_id}/audit-retention",
    response_model=AuditRetentionPolicyResponse,
)
def get_audit_retention(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: AuditRetentionServiceDep,
) -> AuditRetentionPolicyResponse:
    _authorize(principal)
    return _response(service, tenant_id)


@router.put(
    "/tenants/{tenant_id}/audit-retention",
    response_model=AuditRetentionPolicyResponse,
)
def update_audit_retention(
    tenant_id: UUID,
    body: AuditRetentionUpdateRequest,
    principal: PrincipalDep,
    service: AuditRetentionServiceDep,
) -> AuditRetentionPolicyResponse:
    policy = service.upsert_policy(
        tenant_id, body.retention_days, body.legal_hold, principal
    )
    return AuditRetentionPolicyResponse(
        tenant_id=policy.tenant_id,
        retention_days=policy.retention_days,
        legal_hold=policy.legal_hold,
        updated_by=policy.updated_by,
        configured=policy.configured,
        created_at=policy.created_at,
        updated_at=policy.updated_at,
    )


@router.get(
    "/tenants/{tenant_id}/audit-retention/preview",
)
def preview_audit_retention(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: AuditRetentionServiceDep,
) -> dict[str, object]:
    _authorize(principal)
    return service.preview(tenant_id)


@router.post(
    "/tenants/{tenant_id}/audit-retention/prune",
)
def prune_audit_events(
    tenant_id: UUID,
    body: AuditRetentionPruneRequest,
    principal: PrincipalDep,
    service: AuditRetentionServiceDep,
) -> dict[str, object]:
    return service.prune(tenant_id, principal, dry_run=body.dry_run)
