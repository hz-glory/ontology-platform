"""FDE-defined automations from the published ontology (R3-2)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import AutomationServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["automations"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/automations")
def list_automations(
    project_id: UUID,
    service: AutomationServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_automations(project_id)}
