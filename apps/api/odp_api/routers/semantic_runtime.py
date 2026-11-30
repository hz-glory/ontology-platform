"""Runtime endpoints for ontology interfaces and type groups (N3)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, SemanticRuntimeServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["semantic-runtime"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/interfaces")
def list_interfaces(
    project_id: UUID,
    principal: PrincipalDep,
    service: SemanticRuntimeServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_interfaces(project_id, principal)}


@router.get("/projects/{project_id}/interfaces/{api_name}")
def get_interface(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: SemanticRuntimeServiceDep,
) -> dict[str, Any]:
    return service.get_interface(project_id, api_name, principal)


@router.get("/projects/{project_id}/interfaces/{api_name}/object-types")
def interface_object_types(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: SemanticRuntimeServiceDep,
) -> dict[str, Any]:
    return {"items": service.interface_object_types(project_id, api_name, principal)}


@router.get("/projects/{project_id}/type-groups")
def list_type_groups(
    project_id: UUID,
    principal: PrincipalDep,
    service: SemanticRuntimeServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_type_groups(project_id, principal)}


@router.get("/projects/{project_id}/type-groups/{api_name}")
def get_type_group(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: SemanticRuntimeServiceDep,
) -> dict[str, Any]:
    return service.get_type_group(project_id, api_name, principal)
