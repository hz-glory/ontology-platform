"""Read-only what-if previews across a filtered object set (R3-3)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, ScenarioServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.scenario_schemas import ScenarioPreviewRequest, ScenarioPreviewResponse
from odp_db.object_service import ObjectFilter

router = APIRouter(
    prefix="/api/v1",
    tags=["scenarios"],
    responses=ERROR_RESPONSES,
)


@router.post(
    "/projects/{project_id}/scenarios/preview",
    response_model=ScenarioPreviewResponse,
)
def preview_scenario(
    project_id: UUID,
    body: ScenarioPreviewRequest,
    principal: PrincipalDep,
    service: ScenarioServiceDep,
) -> ScenarioPreviewResponse:
    result = service.preview(
        project_id,
        principal,
        object_type=body.object_type,
        action_type=body.action_type,
        parameters=body.parameters,
        filters=tuple(ObjectFilter.parse(item) for item in body.filters),
        limit=body.limit,
    )
    return ScenarioPreviewResponse(**result)
