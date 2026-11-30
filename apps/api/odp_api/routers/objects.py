"""Object instance read, manual entry, archive, and relationship endpoints."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response, status
from fastapi.responses import StreamingResponse

from odp_api.dependencies import (
    IdempotencyKeyDep,
    ObjectServiceDep,
    PrincipalDep,
    RequiredRevision,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    ObjectAggregateRequest,
    ObjectAggregateResponse,
    ObjectAuditEventResponse,
    ObjectAuditListResponse,
    ObjectCreateRequest,
    ObjectFacetRequest,
    ObjectFacetResultResponse,
    ObjectLinkListResponse,
    ObjectLinkResponse,
    ObjectLinkUpdateRequest,
    ObjectListResponse,
    ObjectResponse,
    ObjectSummaryResponse,
    ObjectUpdateRequest,
)
from odp_db.object_service import (
    AggregateMetric,
    ObjectAuditView,
    ObjectFilter,
    ObjectLinkView,
    ObjectSort,
    ObjectView,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["objects"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/objects/{object_type}",
    response_model=ObjectListResponse,
)
def list_objects_endpoint(
    project_id: UUID,
    object_type: str,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    query: Annotated[str | None, Query(alias="q", max_length=200)] = None,
    filter_params: Annotated[list[str] | None, Query(alias="filter")] = None,
    sort_params: Annotated[list[str] | None, Query(alias="sort")] = None,
    include_archived: Annotated[bool, Query(alias="includeArchived")] = False,
) -> ObjectListResponse:
    filters = tuple(ObjectFilter.parse(item) for item in filter_params or [])
    sorts = tuple(ObjectSort.parse(item) for item in sort_params or [])
    page = service.list_objects(
        project_id,
        object_type,
        principal,
        limit=limit,
        offset=offset,
        query=query,
        filters=filters,
        sorts=sorts,
        include_archived=include_archived,
    )
    return ObjectListResponse(
        items=[_object_response(item) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/objects/{object_type}/export.csv",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/csv": {}}, "description": "Filtered object list"}},
)
def export_objects_endpoint(
    project_id: UUID,
    object_type: str,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    query: Annotated[str | None, Query(alias="q", max_length=200)] = None,
    filter_params: Annotated[list[str] | None, Query(alias="filter")] = None,
    sort_params: Annotated[list[str] | None, Query(alias="sort")] = None,
    columns: Annotated[str | None, Query(alias="cols", max_length=2000)] = None,
) -> StreamingResponse:
    filters = tuple(ObjectFilter.parse(item) for item in filter_params or [])
    sorts = tuple(ObjectSort.parse(item) for item in sort_params or [])
    requested_columns = tuple(item.strip() for item in (columns or "").split(",") if item.strip())
    rows = service.iter_export(
        project_id,
        object_type,
        principal,
        query=query,
        filters=filters,
        sorts=sorts,
        columns=requested_columns,
    )
    filename = f"{object_type}-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.csv"
    return StreamingResponse(
        rows,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/projects/{project_id}/objects/{object_type}/aggregate",
    response_model=ObjectAggregateResponse,
)
def aggregate_objects_endpoint(
    project_id: UUID,
    object_type: str,
    body: ObjectAggregateRequest,
    principal: PrincipalDep,
    service: ObjectServiceDep,
) -> ObjectAggregateResponse:
    result = service.aggregate_objects(
        project_id,
        object_type,
        principal,
        filters=tuple(
            ObjectFilter(item.property, item.operator, item.value) for item in body.filters
        ),
        group_by=tuple(body.group_by),
        metrics=tuple(
            AggregateMetric(item.function, item.property, item.alias) for item in body.metrics
        ),
        limit=body.limit,
        offset=body.offset,
    )
    return ObjectAggregateResponse(**result.to_dict())


@router.post(
    "/projects/{project_id}/objects/{object_type}/facets",
    response_model=ObjectFacetResultResponse,
)
def facet_objects_endpoint(
    project_id: UUID,
    object_type: str,
    body: ObjectFacetRequest,
    principal: PrincipalDep,
    service: ObjectServiceDep,
) -> ObjectFacetResultResponse:
    result = service.facet_objects(
        project_id,
        object_type,
        principal,
        query=body.query,
        filters=tuple(
            ObjectFilter(item.property, item.operator, item.value) for item in body.filters
        ),
        facets=tuple(body.facets),
        limit=body.limit,
    )
    return ObjectFacetResultResponse(**result.to_dict())


@router.post(
    "/projects/{project_id}/objects/{object_type}",
    response_model=ObjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_object_endpoint(
    project_id: UUID,
    object_type: str,
    body: ObjectCreateRequest,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    response: Response,
) -> ObjectResponse:
    view = service.create_object(
        project_id,
        object_type,
        body.data,
        principal,
        idempotency_key=idempotency_key,
    )
    _set_revision_etag(response, view.revision)
    return _object_response(view)


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}",
    response_model=ObjectResponse,
)
def get_object_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    response: Response,
) -> ObjectResponse:
    view = service.get_object(project_id, object_type, primary_key, principal)
    _set_revision_etag(response, view.revision)
    return _object_response(view)


@router.patch(
    "/projects/{project_id}/objects/{object_type}/{primary_key}",
    response_model=ObjectResponse,
)
def update_object_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    body: ObjectUpdateRequest,
    revision: RequiredRevision,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    response: Response,
) -> ObjectResponse:
    view = service.update_object(
        project_id,
        object_type,
        primary_key,
        body.data,
        revision,
        principal,
        idempotency_key=idempotency_key,
    )
    _set_revision_etag(response, view.revision)
    return _object_response(view)


@router.delete(
    "/projects/{project_id}/objects/{object_type}/{primary_key}",
    response_model=ObjectResponse,
)
def archive_object_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    revision: RequiredRevision,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    response: Response,
) -> ObjectResponse:
    view = service.archive_object(
        project_id,
        object_type,
        primary_key,
        revision,
        principal,
        idempotency_key=idempotency_key,
    )
    _set_revision_etag(response, view.revision)
    return _object_response(view)


@router.post(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/restore",
    response_model=ObjectResponse,
)
def restore_object_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    revision: RequiredRevision,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    response: Response,
) -> ObjectResponse:
    view = service.restore_object(
        project_id,
        object_type,
        primary_key,
        revision,
        principal,
        idempotency_key=idempotency_key,
    )
    _set_revision_etag(response, view.revision)
    return _object_response(view)


@router.patch(
    "/projects/{project_id}/links/{link_id}",
    response_model=ObjectLinkResponse,
)
def update_link_endpoint(
    project_id: UUID,
    link_id: UUID,
    body: ObjectLinkUpdateRequest,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ObjectServiceDep,
) -> ObjectLinkResponse:
    view = service.update_link_data(
        project_id,
        link_id,
        body.data,
        principal,
        idempotency_key=idempotency_key,
    )
    return _link_response(view)


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/links/{link_type}",
    response_model=ObjectLinkListResponse,
)
def list_object_links_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    link_type: str,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    direction: Annotated[Literal["outgoing", "incoming"] | None, Query()] = None,
) -> ObjectLinkListResponse:
    page = service.list_links(
        project_id,
        object_type,
        primary_key,
        link_type,
        principal,
        limit=limit,
        offset=offset,
        direction=direction,
    )
    return ObjectLinkListResponse(
        links=[_link_response(item) for item in page.links],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/audit",
    response_model=ObjectAuditListResponse,
)
def list_object_audit_endpoint(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: ObjectServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ObjectAuditListResponse:
    events = service.list_object_audit(
        project_id,
        object_type,
        primary_key,
        principal,
        limit=limit,
    )
    return ObjectAuditListResponse(events=[_audit_response(item) for item in events])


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
        masked_fields=list(view.masked_fields),
        display_values=copy.deepcopy(view.display_values),
    )


def _link_response(item: ObjectLinkView) -> ObjectLinkResponse:
    return ObjectLinkResponse(
        link_id=item.link_id,
        link_type=item.link_type,
        direction=item.direction,
        object=ObjectSummaryResponse(
            id=item.object.id,
            object_type=item.object.object_type,
            primary_key=item.object.primary_key,
            title=item.object.title,
            revision=item.object.revision,
        ),
        data=item.data,
    )


def _audit_response(item: ObjectAuditView) -> ObjectAuditEventResponse:
    return ObjectAuditEventResponse(
        id=item.id,
        event_type=item.event_type,
        actor_type=item.actor_type,
        actor_id=item.actor_id,
        before=item.before,
        after=item.after,
        metadata=item.event_metadata,
        created_at=item.created_at,
    )


def _set_revision_etag(response: Response, revision: int) -> None:
    response.headers["ETag"] = f'"{revision}"'
