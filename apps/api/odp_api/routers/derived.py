"""Refresh endpoint for materialized derived properties (R1 v2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import DerivedMaterializationServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology"],
    responses=ERROR_RESPONSES,
)


@router.post("/projects/{project_id}/ontology/derived/refresh")
def refresh_derived(
    project_id: UUID,
    principal: PrincipalDep,
    service: DerivedMaterializationServiceDep,
    object_type: str = Query(min_length=1, alias="objectType"),
    primary_key: str = Query(min_length=1, alias="primaryKey"),
) -> dict[str, object]:
    return service.refresh_object(project_id, object_type, primary_key, principal)
