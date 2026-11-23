"""Request and response models for connections, datasets, mappings, and sync."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from odp_api.schemas import ApiModel


class ConnectionCreateRequest(ApiModel):
    name: str = Field(min_length=1, max_length=160)
    type: Literal["postgresql", "rest", "csv"] = "postgresql"
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = Field(default=None, max_length=255)


class ConnectionResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    type: str
    config: dict[str, Any]
    secret_ref: str | None = None
    status: str
    last_tested_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class ConnectionListResponse(ApiModel):
    items: list[ConnectionResponse]


class DatasetCreateRequest(ApiModel):
    connection_id: uuid.UUID
    name: str = Field(min_length=1, max_length=160)
    kind: Literal["table", "view", "file", "api"] = "table"
    physical_ref: str = Field(min_length=1, max_length=512)
    config: dict[str, Any] = Field(default_factory=dict)


class DatasetColumnResponse(ApiModel):
    id: uuid.UUID
    name: str
    data_type: str
    nullable: bool
    ordinal: int
    is_primary_key: bool
    null_count: int = 0
    distinct_count: int = 0
    sample_values: list[Any] | None = None
    classification: str | None = None


class DatasetResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    connection_id: uuid.UUID
    name: str
    kind: str
    physical_ref: str
    config: dict[str, Any]
    status: str
    row_count: int
    last_profiled_at: datetime | None = None
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime
    columns: list[DatasetColumnResponse] = Field(default_factory=list)


class DatasetListResponse(ApiModel):
    items: list[DatasetResponse]


class PropertyMappingRequest(ApiModel):
    property_name: str = Field(min_length=1, max_length=100)
    column_name: str | None = Field(default=None, max_length=160)
    expression: str | None = Field(default=None, max_length=1024)
    transform: dict[str, Any] = Field(default_factory=dict)
    default_value: Any | None = None


class PropertyMappingResponse(ApiModel):
    id: uuid.UUID
    property_name: str
    column_name: str | None = None
    expression: str | None = None
    transform: dict[str, Any]
    default_value: Any | None = None


class LinkMappingRequest(ApiModel):
    link_type: str = Field(min_length=1, max_length=100)
    from_property: str = Field(min_length=1, max_length=100)
    to_property: str | None = Field(default=None, max_length=100)


class LinkMappingResponse(ApiModel):
    id: uuid.UUID
    link_type: str
    from_property: str
    to_property: str | None = None


class ObjectMappingRequest(ApiModel):
    name: str | None = Field(default=None, max_length=160)
    object_type: str = Field(min_length=1, max_length=100)
    dataset_id: uuid.UUID
    mode: Literal["full", "incremental"] = "full"
    key_column: str = Field(min_length=1, max_length=160)
    watermark_column: str | None = Field(default=None, max_length=160)
    tombstone_column: str | None = Field(default=None, max_length=160)
    batch_size: int = Field(default=1000, ge=1, le=100_000)
    conflict_policy: str = Field(default="source_wins", max_length=32)
    schedule: Literal["manual", "hourly", "daily"] = "manual"
    schedule_enabled: bool = False
    properties: list[PropertyMappingRequest] | None = None
    links: list[LinkMappingRequest] = Field(default_factory=list)


class ObjectMappingResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    dataset_id: uuid.UUID
    name: str
    object_type: str
    mode: str
    key_column: str
    watermark_column: str | None = None
    tombstone_column: str | None = None
    batch_size: int
    conflict_policy: str
    last_watermark: str | None = None
    last_synced_at: datetime | None = None
    last_run_id: uuid.UUID | None = None
    schedule: str
    schedule_enabled: bool
    next_run_at: datetime | None = None
    last_scheduled_at: datetime | None = None
    status: str
    created_at: datetime
    updated_at: datetime
    properties: list[PropertyMappingResponse] = Field(default_factory=list)
    links: list[LinkMappingResponse] = Field(default_factory=list)


class ObjectMappingListResponse(ApiModel):
    items: list[ObjectMappingResponse]


class MappingValidationResponse(ApiModel):
    mapping_id: uuid.UUID
    ok: bool
    issues: list[dict[str, Any]] = Field(default_factory=list)


class MappingPreviewRowResponse(ApiModel):
    row_number: int
    primary_key: str | None = None
    data: dict[str, Any]
    tombstone: bool
    issues: list[dict[str, Any]] = Field(default_factory=list)


class MappingPreviewResponse(ApiModel):
    mapping_id: uuid.UUID
    rows: list[MappingPreviewRowResponse]


class MappingSyncRequest(ApiModel):
    mode: Literal["full", "incremental"] | None = None
    max_rows: int = Field(default=100_000, ge=1, le=100_000)


class SyncRunResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    mapping_id: uuid.UUID
    mode: str
    status: str
    watermark_before: str | None = None
    watermark_after: str | None = None
    stats: dict[str, Any]
    error: str | None = None
    trigger: str
    attempt: int
    retry_of: uuid.UUID | None = None
    job_id: uuid.UUID | None = None
    started_at: datetime
    finished_at: datetime | None = None
    created_at: datetime


class SyncRunListResponse(ApiModel):
    items: list[SyncRunResponse]
    total: int
    limit: int
    offset: int


class SyncFailureResponse(SyncRunResponse):
    project_name: str
    mapping_name: str
    object_type: str
    connection_name: str
    error_count: int


class SyncFailureListResponse(ApiModel):
    items: list[SyncFailureResponse]
    total: int
    limit: int
    offset: int


class SyncErrorResponse(ApiModel):
    id: uuid.UUID
    row_number: int
    primary_key: str | None = None
    column: str | None = None
    property: str | None = None
    code: str
    message: str
    raw_value: str | None = None


class SyncErrorListResponse(ApiModel):
    items: list[SyncErrorResponse]


class LineageActionResponse(ApiModel):
    api_name: str
    display_name: str
    target_object_type: str


class LineageObjectTypeResponse(ApiModel):
    api_name: str
    display_name: str
    primary_key: str
    mapping_id: uuid.UUID
    mode: str
    schedule: str
    schedule_enabled: bool
    last_synced_at: datetime | None = None
    last_run_status: str | None = None
    object_count: int
    property_count: int
    link_count: int
    action_types: list[LineageActionResponse] = Field(default_factory=list)


class LineageDatasetResponse(ApiModel):
    id: uuid.UUID
    name: str
    connection_id: uuid.UUID
    kind: str
    physical_ref: str
    status: str
    row_count: int
    last_profiled_at: datetime | None = None
    column_count: int
    object_types: list[LineageObjectTypeResponse] = Field(default_factory=list)


class LineageConnectionResponse(ApiModel):
    id: uuid.UUID
    name: str
    type: str
    status: str
    last_tested_at: datetime | None = None
    last_error: str | None = None
    datasets: list[LineageDatasetResponse] = Field(default_factory=list)


class LineageUnmappedObjectTypeResponse(ApiModel):
    api_name: str
    display_name: str
    primary_key: str


class LineageSummaryResponse(ApiModel):
    connections: int
    datasets: int
    mapped_object_types: int
    unmapped_object_types: int
    object_types: int
    action_types: int


class LineageResponse(ApiModel):
    connections: list[LineageConnectionResponse]
    unmapped_object_types: list[LineageUnmappedObjectTypeResponse]
    summary: LineageSummaryResponse
