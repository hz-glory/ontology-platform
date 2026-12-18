"""FDE-side AI-assisted ontology drafting (stage D1)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header
from pydantic import BaseModel, Field

from odp_api.dependencies import OntologyAssistServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology-assist"],
    responses=ERROR_RESPONSES,
)


class SuggestRequest(BaseModel):
    ddl: str | None = Field(default=None, max_length=200_000)
    tables: list[dict[str, Any]] | None = None
    queryHistory: list[str] = Field(default_factory=list, max_length=200)
    mappingHints: list[dict[str, Any]] = Field(default_factory=list, max_length=200)


class ApplyRequest(BaseModel):
    pack: dict[str, Any]
    expectedRevision: int = Field(ge=1, alias="expectedRevision")
    note: str | None = None

    model_config = {"populate_by_name": True}


@router.post("/projects/{project_id}/ontology/assist/suggest")
def suggest(
    project_id: UUID,
    body: SuggestRequest,
    principal: PrincipalDep,
    service: OntologyAssistServiceDep,
) -> dict[str, Any]:
    return service.suggest(
        project_id,
        principal,
        ddl=body.ddl,
        tables=body.tables,
        query_history=body.queryHistory,
        mapping_hints=body.mappingHints,
    )


@router.post("/projects/{project_id}/ontology/assist/apply")
def apply(
    project_id: UUID,
    body: ApplyRequest,
    principal: PrincipalDep,
    service: OntologyAssistServiceDep,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> dict[str, Any]:
    revision = body.expectedRevision
    if if_match:
        revision = int(if_match.strip().strip('"'))
    return service.apply(
        project_id,
        principal,
        pack=body.pack,
        expected_revision=revision,
        note=body.note,
    )
