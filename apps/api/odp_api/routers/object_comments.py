"""Object comments and action-backed inline edit (D6)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import (
    ObjectCommentServiceDep,
    ObjectInlineEditServiceDep,
    PrincipalDep,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.object_comment_schemas import (
    CommentCountRequest,
    CommentCountResponse,
    InlineEditRequest,
    InlineEditResponse,
    ObjectCommentListResponse,
    ObjectCommentRequest,
    ObjectCommentResponse,
)
from odp_api.schemas import ObjectResponse
from odp_db.object_service import ObjectView

router = APIRouter(
    prefix="/api/v1",
    tags=["object-comments"],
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
    "/projects/{project_id}/objects/{object_type}/{primary_key}/comments",
    response_model=ObjectCommentListResponse,
)
def list_comments(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectCommentServiceDep,
) -> ObjectCommentListResponse:
    return ObjectCommentListResponse(
        items=[ObjectCommentResponse(**view.to_dict()) for view in service.list_comments(
            project_id, object_type, primary_key, principal
        )]
    )


@router.post(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/comments",
    response_model=ObjectCommentResponse,
)
def create_comment(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    payload: ObjectCommentRequest,
    principal: PrincipalDep,
    service: ObjectCommentServiceDep,
) -> ObjectCommentResponse:
    view = service.create_comment(
        project_id, object_type, primary_key, payload.body, payload.mentions, principal
    )
    return ObjectCommentResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/objects/{object_type}/comment-counts",
    response_model=CommentCountResponse,
)
def comment_counts(
    project_id: UUID,
    object_type: str,
    payload: CommentCountRequest,
    principal: PrincipalDep,
    service: ObjectCommentServiceDep,
) -> CommentCountResponse:
    return CommentCountResponse(
        counts=service.count_for_objects(project_id, object_type, payload.primary_keys, principal)
    )


@router.post(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/inline-edit",
    response_model=InlineEditResponse,
)
def inline_edit(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    payload: InlineEditRequest,
    principal: PrincipalDep,
    service: ObjectInlineEditServiceDep,
) -> InlineEditResponse:
    result = service.inline_edit(
        project_id,
        object_type,
        primary_key,
        action=payload.action,
        property_name=payload.property,
        value=payload.value,
        idempotency_key=payload.idempotency_key,
        principal=principal,
    )
    return InlineEditResponse(
        action=result["action"],
        execution_id=result["executionId"],
        status=result["status"],
        object=_object_response(result["object"]),
    )
