"""Development-only routes for resolving the seed Web context."""

from __future__ import annotations

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, SessionDep
from odp_api.errors import ERROR_RESPONSES, ApiError
from odp_api.schemas import DevContextResponse, DevProjectResponse, DevTenantResponse
from odp_db.dev_context import resolve_dev_context

router = APIRouter(
    prefix="/api/v1/dev",
    tags=["development"],
    responses=ERROR_RESPONSES,
)


@router.get("/context/{tenant_slug}/{project_slug}", response_model=DevContextResponse)
def get_dev_context_endpoint(
    tenant_slug: str,
    project_slug: str,
    principal: PrincipalDep,
    session: SessionDep,
) -> DevContextResponse:
    if not principal.is_development:
        raise ApiError(
            "DEV_CONTEXT_UNAVAILABLE",
            "development context is only available with AUTH_MODE=dev",
            status_code=404,
        )

    context = resolve_dev_context(
        session,
        tenant_slug=tenant_slug,
        project_slug=project_slug,
    )
    if context is None:
        raise ApiError(
            "DEV_CONTEXT_NOT_FOUND",
            "development tenant or project not found",
            status_code=404,
            details=[{"tenantSlug": tenant_slug, "projectSlug": project_slug}],
        )

    return DevContextResponse(
        tenant=DevTenantResponse(
            id=context.tenant_id,
            slug=context.tenant_slug,
            name=context.tenant_name,
            timezone=context.tenant_timezone,
            locale=context.tenant_locale,
        ),
        project=DevProjectResponse(
            id=context.project_id,
            slug=context.project_slug,
            name=context.project_name,
        ),
    )
