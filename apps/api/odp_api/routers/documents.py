"""Document indexing and retrieval endpoints (N5)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from odp_api.dependencies import DocumentIntelligenceServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["documents"],
    responses=ERROR_RESPONSES,
)


class DocumentSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=10, ge=1, le=50)


@router.post("/projects/{project_id}/attachments/{attachment_id}/index")
def index_attachment(
    project_id: UUID,
    attachment_id: UUID,
    principal: PrincipalDep,
    service: DocumentIntelligenceServiceDep,
) -> dict[str, Any]:
    return service.index_attachment(project_id, attachment_id, principal)


@router.post("/projects/{project_id}/documents/search")
def search_documents(
    project_id: UUID,
    body: DocumentSearchRequest,
    principal: PrincipalDep,
    service: DocumentIntelligenceServiceDep,
) -> dict[str, Any]:
    return service.search(project_id, body.query, principal, limit=body.limit)


@router.get("/projects/{project_id}/documents")
def list_indexed_documents(
    project_id: UUID,
    principal: PrincipalDep,
    service: DocumentIntelligenceServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"items": service.list_indexed(project_id, principal, limit=limit)}
