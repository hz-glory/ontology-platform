"""Ontology overlay plan/apply endpoints (R4-6)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel

from odp_api.dependencies import OverlayServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["overlay"],
    responses=ERROR_RESPONSES,
)


class OverlayRequest(BaseModel):
    overlay: dict[str, Any]


@router.post("/projects/{project_id}/ontology/overlay/plan")
def plan_overlay_endpoint(
    project_id: UUID,
    body: OverlayRequest,
    principal: PrincipalDep,
    service: OverlayServiceDep,
) -> dict[str, Any]:
    return service.plan(project_id, body.overlay, principal)


@router.post("/projects/{project_id}/ontology/overlay/apply")
def apply_overlay_endpoint(
    project_id: UUID,
    body: OverlayRequest,
    principal: PrincipalDep,
    service: OverlayServiceDep,
) -> dict[str, Any]:
    return service.apply(project_id, body.overlay, principal)
