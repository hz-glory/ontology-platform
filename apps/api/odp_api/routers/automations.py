"""FDE-defined automations from the published ontology (R3-2)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import AutomationServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["automations"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/automations")
def list_automations(
    project_id: UUID,
    principal: PrincipalDep,
    service: AutomationServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_automations(project_id)}


@router.get("/projects/{project_id}/automations/{name}/history")
def automation_history(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: AutomationServiceDep,
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    return {"items": service.history(project_id, name, principal, limit=limit)}


@router.post("/projects/{project_id}/automations/{name}/run")
def run_automation(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: AutomationServiceDep,
) -> dict[str, Any]:
    return service.run_named(project_id, name, principal)


@router.post("/projects/{project_id}/automations/{name}/pause")
def pause_automation(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: AutomationServiceDep,
    until: str | None = Query(None),
    silence: bool = Query(False),
) -> dict[str, Any]:
    return service.pause(project_id, name, principal, until=until, silence=silence)


@router.post("/projects/{project_id}/automations/{name}/resume")
def resume_automation(
    project_id: UUID,
    name: str,
    principal: PrincipalDep,
    service: AutomationServiceDep,
) -> dict[str, Any]:
    return service.resume(project_id, name, principal)
