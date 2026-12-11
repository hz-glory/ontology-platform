"""Generated typed SDK downloads (R4-3)."""

from __future__ import annotations

from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from odp_api.dependencies import PrincipalDep, SDKServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_db.sdk_service import Language

router = APIRouter(
    prefix="/api/v1",
    tags=["sdk"],
    responses=ERROR_RESPONSES,
)

LanguageQuery = Annotated[str, Query(pattern="^(typescript|python)$")]


class SubscriptionRequest(BaseModel):
    version: int = Field(ge=1)
    channel: str = Field(min_length=1, max_length=120)


@router.get("/projects/{project_id}/sdk", response_class=PlainTextResponse)
def generate_sdk(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
    language: LanguageQuery = "typescript",
    version: int | None = Query(None, ge=1),
) -> PlainTextResponse:
    code = service.generate(  # type: ignore[arg-type]
        project_id, principal, language=cast(Language, language), version=version
    )
    media_type = "text/typescript" if language == "typescript" else "text/x-python"
    return PlainTextResponse(code, media_type=media_type)


@router.get("/projects/{project_id}/sdk/package")
def download_sdk_package(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
    language: LanguageQuery = "typescript",
    version: int | None = Query(None, ge=1),
) -> Response:
    filename, archive = service.generate_package(
        project_id, principal, language=cast(Language, language), version=version
    )
    return Response(
        content=archive,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}.zip"'},
    )


@router.get("/projects/{project_id}/sdk/versions")
def sdk_versions(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
) -> dict[str, object]:
    return {"items": service.list_versions(project_id, principal)}


@router.get("/projects/{project_id}/sdk/distribution")
def sdk_distribution(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
    language: LanguageQuery = "typescript",
    version: int | None = Query(None, ge=1),
) -> dict[str, object]:
    return service.distribution_manifest(
        project_id, principal, language=cast(Language, language), version=version
    )


@router.post("/projects/{project_id}/sdk/subscriptions")
def create_sdk_subscription(
    project_id: UUID,
    body: SubscriptionRequest,
    principal: PrincipalDep,
    service: SDKServiceDep,
) -> dict[str, object]:
    return service.create_subscription(
        project_id, principal, version=body.version, channel=body.channel
    )


@router.get("/projects/{project_id}/sdk/subscriptions")
def list_sdk_subscriptions(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
) -> dict[str, object]:
    return {"items": service.list_subscriptions(project_id, principal)}
