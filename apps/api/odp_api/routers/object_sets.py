"""Saved object set CRUD and execution endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from odp_api.dependencies import (
    ObjectSetServiceDep,
    PrincipalDep,
    RequiredRevision,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    ObjectResponse,
    ObjectSetCreateRequest,
    ObjectSetListResponse,
    ObjectSetResponse,
    ObjectSetRunResponse,
    ObjectSetUpdateRequest,
)
from odp_db.object_service import ObjectView
from odp_db.object_set_service import ObjectSetView

router = APIRouter(
    prefix="/api/v1",
    tags=["object-sets"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/object-sets",
    response_model=ObjectSetListResponse,
)
def list_object_sets_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
    object_type: Annotated[str | None, Query(alias="objectType")] = None,
) -> ObjectSetListResponse:
    items = service.list_object_sets(
        project_id,
        principal,
        object_type=object_type,
    )
    return ObjectSetListResponse(items=[_object_set_response(item) for item in items])


@router.post(
    "/projects/{project_id}/object-sets",
    response_model=ObjectSetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_object_set_endpoint(
    project_id: UUID,
    body: ObjectSetCreateRequest,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
    response: Response,
) -> ObjectSetResponse:
    view = service.create_object_set(
        project_id,
        api_name=body.api_name,
        display_name=body.display_name,
        description=body.description,
        object_type=body.object_type,
        definition=body.definition.model_dump(by_alias=False),
        principal=principal,
    )
    _set_revision_etag(response, view.revision)
    return _object_set_response(view)


@router.get(
    "/projects/{project_id}/object-sets/{object_set_id}",
    response_model=ObjectSetResponse,
)
def get_object_set_endpoint(
    project_id: UUID,
    object_set_id: UUID,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
    response: Response,
) -> ObjectSetResponse:
    view = service.get_object_set(project_id, object_set_id, principal)
    _set_revision_etag(response, view.revision)
    return _object_set_response(view)


@router.put(
    "/projects/{project_id}/object-sets/{object_set_id}",
    response_model=ObjectSetResponse,
)
def update_object_set_endpoint(
    project_id: UUID,
    object_set_id: UUID,
    body: ObjectSetUpdateRequest,
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
    response: Response,
) -> ObjectSetResponse:
    view = service.update_object_set(
        project_id,
        object_set_id,
        display_name=body.display_name,
        description=body.description,
        object_type=body.object_type,
        definition=body.definition.model_dump(by_alias=False),
        expected_revision=revision,
        principal=principal,
    )
    _set_revision_etag(response, view.revision)
    return _object_set_response(view)


@router.delete(
    "/projects/{project_id}/object-sets/{object_set_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_object_set_endpoint(
    project_id: UUID,
    object_set_id: UUID,
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
) -> Response:
    service.delete_object_set(
        project_id,
        object_set_id,
        expected_revision=revision,
        principal=principal,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/object-sets/{object_set_id}/run",
    response_model=ObjectSetRunResponse,
)
def run_object_set_endpoint(
    project_id: UUID,
    object_set_id: UUID,
    principal: PrincipalDep,
    service: ObjectSetServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ObjectSetRunResponse:
    result = service.run_object_set(
        project_id,
        object_set_id,
        principal,
        limit=limit,
        offset=offset,
    )
    page = result.page
    return ObjectSetRunResponse(
        object_set=_object_set_response(result.object_set),
        items=[_object_response(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


def _object_set_response(view: ObjectSetView) -> ObjectSetResponse:
    return ObjectSetResponse(**view.to_dict())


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


def _set_revision_etag(response: Response, revision: int) -> None:
    response.headers["ETag"] = f'"{revision}"'
