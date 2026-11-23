"""Cross-type global search endpoint."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, SearchServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import SearchResultResponse

router = APIRouter(
    prefix="/api/v1",
    tags=["search"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/search",
    response_model=SearchResultResponse,
)
def global_search_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: SearchServiceDep,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> SearchResultResponse:
    result = service.search(project_id, principal, q, limit=limit)
    return SearchResultResponse(**result.to_dict())
