"""Ossie YAML / RDF-OWL Turtle ontology export and draft import (E2)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Query, Response

from odp_api.dependencies import OntologyExchangeServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.ontology_exchange_schemas import OntologyImportRequest, OntologyImportResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology-exchange"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/ontology/exchange/export")
def export_ontology(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyExchangeServiceDep,
    format: str = Query(default="ossie", pattern="^(ossie|turtle)$"),
) -> Response:
    content = service.export(project_id, format)
    media_type = "text/turtle; charset=utf-8" if format == "turtle" else "text/yaml; charset=utf-8"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="ontology.{format}"'},
    )


@router.post(
    "/projects/{project_id}/ontology/exchange/import",
    response_model=OntologyImportResponse,
)
def import_ontology(
    project_id: UUID,
    payload: OntologyImportRequest,
    principal: PrincipalDep,
    service: OntologyExchangeServiceDep,
) -> OntologyImportResponse:
    return OntologyImportResponse(
        **service.import_content(project_id, payload.format, payload.content, principal)
    )
