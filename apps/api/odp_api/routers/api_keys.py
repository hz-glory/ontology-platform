"""Tenant API key management endpoints (owner/admin, human sessions only)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, status

from odp_api.dependencies import ApiKeyServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES, ApiError
from odp_api.tenant_schemas import (
    ApiKeyCreatedResponse,
    ApiKeyResponse,
    CreateApiKeyRequest,
)
from odp_core.auth import require_role
from odp_core.enums import Role

router = APIRouter(
    prefix="/api/v1",
    tags=["tenants"],
    responses=ERROR_RESPONSES,
)

MANAGER_ROLES = frozenset({Role.OWNER, Role.ADMIN})


def _manage_guard(principal: PrincipalDep, tenant_id: uuid.UUID) -> None:
    """Only human owner/admin members manage keys; API keys never can."""

    if principal.actor_type.value == "api_key":
        raise ApiError(
            "API_KEY_MANAGEMENT_FORBIDDEN",
            "api keys cannot manage api keys; use a human owner or admin session",
            status_code=403,
        )
    # The development principal is not bound to a tenant; the management
    # endpoints stay usable in local/demo mode (owner role, no tenant scope).
    if not principal.is_development and principal.tenant_id != tenant_id:
        raise ApiError(
            "TENANT_NOT_FOUND",
            "tenant not found",
            status_code=404,
        )
    require_role(principal, MANAGER_ROLES)


@router.post(
    "/tenants/{tenant_id}/api-keys",
    response_model=ApiKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses=ERROR_RESPONSES,
)
def create_api_key(
    tenant_id: uuid.UUID,
    body: CreateApiKeyRequest,
    principal: PrincipalDep,
    service: ApiKeyServiceDep,
) -> ApiKeyCreatedResponse:
    _manage_guard(principal, tenant_id)
    key, raw = service.create_key(
        tenant_id=tenant_id,
        principal=principal,
        name=body.name,
        scopes=body.scopes,
        expires_at=body.expires_at,
    )
    service.session.commit()
    return ApiKeyCreatedResponse(
        id=key.id,
        name=key.name,
        key_prefix=key.key_prefix,
        scopes=key.scopes,
        status=key.status,
        expires_at=key.expires_at,
        last_used_at=key.last_used_at,
        created_at=key.created_at,
        key=raw,
    )


@router.get(
    "/tenants/{tenant_id}/api-keys",
    response_model=list[ApiKeyResponse],
    responses=ERROR_RESPONSES,
)
def list_api_keys(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    service: ApiKeyServiceDep,
) -> list[ApiKeyResponse]:
    _manage_guard(principal, tenant_id)
    keys = service.list_keys(tenant_id)
    return [
        ApiKeyResponse(
            id=key.id,
            name=key.name,
            key_prefix=key.key_prefix,
            scopes=key.scopes,
            status=key.status,
            expires_at=key.expires_at,
            last_used_at=key.last_used_at,
            created_at=key.created_at,
        )
        for key in keys
    ]


@router.delete(
    "/tenants/{tenant_id}/api-keys/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=ERROR_RESPONSES,
)
def revoke_api_key(
    tenant_id: uuid.UUID,
    key_id: uuid.UUID,
    principal: PrincipalDep,
    service: ApiKeyServiceDep,
) -> None:
    _manage_guard(principal, tenant_id)
    service.revoke_key(tenant_id=tenant_id, principal=principal, key_id=key_id)
    service.session.commit()
