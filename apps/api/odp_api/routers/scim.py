"""SCIM 2.0 provisioning and tenant token management endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from odp_api.dependencies import PrincipalDep, SessionDep
from odp_api.schemas import ApiModel
from odp_db.scim_service import ScimService

scim_router = APIRouter(prefix="/scim/v2", tags=["scim"])

manage_router = APIRouter(
    prefix="/api/v1/tenants",
    tags=["tenants"],
)


class CreateScimTokenRequest(ApiModel):
    name: str = Field(min_length=1, max_length=120)


class ScimTokenResponse(ApiModel):
    id: uuid.UUID
    name: str
    prefix: str
    last_used_at: str | None = None
    revoked_at: str | None = None
    created_at: str


class ScimTokenCreatedResponse(ScimTokenResponse):
    token: str


class ScimTokenListResponse(ApiModel):
    items: list[ScimTokenResponse]


def _token_response(view, raw: str | None = None):
    payload = view.to_dict()
    if raw is not None:
        payload["token"] = raw
    return payload


@manage_router.get("/{tenant_id}/scim-tokens", response_model=ScimTokenListResponse)
def list_scim_tokens(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    session: SessionDep,
) -> ScimTokenListResponse:
    return ScimTokenListResponse(
        items=[ScimTokenResponse(**_token_response(view)) for view in ScimService(session).list_tokens(tenant_id, principal)]
    )


@manage_router.post(
    "/{tenant_id}/scim-tokens",
    response_model=ScimTokenCreatedResponse,
    status_code=201,
)
def create_scim_token(
    tenant_id: uuid.UUID,
    body: CreateScimTokenRequest,
    principal: PrincipalDep,
    session: SessionDep,
) -> ScimTokenCreatedResponse:
    view, raw = ScimService(session).create_token(tenant_id, body.name, principal)
    return ScimTokenCreatedResponse(**_token_response(view, raw))


@manage_router.delete("/{tenant_id}/scim-tokens/{token_id}", status_code=204)
def revoke_scim_token(
    tenant_id: uuid.UUID,
    token_id: uuid.UUID,
    principal: PrincipalDep,
    session: SessionDep,
) -> Response:
    ScimService(session).revoke_token(tenant_id, token_id, principal)
    return Response(status_code=204)


def _tenant_from_token(
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
) -> uuid.UUID:
    if authorization is None or not authorization.startswith("Bearer "):
        from odp_db.scim_service import ScimError

        raise ScimError(401, "invalidToken", "SCIM bearer token required")
    return ScimService(session).resolve_token(authorization[len("Bearer ") :].strip())


@scim_router.get("/ServiceProviderConfig")
def service_provider_config() -> JSONResponse:
    return JSONResponse(
        {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
            "documentationUri": "https://example.invalid/scim",
            "patchSupported": True,
            "bulkSupported": False,
            "filterSupported": True,
            "sortSupported": False,
            "authenticationSchemes": [
                {
                    "type": "oauthbearertoken",
                    "name": "OAuth Bearer Token",
                    "description": "Tenant-scoped SCIM bearer token",
                    "primary": True,
                }
            ],
        }
    )


@scim_router.get("/Users")
def list_scim_users(
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID, Depends(_tenant_from_token)],
    filter: Annotated[str | None, Query()] = None,
    startIndex: Annotated[int, Query(ge=1)] = 1,
    count: Annotated[int, Query(ge=1, le=200)] = 50,
) -> JSONResponse:
    user_name = None
    if filter:
        parts = filter.split(" eq ", 1)
        if len(parts) == 2 and parts[0].strip() == "userName":
            user_name = parts[1].strip().strip('"')
    items, total = ScimService(session).list_users(
        tenant_id, user_name=user_name, start_index=startIndex, count=count
    )
    return JSONResponse(
        {
            "schemas": ["urn:ietf:params:scim:api:messages:2.0:ListResponse"],
            "totalResults": total,
            "startIndex": startIndex,
            "itemsPerPage": len(items),
            "Resources": [item.to_dict() for item in items],
        }
    )


@scim_router.post("/Users", status_code=201)
def create_scim_user(
    body: dict[str, object],
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID, Depends(_tenant_from_token)],
) -> JSONResponse:
    view = ScimService(session).upsert_user(tenant_id, body)
    return JSONResponse(view.to_dict(), status_code=201)


@scim_router.get("/Users/{user_id}")
def get_scim_user(
    user_id: uuid.UUID,
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID, Depends(_tenant_from_token)],
) -> JSONResponse:
    return JSONResponse(ScimService(session).get_user(tenant_id, user_id).to_dict())


@scim_router.patch("/Users/{user_id}")
def patch_scim_user(
    user_id: uuid.UUID,
    body: dict[str, object],
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID, Depends(_tenant_from_token)],
) -> JSONResponse:
    operations = body.get("Operations")
    patch: dict[str, object] = {}
    if isinstance(operations, list):
        for operation in operations:
            if not isinstance(operation, dict):
                continue
            value = operation.get("value")
            path = operation.get("path")
            if isinstance(value, dict):
                patch.update(value)
            elif isinstance(path, str) and path in {"active", "displayName", "userType"}:
                patch[path] = value
    else:
        patch = body
    return JSONResponse(ScimService(session).patch_user(tenant_id, user_id, patch).to_dict())


@scim_router.delete("/Users/{user_id}", status_code=204)
def delete_scim_user(
    user_id: uuid.UUID,
    session: SessionDep,
    tenant_id: Annotated[uuid.UUID, Depends(_tenant_from_token)],
) -> Response:
    ScimService(session).deactivate_user(tenant_id, user_id)
    return Response(status_code=204)
