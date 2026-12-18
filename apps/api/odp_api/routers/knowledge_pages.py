"""Governed knowledge pages: retrieval, feedback and draft contribution (E1)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import KnowledgePageServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.knowledge_page_schemas import (
    KnowledgeFeedbackRequest,
    KnowledgeFeedbackResponse,
    KnowledgePageCreateRequest,
    KnowledgePageListResponse,
    KnowledgePageResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["knowledge-pages"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/knowledge-pages",
    response_model=KnowledgePageListResponse,
)
def list_knowledge_pages(
    project_id: UUID,
    principal: PrincipalDep,
    service: KnowledgePageServiceDep,
    query: str | None = None,
    limit: int = 10,
    include_drafts: bool = False,
) -> KnowledgePageListResponse:
    if query:
        items = service.search(project_id, query, principal, limit=limit)
    else:
        items = list(service.list_pages(project_id, principal, include_drafts=include_drafts))[:limit]
    return KnowledgePageListResponse(items=[KnowledgePageResponse(**item) for item in items])


@router.post(
    "/projects/{project_id}/knowledge-pages",
    response_model=KnowledgePageResponse,
)
def create_knowledge_page(
    project_id: UUID,
    payload: KnowledgePageCreateRequest,
    principal: PrincipalDep,
    service: KnowledgePageServiceDep,
) -> KnowledgePageResponse:
    return KnowledgePageResponse(
        **service.create_page(
            project_id,
            api_name=payload.api_name,
            display_name=payload.display_name,
            body=payload.body,
            synonyms=payload.synonyms,
            source=payload.source,
            source_refs=payload.source_refs,
            principal=principal,
        )
    )


@router.post(
    "/projects/{project_id}/knowledge-pages/{api_name}/feedback",
    response_model=KnowledgeFeedbackResponse,
)
def submit_feedback(
    project_id: UUID,
    api_name: str,
    payload: KnowledgeFeedbackRequest,
    principal: PrincipalDep,
    service: KnowledgePageServiceDep,
) -> KnowledgeFeedbackResponse:
    return KnowledgeFeedbackResponse(
        **service.submit_feedback(project_id, api_name, payload.useful, payload.note, principal)
    )


@router.post(
    "/projects/{project_id}/knowledge-pages/{api_name}/certify",
    response_model=KnowledgePageResponse,
)
def certify_knowledge_page(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: KnowledgePageServiceDep,
) -> KnowledgePageResponse:
    return KnowledgePageResponse(**service.certify_page(project_id, api_name, principal))
