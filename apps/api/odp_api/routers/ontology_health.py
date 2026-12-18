"""Ontology health and knowledge-gap insights (E3)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import OntologyHealthServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.ontology_health_schemas import (
    OntologyHealthResponse,
    OntologyPageStatResponse,
    OntologySuggestionResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology-health"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/ontology-health",
    response_model=OntologyHealthResponse,
)
def ontology_health(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyHealthServiceDep,
) -> OntologyHealthResponse:
    report = service.report(project_id, principal)
    return OntologyHealthResponse(
        project_id=report["projectId"],
        published_version=report["publishedVersion"],
        summary=report["summary"],
        pages=[OntologyPageStatResponse(**item) for item in report["pages"]],
        suggestions=[OntologySuggestionResponse(**item) for item in report["suggestions"]],
        note=report["note"],
    )
