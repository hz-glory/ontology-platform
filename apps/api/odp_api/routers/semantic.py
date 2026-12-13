"""Semantic object search endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import PrincipalDep, SemanticServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import ObjectResponse
from odp_api.semantic_schemas import (
    SemanticHitResponse,
    SemanticMatchedConceptResponse,
    SemanticReindexResponse,
    SemanticSearchRequest,
    SemanticSearchResponse,
    SemanticStatsResponse,
)
from odp_db.object_service import ObjectView

router = APIRouter(
    prefix="/api/v1",
    tags=["semantic-search"],
    responses=ERROR_RESPONSES,
)


def _object_response(view: ObjectView) -> ObjectResponse:
    return ObjectResponse(
        id=view.id,
        object_type=view.object_type,
        primary_key=view.primary_key,
        title=view.title,
        data=view.data,
        revision=view.revision,
        deleted_at=view.deleted_at,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


@router.get(
    "/projects/{project_id}/semantic-index/{object_type}",
    response_model=SemanticStatsResponse,
)
def get_semantic_index_endpoint(
    project_id: UUID,
    object_type: str,
    principal: PrincipalDep,
    service: SemanticServiceDep,
) -> SemanticStatsResponse:
    stats = service.stats(project_id, object_type, principal)
    return SemanticStatsResponse(object_type=object_type, **stats)


@router.post(
    "/projects/{project_id}/semantic-index/{object_type}/reindex",
    response_model=SemanticReindexResponse,
)
def reindex_semantic_index_endpoint(
    project_id: UUID,
    object_type: str,
    principal: PrincipalDep,
    service: SemanticServiceDep,
) -> SemanticReindexResponse:
    report = service.reindex_object_type(project_id, object_type, principal)
    return SemanticReindexResponse(**report.to_dict())


@router.post(
    "/projects/{project_id}/semantic-index/{object_type}/search",
    response_model=SemanticSearchResponse,
)
def semantic_search_endpoint(
    project_id: UUID,
    object_type: str,
    payload: SemanticSearchRequest,
    principal: PrincipalDep,
    service: SemanticServiceDep,
) -> SemanticSearchResponse:
    result = service.search(
        project_id,
        object_type,
        payload.query,
        principal,
        limit=payload.limit,
        min_score=payload.min_score,
        mode=payload.mode,
    )
    return SemanticSearchResponse(
        object_type=result.object_type,
        provider=result.provider,
        model=result.model,
        dimensions=result.dimensions,
        limit=result.limit,
        indexed=result.indexed,
        total=result.total,
        items=[
            SemanticHitResponse(
                score=hit.score,
                object=_object_response(hit.view),
                signals=hit.signals,
            )
            for hit in result.items
        ],
        mode=result.mode,
        matched_concepts=[
            SemanticMatchedConceptResponse(
                api_name=concept.api_name,
                display_name=concept.display_name,
                object_type=concept.object_type,
                matched_terms=list(concept.matched_terms),
                property=concept.property,
            )
            for concept in result.matched_concepts
        ],
    )
