"""Generated typed SDK downloads (R4-3)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from odp_api.dependencies import PrincipalDep, SDKServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["sdk"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/sdk", response_class=PlainTextResponse)
def generate_sdk(
    project_id: UUID,
    principal: PrincipalDep,
    service: SDKServiceDep,
    language: Annotated[str, Query(pattern="^(typescript|python)$")] = "typescript",
) -> PlainTextResponse:
    code = service.generate(project_id, principal, language=language)  # type: ignore[arg-type]
    media_type = "text/typescript" if language == "typescript" else "text/x-python"
    return PlainTextResponse(code, media_type=media_type)
