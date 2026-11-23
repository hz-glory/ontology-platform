"""Connection, dataset, object-mapping, preview, and sync endpoints."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from odp_api.dependencies import IntegrationServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.integration_schemas import (
    ConnectionCreateRequest,
    ConnectionListResponse,
    ConnectionResponse,
    DatasetCreateRequest,
    DatasetListResponse,
    DatasetResponse,
    LineageResponse,
    MappingPreviewResponse,
    MappingSyncRequest,
    MappingValidationResponse,
    ObjectMappingListResponse,
    ObjectMappingRequest,
    ObjectMappingResponse,
    SyncErrorListResponse,
    SyncErrorResponse,
    SyncFailureListResponse,
    SyncFailureResponse,
    SyncRunListResponse,
    SyncRunResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["integrations"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/tenants/{tenant_id}/sync-failures",
    response_model=SyncFailureListResponse,
)
def list_sync_failures_endpoint(
    tenant_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    project_id: Annotated[UUID | None, Query(alias="projectId")] = None,
    mapping_id: Annotated[UUID | None, Query(alias="mappingId")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SyncFailureListResponse:
    items, total = service.list_failures(
        tenant_id,
        principal,
        project_id=project_id,
        mapping_id=mapping_id,
        limit=limit,
        offset=offset,
    )
    return SyncFailureListResponse(
        items=[SyncFailureResponse(**item.to_dict()) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/tenants/{tenant_id}/sync-failures/{run_id}/retry",
    response_model=SyncRunResponse,
)
def retry_sync_failure_endpoint(
    tenant_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> SyncRunResponse:
    del tenant_id  # run id is globally unique and the service scopes the project
    return SyncRunResponse(**service.retry_failed_run(run_id, principal).to_dict())


@router.get(
    "/projects/{project_id}/connections",
    response_model=ConnectionListResponse,
)
def list_connections_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ConnectionListResponse:
    items = service.list_connections(project_id, principal)
    return ConnectionListResponse(
        items=[ConnectionResponse(**item.to_dict()) for item in items]
    )


@router.post(
    "/projects/{project_id}/connections",
    response_model=ConnectionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_connection_endpoint(
    project_id: UUID,
    body: ConnectionCreateRequest,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ConnectionResponse:
    view = service.create_connection(
        project_id,
        name=body.name,
        type=body.type,
        config=body.config,
        secret_ref=body.secret_ref,
        principal=principal,
    )
    return ConnectionResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/connections/{connection_id}",
    response_model=ConnectionResponse,
)
def get_connection_endpoint(
    project_id: UUID,
    connection_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ConnectionResponse:
    view = service.get_connection(project_id, connection_id, principal)
    return ConnectionResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/connections/{connection_id}/test",
    response_model=ConnectionResponse,
)
def test_connection_endpoint(
    project_id: UUID,
    connection_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ConnectionResponse:
    view = service.test_connection(project_id, connection_id, principal)
    return ConnectionResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/datasets",
    response_model=DatasetListResponse,
)
def list_datasets_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    connection_id: Annotated[UUID | None, Query(alias="connectionId")] = None,
) -> DatasetListResponse:
    items = service.list_datasets(project_id, principal, connection_id=connection_id)
    return DatasetListResponse(items=[DatasetResponse(**item.to_dict()) for item in items])


@router.post(
    "/projects/{project_id}/datasets",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset_endpoint(
    project_id: UUID,
    body: DatasetCreateRequest,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> DatasetResponse:
    view = service.create_dataset(
        project_id,
        connection_id=body.connection_id,
        name=body.name,
        kind=body.kind,
        physical_ref=body.physical_ref,
        config=body.config,
        principal=principal,
    )
    return DatasetResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/datasets/{dataset_id}",
    response_model=DatasetResponse,
)
def get_dataset_endpoint(
    project_id: UUID,
    dataset_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> DatasetResponse:
    view = service.get_dataset(project_id, dataset_id, principal)
    return DatasetResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/datasets/{dataset_id}/profile",
    response_model=DatasetResponse,
)
def profile_dataset_endpoint(
    project_id: UUID,
    dataset_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> DatasetResponse:
    view = service.profile_dataset(project_id, dataset_id, principal)
    return DatasetResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/lineage",
    response_model=LineageResponse,
)
def get_lineage_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> LineageResponse:
    view = service.lineage(project_id, principal)
    return LineageResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/object-mappings",
    response_model=ObjectMappingListResponse,
)
def list_mappings_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    object_type: Annotated[str | None, Query(alias="objectType", max_length=100)] = None,
) -> ObjectMappingListResponse:
    items = service.list_mappings(project_id, principal, object_type=object_type)
    return ObjectMappingListResponse(
        items=[ObjectMappingResponse(**item.to_dict()) for item in items]
    )


@router.post(
    "/projects/{project_id}/object-mappings",
    response_model=ObjectMappingResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_mapping_endpoint(
    project_id: UUID,
    body: ObjectMappingRequest,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ObjectMappingResponse:
    view = service.create_mapping(project_id, body.model_dump(by_alias=True), principal)
    return ObjectMappingResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/object-mappings/{mapping_id}",
    response_model=ObjectMappingResponse,
)
def get_mapping_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ObjectMappingResponse:
    view = service.get_mapping(mapping_id, principal)
    return ObjectMappingResponse(**view.to_dict())


@router.put(
    "/projects/{project_id}/object-mappings/{mapping_id}",
    response_model=ObjectMappingResponse,
)
def update_mapping_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    body: ObjectMappingRequest,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> ObjectMappingResponse:
    view = service.update_mapping(mapping_id, body.model_dump(by_alias=True), principal)
    return ObjectMappingResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/object-mappings/{mapping_id}/validate",
    response_model=MappingValidationResponse,
)
def validate_mapping_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> MappingValidationResponse:
    view = service.validate_mapping(mapping_id, principal)
    return MappingValidationResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/object-mappings/{mapping_id}/preview",
    response_model=MappingPreviewResponse,
)
def preview_mapping_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> MappingPreviewResponse:
    view = service.preview_mapping(mapping_id, principal, limit=limit)
    return MappingPreviewResponse(**view.to_dict())


@router.post(
    "/projects/{project_id}/object-mappings/{mapping_id}/sync",
    response_model=SyncRunResponse,
)
def sync_mapping_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    body: MappingSyncRequest,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> SyncRunResponse:
    view = service.sync_mapping(
        mapping_id,
        principal,
        mode=body.mode,
        max_rows=body.max_rows,
    )
    return SyncRunResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/object-mappings/{mapping_id}/runs",
    response_model=SyncRunListResponse,
)
def list_runs_endpoint(
    project_id: UUID,
    mapping_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SyncRunListResponse:
    page = service.list_runs(mapping_id, principal, limit=limit, offset=offset)
    return SyncRunListResponse(
        items=[SyncRunResponse(**item.to_dict()) for item in page.items],
        total=page.total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get(
    "/projects/{project_id}/sync-runs/{run_id}",
    response_model=SyncRunResponse,
)
def get_run_endpoint(
    project_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
) -> SyncRunResponse:
    view = service.get_run(run_id, principal)
    return SyncRunResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/sync-runs/{run_id}/errors",
    response_model=SyncErrorListResponse,
)
def list_errors_endpoint(
    project_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    service: IntegrationServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SyncErrorListResponse:
    items = service.list_errors(run_id, principal, limit=limit, offset=offset)
    return SyncErrorListResponse(items=[SyncErrorResponse(**item.to_dict()) for item in items])
