"""Dataset connections, object mappings, previews, and synchronized object writes."""

from __future__ import annotations

import codecs
import copy
import csv
import io
import json
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from typing import cast as type_cast
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from sqlalchemy import (
    MetaData,
    Table,
    Text,
    bindparam,
    cast,
    delete,
    distinct,
    func,
    select,
    text,
)
from sqlalchemy import (
    inspect as sqlalchemy_inspect,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, MEMBER_ROLES, ActorType, ProjectStatus, Role
from odp_core.ids import uuid7
from odp_core.ontology import evaluate_write_quality
from odp_db.connection_config import (
    ConnectionConfigError,
    engine_for_connection,
)
from odp_db.models import (
    ActionTypeIndex,
    AuditEvent,
    Connection,
    Dataset,
    DatasetColumn,
    JobQueue,
    LinkMapping,
    LinkTypeIndex,
    ObjectLink,
    ObjectMapping,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    OutboxEvent,
    Project,
    PropertyMapping,
    SyncError,
    SyncRun,
)
from odp_db.notification_service import notify_sync_failed
from odp_db.object_service import (
    ObjectValidationIssue,
    _search_vector_expression,
    build_object_data,
    property_map,
    quality_rules_for,
    resolve_data_type,
    shared_types_for,
    title_for,
)
from odp_db.ontology_service import (
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectArchived,
    ProjectNotFound,
)
from odp_db.protocol_connectors import (
    PROTOCOL_TYPES,
    ProtocolConnectorError,
    adapter_for_connection,
    config_for_connection,
    validate_protocol_config,
)
from odp_db.quality_gate_service import quarantine_payload
from odp_db.semantic_index_jobs import enqueue_semantic_reindex

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_SECRET_KEYS = frozenset(
    {
        "dsn",
        "password",
        "passwd",
        "secret",
        "token",
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "x-api-key",
    }
)
_TRUE_VALUES = frozenset({"1", "true", "t", "yes", "y", "on"})
_FALSE_VALUES = frozenset({"0", "false", "f", "no", "n", "off"})
_TRANSFORM_KINDS = frozenset(
    {
        "enum",
        "string",
        "trim",
        "upper",
        "lower",
        "integer",
        "decimal",
        "boolean",
        "date",
        "timestamp",
        "time",
        "json",
        "direct",
    }
)
_SUPPORTED_CONNECTION_TYPES = frozenset({"postgresql"})
_PROTOCOL_DATASET_KINDS = {"jdbc": {"table", "view"}, "odata": {"api"}}
_DEFAULT_MAX_ROWS = 100_000
_LINK_ID_BATCH = 5_000
_REST_MAX_BYTES = 50 * 1024 * 1024
_REST_DEFAULT_TIMEOUT = 10.0
_SCHEDULES = frozenset({"manual", "hourly", "daily"})
_SCHEDULE_INTERVALS: dict[str, timedelta] = {
    "hourly": timedelta(hours=1),
    "daily": timedelta(days=1),
}
_SYNC_JOB_TYPE = "sync_mapping"


class IntegrationServiceError(OntologyServiceError):
    code = "INTEGRATION_ERROR"
    status_code = 400


class ConnectionNotFound(IntegrationServiceError):
    code = "CONNECTION_NOT_FOUND"
    status_code = 404

    def __init__(self, connection_id: uuid.UUID) -> None:
        super().__init__(
            "connection not found",
            details=[{"connectionId": str(connection_id)}],
        )


class ConnectionNameConflict(IntegrationServiceError):
    code = "CONNECTION_NAME_CONFLICT"
    status_code = 409

    def __init__(self, name: str) -> None:
        super().__init__(
            "a connection with this name already exists",
            details=[{"name": name}],
        )


class ConnectionTestFailed(IntegrationServiceError):
    code = "CONNECTION_TEST_FAILED"
    status_code = 422

    def __init__(self, message: str) -> None:
        super().__init__("connection test failed", details=[{"reason": message}])


class DatasetNotFound(IntegrationServiceError):
    code = "DATASET_NOT_FOUND"
    status_code = 404

    def __init__(self, dataset_id: uuid.UUID) -> None:
        super().__init__(
            "dataset not found",
            details=[{"datasetId": str(dataset_id)}],
        )


class DatasetNameConflict(IntegrationServiceError):
    code = "DATASET_NAME_CONFLICT"
    status_code = 409

    def __init__(self, name: str) -> None:
        super().__init__(
            "a dataset with this name already exists",
            details=[{"name": name}],
        )


class DatasetProfileFailed(IntegrationServiceError):
    code = "DATASET_PROFILE_FAILED"
    status_code = 422

    def __init__(self, message: str) -> None:
        super().__init__("dataset profiling failed", details=[{"reason": message}])


class ObjectMappingNotFound(IntegrationServiceError):
    code = "OBJECT_MAPPING_NOT_FOUND"
    status_code = 404

    def __init__(self, mapping_id: uuid.UUID) -> None:
        super().__init__(
            "object mapping not found",
            details=[{"mappingId": str(mapping_id)}],
        )


class ObjectMappingConflict(IntegrationServiceError):
    code = "OBJECT_MAPPING_CONFLICT"
    status_code = 409

    def __init__(self, object_type: str) -> None:
        super().__init__(
            "this object type already has a mapping",
            details=[{"objectType": object_type}],
        )


class MappingInvalid(IntegrationServiceError):
    code = "MAPPING_INVALID"
    status_code = 422

    def __init__(self, issues: list[dict[str, Any]]) -> None:
        super().__init__("object mapping is invalid", details=issues)
        self.issues = issues


class SyncTenantNotFound(IntegrationServiceError):
    code = "TENANT_NOT_FOUND"
    status_code = 404

    def __init__(self, tenant_id: uuid.UUID) -> None:
        super().__init__("tenant not found", details=[{"tenantId": str(tenant_id)}])


class SyncRunNotFound(IntegrationServiceError):
    code = "SYNC_RUN_NOT_FOUND"
    status_code = 404

    def __init__(self, run_id: uuid.UUID) -> None:
        super().__init__(
            "sync run not found",
            details=[{"runId": str(run_id)}],
        )


class SyncAlreadyRunning(IntegrationServiceError):
    code = "SYNC_ALREADY_RUNNING"
    status_code = 409

    def __init__(self, mapping_id: uuid.UUID) -> None:
        super().__init__(
            "this mapping already has a running sync",
            details=[{"mappingId": str(mapping_id)}],
        )


class SyncFailed(IntegrationServiceError):
    code = "SYNC_FAILED"
    status_code = 422

    def __init__(self, run_id: uuid.UUID, message: str) -> None:
        super().__init__(
            "object sync failed",
            details=[{"runId": str(run_id), "reason": message}],
        )


class _ConnectorError(Exception):
    """Read failure raised by a non-SQL source connector."""


@dataclass(frozen=True, slots=True)
class ConnectionView:
    id: uuid.UUID
    project_id: uuid.UUID
    name: str
    type: str
    config: dict[str, Any]
    secret_ref: str | None
    status: str
    last_tested_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: Connection) -> ConnectionView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            name=record.name,
            type=record.type,
            config=_redact(record.config_json),
            secret_ref=record.secret_ref,
            status=record.status,
            last_tested_at=_to_utc(record.last_tested_at),
            last_error=record.last_error,
            created_at=_to_utc_required(record.created_at),
            updated_at=_to_utc_required(record.updated_at),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "name": self.name,
            "type": self.type,
            "config": copy.deepcopy(self.config),
            "secretRef": self.secret_ref,
            "status": self.status,
            "lastTestedAt": _isoformat(self.last_tested_at),
            "lastError": self.last_error,
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
        }


@dataclass(frozen=True, slots=True)
class DatasetColumnView:
    id: uuid.UUID
    name: str
    data_type: str
    nullable: bool
    ordinal: int
    is_primary_key: bool
    null_count: int
    distinct_count: int
    sample_values: list[Any] | None
    classification: str | None

    @classmethod
    def from_record(cls, record: DatasetColumn) -> DatasetColumnView:
        return cls(
            id=record.id,
            name=record.name,
            data_type=record.data_type,
            nullable=record.nullable,
            ordinal=record.ordinal,
            is_primary_key=record.is_primary_key,
            null_count=record.null_count,
            distinct_count=record.distinct_count,
            sample_values=copy.deepcopy(record.sample_values),
            classification=record.classification,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "dataType": self.data_type,
            "nullable": self.nullable,
            "ordinal": self.ordinal,
            "isPrimaryKey": self.is_primary_key,
            "nullCount": self.null_count,
            "distinctCount": self.distinct_count,
            "sampleValues": copy.deepcopy(self.sample_values),
            "classification": self.classification,
        }


@dataclass(frozen=True, slots=True)
class DatasetView:
    id: uuid.UUID
    project_id: uuid.UUID
    connection_id: uuid.UUID
    name: str
    kind: str
    physical_ref: str
    config: dict[str, Any]
    status: str
    row_count: int
    last_profiled_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    columns: tuple[DatasetColumnView, ...] = ()

    @classmethod
    def from_record(
        cls,
        record: Dataset,
        *,
        columns: tuple[DatasetColumnView, ...] = (),
    ) -> DatasetView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            connection_id=record.connection_id,
            name=record.name,
            kind=record.kind,
            physical_ref=record.physical_ref,
            config=copy.deepcopy(record.config_json),
            status=record.status,
            row_count=record.row_count,
            last_profiled_at=_to_utc(record.last_profiled_at),
            last_error=record.last_error,
            created_at=_to_utc_required(record.created_at),
            updated_at=_to_utc_required(record.updated_at),
            columns=columns,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "connectionId": str(self.connection_id),
            "name": self.name,
            "kind": self.kind,
            "physicalRef": self.physical_ref,
            "config": copy.deepcopy(self.config),
            "status": self.status,
            "rowCount": self.row_count,
            "lastProfiledAt": _isoformat(self.last_profiled_at),
            "lastError": self.last_error,
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
            "columns": [column.to_dict() for column in self.columns],
        }


@dataclass(frozen=True, slots=True)
class PropertyMappingView:
    id: uuid.UUID
    property_name: str
    column_name: str | None
    expression: str | None
    transform: dict[str, Any]
    default_value: Any | None

    @classmethod
    def from_record(cls, record: PropertyMapping) -> PropertyMappingView:
        return cls(
            id=record.id,
            property_name=record.property_name,
            column_name=record.column_name,
            expression=record.expression,
            transform=copy.deepcopy(record.transform_json),
            default_value=copy.deepcopy(record.default_value),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "propertyName": self.property_name,
            "columnName": self.column_name,
            "expression": self.expression,
            "transform": copy.deepcopy(self.transform),
            "defaultValue": copy.deepcopy(self.default_value),
        }


@dataclass(frozen=True, slots=True)
class LinkMappingView:
    id: uuid.UUID
    link_type: str
    from_property: str
    to_property: str | None

    @classmethod
    def from_record(cls, record: LinkMapping) -> LinkMappingView:
        return cls(
            id=record.id,
            link_type=record.link_type,
            from_property=record.from_property,
            to_property=record.to_property,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "linkType": self.link_type,
            "fromProperty": self.from_property,
            "toProperty": self.to_property,
        }


@dataclass(frozen=True, slots=True)
class ObjectMappingView:
    id: uuid.UUID
    project_id: uuid.UUID
    dataset_id: uuid.UUID
    name: str
    object_type: str
    mode: str
    key_column: str
    watermark_column: str | None
    tombstone_column: str | None
    batch_size: int
    conflict_policy: str
    last_watermark: str | None
    last_synced_at: datetime | None
    last_run_id: uuid.UUID | None
    schedule: str
    schedule_enabled: bool
    next_run_at: datetime | None
    last_scheduled_at: datetime | None
    status: str
    created_at: datetime
    updated_at: datetime
    properties: tuple[PropertyMappingView, ...] = ()
    links: tuple[LinkMappingView, ...] = ()

    @classmethod
    def from_record(
        cls,
        record: ObjectMapping,
        *,
        properties: tuple[PropertyMappingView, ...] = (),
        links: tuple[LinkMappingView, ...] = (),
    ) -> ObjectMappingView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            dataset_id=record.dataset_id,
            name=record.name,
            object_type=record.object_type,
            mode=record.mode,
            key_column=record.key_column,
            watermark_column=record.watermark_column,
            tombstone_column=record.tombstone_column,
            batch_size=record.batch_size,
            conflict_policy=record.conflict_policy,
            last_watermark=record.last_watermark,
            last_synced_at=_to_utc(record.last_synced_at),
            last_run_id=record.last_run_id,
            schedule=record.schedule,
            schedule_enabled=record.schedule_enabled,
            next_run_at=_to_utc(record.next_run_at),
            last_scheduled_at=_to_utc(record.last_scheduled_at),
            status=record.status,
            created_at=_to_utc_required(record.created_at),
            updated_at=_to_utc_required(record.updated_at),
            properties=properties,
            links=links,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "datasetId": str(self.dataset_id),
            "name": self.name,
            "objectType": self.object_type,
            "mode": self.mode,
            "keyColumn": self.key_column,
            "watermarkColumn": self.watermark_column,
            "tombstoneColumn": self.tombstone_column,
            "batchSize": self.batch_size,
            "conflictPolicy": self.conflict_policy,
            "lastWatermark": self.last_watermark,
            "lastSyncedAt": _isoformat(self.last_synced_at),
            "lastRunId": str(self.last_run_id) if self.last_run_id else None,
            "schedule": self.schedule,
            "scheduleEnabled": self.schedule_enabled,
            "nextRunAt": _isoformat(self.next_run_at),
            "lastScheduledAt": _isoformat(self.last_scheduled_at),
            "status": self.status,
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
            "properties": [item.to_dict() for item in self.properties],
            "links": [item.to_dict() for item in self.links],
        }


@dataclass(frozen=True, slots=True)
class SyncErrorView:
    id: uuid.UUID
    row_number: int
    primary_key: str | None
    column_name: str | None
    property_name: str | None
    code: str
    message: str
    raw_value: str | None

    @classmethod
    def from_record(cls, record: SyncError) -> SyncErrorView:
        return cls(
            id=record.id,
            row_number=record.row_number,
            primary_key=record.primary_key,
            column_name=record.column_name,
            property_name=record.property_name,
            code=record.code,
            message=record.message,
            raw_value=record.raw_value,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "rowNumber": self.row_number,
            "primaryKey": self.primary_key,
            "column": self.column_name,
            "property": self.property_name,
            "code": self.code,
            "message": self.message,
            "rawValue": self.raw_value,
        }


@dataclass(frozen=True, slots=True)
class SyncRunView:
    id: uuid.UUID
    project_id: uuid.UUID
    mapping_id: uuid.UUID
    mode: str
    status: str
    watermark_before: str | None
    watermark_after: str | None
    stats: dict[str, Any]
    error: str | None
    trigger_type: str
    attempt: int
    retry_of: uuid.UUID | None
    job_id: uuid.UUID | None
    started_at: datetime
    finished_at: datetime | None
    created_at: datetime

    @classmethod
    def from_record(cls, record: SyncRun) -> SyncRunView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            mapping_id=record.mapping_id,
            mode=record.mode,
            status=record.status,
            watermark_before=record.watermark_before,
            watermark_after=record.watermark_after,
            stats=copy.deepcopy(record.stats_json),
            error=record.error,
            trigger_type=record.trigger_type,
            attempt=record.attempt,
            retry_of=record.retry_of,
            job_id=record.job_id,
            started_at=_to_utc_required(record.started_at),
            finished_at=_to_utc(record.finished_at),
            created_at=_to_utc_required(record.created_at),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "mappingId": str(self.mapping_id),
            "mode": self.mode,
            "status": self.status,
            "watermarkBefore": self.watermark_before,
            "watermarkAfter": self.watermark_after,
            "stats": copy.deepcopy(self.stats),
            "error": self.error,
            "trigger": self.trigger_type,
            "attempt": self.attempt,
            "retryOf": str(self.retry_of) if self.retry_of else None,
            "jobId": str(self.job_id) if self.job_id else None,
            "startedAt": _isoformat(self.started_at),
            "finishedAt": _isoformat(self.finished_at),
            "createdAt": _isoformat(self.created_at),
        }


@dataclass(frozen=True, slots=True)
class SyncFailureView:
    run: SyncRunView
    project_name: str
    mapping_name: str
    object_type: str
    connection_name: str
    error_count: int

    def to_dict(self) -> dict[str, Any]:
        payload = self.run.to_dict()
        payload.update(
            {
                "projectName": self.project_name,
                "mappingName": self.mapping_name,
                "objectType": self.object_type,
                "connectionName": self.connection_name,
                "errorCount": self.error_count,
            }
        )
        return payload


@dataclass(frozen=True, slots=True)
class MappingValidationView:
    mapping_id: uuid.UUID
    ok: bool
    issues: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mappingId": str(self.mapping_id),
            "ok": self.ok,
            "issues": [copy.deepcopy(issue) for issue in self.issues],
        }


@dataclass(frozen=True, slots=True)
class PreviewRowView:
    row_number: int
    primary_key: str | None
    data: dict[str, Any]
    tombstone: bool
    issues: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "rowNumber": self.row_number,
            "primaryKey": self.primary_key,
            "data": copy.deepcopy(self.data),
            "tombstone": self.tombstone,
            "issues": [copy.deepcopy(issue) for issue in self.issues],
        }


@dataclass(frozen=True, slots=True)
class MappingPreviewView:
    mapping_id: uuid.UUID
    rows: tuple[PreviewRowView, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mappingId": str(self.mapping_id),
            "rows": [row.to_dict() for row in self.rows],
        }


@dataclass(frozen=True, slots=True)
class LinkMaterializationView:
    project_id: uuid.UUID
    mappings: int
    created: int
    deleted: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "projectId": str(self.project_id),
            "mappings": self.mappings,
            "created": self.created,
            "deleted": self.deleted,
        }


@dataclass(frozen=True, slots=True)
class SyncPage:
    items: tuple[SyncRunView, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class LineageActionView:
    api_name: str
    display_name: str
    target_object_type: str

    @classmethod
    def from_record(cls, record: ActionTypeIndex) -> LineageActionView:
        return cls(
            api_name=record.api_name,
            display_name=str(record.config_json.get("displayName") or record.api_name),
            target_object_type=record.target_object_type or "",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "displayName": self.display_name,
            "targetObjectType": self.target_object_type,
        }


@dataclass(frozen=True, slots=True)
class LineageObjectTypeView:
    api_name: str
    display_name: str
    primary_key: str
    mapping_id: uuid.UUID
    mode: str
    schedule: str
    schedule_enabled: bool
    last_synced_at: datetime | None
    last_run_status: str | None
    object_count: int
    property_count: int
    link_count: int
    action_types: tuple[LineageActionView, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "displayName": self.display_name,
            "primaryKey": self.primary_key,
            "mappingId": str(self.mapping_id),
            "mode": self.mode,
            "schedule": self.schedule,
            "scheduleEnabled": self.schedule_enabled,
            "lastSyncedAt": _isoformat(self.last_synced_at),
            "lastRunStatus": self.last_run_status,
            "objectCount": self.object_count,
            "propertyCount": self.property_count,
            "linkCount": self.link_count,
            "actionTypes": [action.to_dict() for action in self.action_types],
        }


@dataclass(frozen=True, slots=True)
class LineageDatasetView:
    id: uuid.UUID
    name: str
    connection_id: uuid.UUID
    kind: str
    physical_ref: str
    status: str
    row_count: int
    last_profiled_at: datetime | None
    column_count: int
    object_types: tuple[LineageObjectTypeView, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "connectionId": str(self.connection_id),
            "kind": self.kind,
            "physicalRef": self.physical_ref,
            "status": self.status,
            "rowCount": self.row_count,
            "lastProfiledAt": _isoformat(self.last_profiled_at),
            "columnCount": self.column_count,
            "objectTypes": [item.to_dict() for item in self.object_types],
        }


@dataclass(frozen=True, slots=True)
class LineageConnectionView:
    id: uuid.UUID
    name: str
    type: str
    status: str
    last_tested_at: datetime | None
    last_error: str | None
    datasets: tuple[LineageDatasetView, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "type": self.type,
            "status": self.status,
            "lastTestedAt": _isoformat(self.last_tested_at),
            "lastError": self.last_error,
            "datasets": [item.to_dict() for item in self.datasets],
        }


@dataclass(frozen=True, slots=True)
class LineageUnmappedObjectTypeView:
    api_name: str
    display_name: str
    primary_key: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "displayName": self.display_name,
            "primaryKey": self.primary_key,
        }


@dataclass(frozen=True, slots=True)
class LineageView:
    connections: tuple[LineageConnectionView, ...]
    unmapped_object_types: tuple[LineageUnmappedObjectTypeView, ...]
    action_count: int
    object_type_count: int

    def to_dict(self) -> dict[str, Any]:
        datasets = [dataset for connection in self.connections for dataset in connection.datasets]
        mapped = [mapping for dataset in datasets for mapping in dataset.object_types]
        return {
            "connections": [item.to_dict() for item in self.connections],
            "unmappedObjectTypes": [item.to_dict() for item in self.unmapped_object_types],
            "summary": {
                "connections": len(self.connections),
                "datasets": len(datasets),
                "mappedObjectTypes": len(mapped),
                "unmappedObjectTypes": len(self.unmapped_object_types),
                "objectTypes": self.object_type_count,
                "actionTypes": self.action_count,
            },
        }


@dataclass(slots=True)
class _SyncStats:
    read: int = 0
    created: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    errors: int = 0
    links_created: int = 0
    links_deleted: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "read": self.read,
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "deleted": self.deleted,
            "errors": self.errors,
            "linksCreated": self.links_created,
            "linksDeleted": self.links_deleted,
        }


@dataclass(frozen=True, slots=True)
class _MappingContext:
    project: Project
    version: OntologyVersion
    type_index: ObjectTypeIndex
    mapping: ObjectMapping
    dataset: Dataset
    connection: Connection
    properties: tuple[PropertyMapping, ...]
    links: tuple[LinkMapping, ...]


def _to_utc_required(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_utc(value: datetime | None) -> datetime | None:
    return _to_utc_required(value) if value is not None else None


def _isoformat(value: datetime | None) -> str | None:
    normalized = _to_utc(value)
    return normalized.isoformat() if normalized is not None else None


def _redact(payload: Any) -> Any:
    if isinstance(payload, dict):
        return {
            str(key): "***" if str(key).lower() in _SECRET_KEYS else _redact(value)
            for key, value in payload.items()
        }
    if isinstance(payload, list):
        return [_redact(item) for item in payload]
    return copy.deepcopy(payload)


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


def _watermark_sort_key(value: Any) -> tuple[int, Any]:
    if isinstance(value, (int, float, Decimal)):
        return (0, value)
    if isinstance(value, (datetime, date, time)):
        return (1, value.isoformat())
    return (2, str(value))


def _watermark_text(value: Any) -> str:
    if isinstance(value, datetime):
        return _to_utc_required(value).isoformat()
    return str(_json_safe(value))


def _issuer(path: str, code: str, message: str, hint: str | None = None) -> dict[str, Any]:
    issue: dict[str, Any] = {"path": path, "code": code, "message": message}
    if hint is not None:
        issue["hint"] = hint
    return issue


def _validate_identifier(value: str, path: str) -> list[dict[str, Any]]:
    if not _IDENTIFIER.fullmatch(value):
        return [
            _issuer(
                path,
                "INVALID_IDENTIFIER",
                "expected a SQL identifier using letters, digits, underscore, or dollar",
            )
        ]
    return []


def _parse_physical_ref(physical_ref: str) -> tuple[str | None, str] | None:
    parts = [part.strip() for part in physical_ref.split(".")]
    if len(parts) == 1:
        schema, name = None, parts[0]
    elif len(parts) == 2:
        schema, name = parts
    else:
        return None
    if not name or (schema is not None and not schema):
        return None
    if _validate_identifier(name, "physicalRef") or (
        schema is not None and _validate_identifier(schema, "physicalRef")
    ):
        return None
    return schema, name


def _valid_rest_ref(physical_ref: str) -> bool:
    text = physical_ref.strip()
    if not text or any(character.isspace() for character in text):
        return False
    return not text.startswith("//")


def _valid_csv_ref(physical_ref: str) -> bool:
    text = physical_ref.strip()
    if not text or text.startswith(("/", "\\")):
        return False
    if "\\" in text:
        return False
    parts = text.split("/")
    return all(part not in {"", ".", ".."} for part in parts)


def _source_engine(connection: Connection) -> Engine:
    if connection.type not in _SUPPORTED_CONNECTION_TYPES:
        raise ConnectionTestFailed(f"unsupported connection type: {connection.type}")
    try:
        return engine_for_connection(connection)
    except ConnectionConfigError as exc:
        raise ConnectionTestFailed(str(exc)) from exc


def _source_table(engine: Engine, dataset: Dataset) -> Table:
    parsed = _parse_physical_ref(dataset.physical_ref)
    if parsed is None:
        raise DatasetProfileFailed("physicalRef must be table or schema.table")
    schema, name = parsed
    return Table(name, MetaData(), schema=schema, autoload_with=engine)


def _rest_base_url(connection: Connection) -> str:
    config = connection.config_json
    base = config.get("baseUrl") or config.get("base_url") or config.get("url")
    if not isinstance(base, str) or not base.strip():
        raise _ConnectorError("REST connection needs a baseUrl")
    return base.strip().rstrip("/")


def _rest_headers(connection: Connection) -> dict[str, str]:
    raw = connection.config_json.get("headers")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _ConnectorError("REST connection headers must be an object")
    return {str(key): str(value) for key, value in raw.items()}


def _rest_timeout(connection: Connection) -> float:
    config = connection.config_json
    raw = config.get("timeoutSeconds", config.get("timeout_seconds", _REST_DEFAULT_TIMEOUT))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = _REST_DEFAULT_TIMEOUT
    return min(max(value, 0.5), 60.0)


def _rest_url(connection: Connection, ref: str | None) -> str:
    base = _rest_base_url(connection)
    if ref is None or not ref.strip():
        return base
    target = ref.strip()
    if target.startswith(("http://", "https://")):
        return target
    return f"{base}/{target.lstrip('/')}"


def _rest_request_json(
    connection: Connection,
    ref: str | None,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, Any] | None = None,
) -> Any:
    url = _rest_url(connection, ref)
    if params:
        query = urlparse.urlencode(
            {key: value for key, value in params.items() if value is not None}
        )
        if query:
            url = f"{url}{'&' if '?' in url else '?'}{query}"
    request_headers = {
        "Accept": "application/json",
        "User-Agent": "odp-integration/1.0",
        **_rest_headers(connection),
        **{str(key): str(value) for key, value in (headers or {}).items()},
    }
    request = urlrequest.Request(url, headers=request_headers, method="GET")
    try:
        with urlrequest.urlopen(request, timeout=_rest_timeout(connection)) as response:
            body = response.read(_REST_MAX_BYTES + 1)
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(512).decode("utf-8", errors="replace").strip()
        except Exception:  # pragma: no cover - best-effort error detail
            detail = ""
        suffix = f": {detail}" if detail else ""
        raise _ConnectorError(
            f"REST request failed with HTTP {exc.code} for {url}{suffix}"
        ) from exc
    except (urlerror.URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise _ConnectorError(f"REST request failed for {url}: {reason}") from exc
    if len(body) > _REST_MAX_BYTES:
        raise _ConnectorError(
            f"REST response exceeds {_REST_MAX_BYTES // (1024 * 1024)} MB"
        )
    if not body.strip():
        raise _ConnectorError(f"REST response was empty for {url}")
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise _ConnectorError(f"REST response is not valid JSON for {url}: {exc}") from exc


def _rest_request_text(
    connection: Connection,
    ref: str | None,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, Any] | None = None,
) -> str:
    """Fetch an HTTP(S) object as text (CSV/JSONL from object storage)."""

    url = _rest_url(connection, ref)
    if params:
        query = urlparse.urlencode(
            {key: value for key, value in params.items() if value is not None}
        )
        if query:
            url = f"{url}{'&' if '?' in url else '?'}{query}"
    request_headers = {
        "Accept": "text/csv,text/plain,*/*",
        "User-Agent": "odp-integration/1.0",
        **_rest_headers(connection),
        **{str(key): str(value) for key, value in (headers or {}).items()},
    }
    request = urlrequest.Request(url, headers=request_headers, method="GET")
    try:
        with urlrequest.urlopen(request, timeout=_rest_timeout(connection)) as response:
            body = response.read(_REST_MAX_BYTES + 1)
    except urlerror.HTTPError as exc:
        raise _ConnectorError(
            f"REST request failed with HTTP {exc.code} for {url}"
        ) from exc
    except (urlerror.URLError, TimeoutError) as exc:
        reason = getattr(exc, "reason", exc)
        raise _ConnectorError(f"REST request failed for {url}: {reason}") from exc
    if len(body) > _REST_MAX_BYTES:
        raise _ConnectorError(
            f"REST response exceeds {_REST_MAX_BYTES // (1024 * 1024)} MB"
        )
    return body.decode("utf-8-sig")


def _rest_records(payload: Any, records_path: Any) -> list[dict[str, Any]]:
    value = payload
    if isinstance(records_path, str) and records_path.strip():
        for part in records_path.strip().strip(".").split("."):
            if not isinstance(value, dict) or part not in value:
                raise _ConnectorError(f"recordsPath not found: {records_path}")
            value = value[part]
    elif isinstance(payload, dict):
        for key in ("items", "records", "results", "rows", "data"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                value = candidate
                break
        else:
            lists = [item for item in payload.values() if isinstance(item, list)]
            if len(lists) == 1:
                value = lists[0]
    if not isinstance(value, list):
        raise _ConnectorError(
            "REST response must contain a JSON array; set recordsPath for nested payloads"
        )
    rows: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            raise _ConnectorError("REST records must be JSON objects")
        rows.append(dict(item))
    return rows


def _rest_dataset_params(dataset: Dataset) -> dict[str, Any]:
    raw = dataset.config_json.get("params")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _ConnectorError("dataset params must be an object")
    return dict(raw)


def _rest_rows(
    connection: Connection,
    dataset: Dataset,
    *,
    params: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    method = str(dataset.config_json.get("method") or "GET").strip().upper()
    if method != "GET":
        raise _ConnectorError("the REST connector currently supports GET only")
    query = _rest_dataset_params(dataset)
    if params:
        query.update(params)
    dataset_headers = (
        dataset.config_json.get("headers")
        if isinstance(dataset.config_json.get("headers"), dict)
        else None
    )
    fmt = str(dataset.config_json.get("format") or "json").strip().lower()
    if fmt in {"csv", "jsonl"}:
        text = _rest_request_text(
            connection, dataset.physical_ref, params=query, headers=dataset_headers
        )
        if fmt == "jsonl":
            rows: list[dict[str, Any]] = []
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise _ConnectorError(f"invalid JSONL row: {exc}") from exc
                if isinstance(item, dict):
                    rows.append(item)
            return rows
        reader = csv.DictReader(io.StringIO(text), delimiter=_csv_delimiter(connection))
        if not reader.fieldnames:
            raise _ConnectorError("CSV object needs a header row")
        return [
            {
                str(name).strip(): (
                    value if value not in {"", None} else None
                )
                for name, value in row.items()
                if name is not None
            }
            for row in reader
        ]
    payload = _rest_request_json(
        connection,
        dataset.physical_ref,
        params=query,
        headers=(
            dataset.config_json.get("headers")
            if isinstance(dataset.config_json.get("headers"), dict)
            else None
        ),
    )
    return _rest_records(
        payload,
        dataset.config_json.get("recordsPath") or dataset.config_json.get("records_path"),
    )


def _csv_base_path(connection: Connection) -> Path:
    config = connection.config_json
    raw = config.get("basePath") or config.get("base_path") or config.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise _ConnectorError("CSV connection needs a basePath")
    base = Path(raw.strip()).expanduser()
    if not base.is_absolute():
        base = Path.cwd() / base
    try:
        resolved = base.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise _ConnectorError(f"CSV basePath does not exist: {raw}") from exc
    if not resolved.is_dir():
        raise _ConnectorError(f"CSV basePath is not a directory: {raw}")
    return resolved


def _csv_dataset_path(connection: Connection, physical_ref: str) -> Path:
    text = physical_ref.strip()
    if not _valid_csv_ref(text):
        raise _ConnectorError(
            "CSV physicalRef must be a relative path without '..' segments"
        )
    base = _csv_base_path(connection)
    try:
        target = (base / text).resolve()
    except (OSError, RuntimeError) as exc:
        raise _ConnectorError(f"invalid CSV path: {text}") from exc
    if target == base or not target.is_relative_to(base):
        raise _ConnectorError("CSV path escapes the configured basePath")
    return target


def _csv_delimiter(connection: Connection) -> str:
    raw = connection.config_json.get("delimiter", ",")
    if not isinstance(raw, str) or len(raw) != 1 or raw in {"\r", "\n"}:
        raise _ConnectorError("CSV delimiter must be a single character")
    return raw


def _csv_encoding(connection: Connection) -> str:
    raw = connection.config_json.get("encoding", "utf-8-sig")
    if not isinstance(raw, str) or not raw.strip():
        raise _ConnectorError("CSV encoding must be a codec name")
    try:
        codecs.lookup(raw)
    except LookupError as exc:
        raise _ConnectorError(f"unknown CSV encoding: {raw}") from exc
    return raw


def _csv_dataset_paths(connection: Connection, physical_ref: str) -> list[Path]:
    """Resolve one CSV file or a glob of files under the configured base path."""

    text = physical_ref.strip()
    if not any(marker in text for marker in "*?["):
        return [_csv_dataset_path(connection, text)]
    if not _valid_csv_ref(text):
        raise _ConnectorError("CSV glob must be a relative path without '..' segments")
    base = _csv_base_path(connection)
    matches = sorted(
        candidate
        for candidate in base.glob(text)
        if candidate.is_file() and candidate.resolve().is_relative_to(base)
    )
    if not matches:
        raise _ConnectorError(f"CSV glob matched no files: {text}")
    return matches


def _csv_rows(
    connection: Connection,
    dataset: Dataset,
    *,
    limit: int = _DEFAULT_MAX_ROWS,
) -> list[dict[str, Any]]:
    paths = _csv_dataset_paths(connection, dataset.physical_ref)
    for path in paths:
        if not path.is_file():
            raise _ConnectorError(f"CSV file not found: {dataset.physical_ref}")
    rows: list[dict[str, Any]] = []
    for path in paths:
        if len(rows) >= limit:
            break
        _read_csv_file(path, connection, rows, limit)
    return rows


def _read_csv_file(
    path: Path,
    connection: Connection,
    rows: list[dict[str, Any]],
    limit: int,
) -> None:
    try:
        with path.open(
            "r",
            encoding=_csv_encoding(connection),
            newline="",
        ) as handle:
            reader = csv.DictReader(handle, delimiter=_csv_delimiter(connection))
            fieldnames = reader.fieldnames
            if not fieldnames:
                raise _ConnectorError("CSV file needs a header row")
            cleaned = [str(name).strip() if name is not None else "" for name in fieldnames]
            if any(not name for name in cleaned):
                raise _ConnectorError("CSV header contains an empty column name")
            if len(set(cleaned)) != len(cleaned):
                raise _ConnectorError("CSV header contains duplicate column names")
            for raw_row in reader:
                if None in raw_row:
                    raise _ConnectorError(
                        "CSV row has more values than the header defines"
                    )
                row: dict[str, Any] = {}
                for original, name in zip(fieldnames, cleaned, strict=True):
                    value = raw_row.get(original)
                    row[name] = value if value not in {"", None} else None
                rows.append(row)
                if len(rows) >= limit:
                    break
    except UnicodeDecodeError as exc:
        raise _ConnectorError(
            f"CSV file is not valid {_csv_encoding(connection)}: {path}"
        ) from exc
    except csv.Error as exc:
        raise _ConnectorError(f"CSV parsing failed: {exc}") from exc


def _test_csv(connection: Connection) -> None:
    _csv_base_path(connection)
    test_path = connection.config_json.get("testPath") or connection.config_json.get(
        "test_path"
    )
    if isinstance(test_path, str) and test_path.strip():
        path = _csv_dataset_path(connection, test_path)
        if not path.is_file():
            raise _ConnectorError(f"CSV test file not found: {test_path}")


_INTEGER_TEXT = re.compile(r"-?(?:0|[1-9]\d*)\Z")
_DECIMAL_TEXT = re.compile(r"-?(?:0|[1-9]\d*)\.\d+(?:[eE][+-]?\d+)?\Z")


def _inferred_value_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "string"
        normalized = text.lower()
        if normalized in {"true", "false"}:
            return "boolean"
        if len(text) >= 10 and "-" in text and ":" in text:
            try:
                datetime.fromisoformat(text.replace("Z", "+00:00"))
                return "timestamp"
            except ValueError:
                pass
        if len(text) == 10 and "-" in text:
            try:
                date.fromisoformat(text)
                return "date"
            except ValueError:
                pass
        if _INTEGER_TEXT.fullmatch(text):
            return "integer"
        if _DECIMAL_TEXT.fullmatch(text):
            return "number"
        return "string"
    if isinstance(value, (dict, list)):
        return "json"
    return "string"


def _merge_inferred_type(existing: str | None, new: str) -> str:
    if existing is None or existing == new:
        return new
    if {existing, new} == {"integer", "number"}:
        return "number"
    if "json" in {existing, new}:
        return "json"
    return "string"


def _distinct_token(value: Any) -> str:
    return json.dumps(_json_safe(value), sort_keys=True, ensure_ascii=False)


def _suggest_primary_key(
    names: list[str],
    *,
    row_count: int,
    null_counts: dict[str, int],
    distinct_counts: dict[str, int],
    dataset: Dataset,
) -> set[str]:
    declared = dataset.config_json.get("primaryKey") or dataset.config_json.get(
        "primary_key"
    )
    declared_names: list[str] = []
    if isinstance(declared, str):
        declared_names = [declared]
    elif isinstance(declared, list):
        declared_names = [str(item) for item in declared]
    selected = [name for name in declared_names if name in names]
    if selected:
        return set(selected)
    candidates = [name for name in names if name == "id"]
    candidates.extend(
        name
        for name in names
        if name != "id" and (name.endswith("_id") or name.endswith("Id"))
    )
    if row_count > 0:
        for candidate in candidates:
            if (
                null_counts.get(candidate, 0) == 0
                and distinct_counts.get(candidate, 0) == row_count
            ):
                return {candidate}
    return set()


def _tabular_profile(
    rows: list[dict[str, Any]],
    dataset: Dataset,
) -> tuple[list[dict[str, Any]], set[str]]:
    names: list[str] = []
    for row in rows:
        for key in row:
            name = str(key)
            if name not in names:
                names.append(name)
    types: dict[str, str | None] = {name: None for name in names}
    null_counts: dict[str, int] = {name: 0 for name in names}
    distinct_values: dict[str, set[str]] = {name: set() for name in names}
    samples: dict[str, list[Any]] = {name: [] for name in names}
    for name in names:
        for row in rows:
            if name not in row or row.get(name) is None:
                null_counts[name] += 1
                continue
            value = row.get(name)
            types[name] = _merge_inferred_type(types[name], _inferred_value_type(value))
            distinct_values[name].add(_distinct_token(value))
            if len(samples[name]) < 3:
                safe = _json_safe(value)
                if safe not in samples[name]:
                    samples[name].append(safe)
    distinct_counts = {name: len(values) for name, values in distinct_values.items()}
    primary_keys = _suggest_primary_key(
        names,
        row_count=len(rows),
        null_counts=null_counts,
        distinct_counts=distinct_counts,
        dataset=dataset,
    )
    columns = [
        {
            "name": name,
            "type": types.get(name) or "unknown",
            "nullable": null_counts[name] > 0 if rows else True,
            "null_count": null_counts[name],
            "distinct_count": distinct_counts[name],
            "samples": samples[name],
        }
        for name in names
    ]
    return columns, primary_keys


def _serialized_watermark_key(value: Any) -> tuple[int, Any]:
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return (1, parsed.timestamp())
        except ValueError:
            return (2, text)
    return _watermark_sort_key(value)


def _apply_changelog(
    rows: list[dict[str, Any]],
    cdc: Any,
    mapping: ObjectMapping,
) -> list[dict[str, Any]]:
    """Collapse a CDC changelog into one current row per primary key.

    ``cdc`` is read from the dataset config: ``primaryKey``, ``orderColumn``,
    ``deleteColumn`` and ``deleteValues``.  Ordering defaults to the mapping's
    watermark column.  Rows marked as deletes are converted to tombstones so
    the existing upsert/soft-delete pipeline handles them unchanged.
    """

    if not isinstance(cdc, dict):
        return rows
    key_column = str(cdc.get("primaryKey") or mapping.key_column)
    order_column = str(cdc.get("orderColumn") or mapping.watermark_column or "")
    delete_column = cdc.get("deleteColumn")
    raw_values = cdc.get("deleteValues")
    delete_values = {
        str(value).upper()
        for value in (raw_values if isinstance(raw_values, list) else ["D", "DELETE", "DELETED"])
    }

    current: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = str(row.get(key_column) or "")
        previous = current.get(key)
        if previous is None:
            current[key] = row
            continue
        if _serialized_watermark_key(row.get(order_column)) >= _serialized_watermark_key(
            previous.get(order_column)
        ):
            current[key] = row

    result: list[dict[str, Any]] = []
    for row in current.values():
        if isinstance(delete_column, str) and delete_column:
            marker = str(row.get(delete_column) or "").upper()
            if marker in delete_values:
                row = dict(row)
                row[mapping.tombstone_column or "__odp_deleted__"] = True
        result.append(row)
    return result


def _serialized_watermark_text(value: Any) -> str:
    if isinstance(value, str):
        text = value.strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=UTC)
            return _to_utc_required(parsed).isoformat()
        except ValueError:
            return text
    return _watermark_text(value)


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
    return bool(value)


def _coerce_boolean(value: Any, path: str, issues: list[dict[str, Any]]) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
    issues.append(_issuer(path, "INVALID_TYPE", "expected a boolean"))
    return None


def _coerce_temporal(value: Any, type_name: str, path: str, issues: list[dict[str, Any]]) -> Any:
    try:
        if type_name == "date":
            if isinstance(value, datetime):
                return value.date().isoformat()
            if isinstance(value, date):
                return value.isoformat()
            return date.fromisoformat(str(value)).isoformat()
        if type_name == "time":
            if isinstance(value, time):
                return value.isoformat()
            if isinstance(value, datetime):
                return value.time().isoformat()
            return time.fromisoformat(str(value)).isoformat()
        if isinstance(value, datetime):
            return _to_utc_required(value).isoformat()
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day, tzinfo=UTC).isoformat()
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return _to_utc_required(parsed).isoformat()
    except (TypeError, ValueError):
        issues.append(_issuer(path, "INVALID_TYPE", f"expected an ISO {type_name}"))
        return None


def _apply_transform(
    value: Any,
    transform: dict[str, Any],
    data_type: dict[str, Any],
    path: str,
    issues: list[dict[str, Any]],
) -> Any:
    if value is None:
        return None
    kind = transform.get("kind") if isinstance(transform, dict) else None
    if kind in {None, "direct"}:
        kind = None

    if kind is None:
        type_name = data_type.get("type")
        if type_name in {"integer", "long"}:
            try:
                return int(value)
            except (TypeError, ValueError):
                issues.append(_issuer(path, "INVALID_TYPE", "expected an integer"))
                return None
        if type_name == "double":
            try:
                return float(value)
            except (TypeError, ValueError):
                issues.append(_issuer(path, "INVALID_TYPE", "expected a number"))
                return None
        if type_name == "decimal":
            try:
                return str(Decimal(str(value)))
            except (InvalidOperation, ValueError):
                issues.append(_issuer(path, "INVALID_TYPE", "expected a number"))
                return None
        if type_name == "boolean":
            return _coerce_boolean(value, path, issues)
        if type_name in {"date", "timestamp", "time"}:
            return _coerce_temporal(value, type_name, path, issues)
        if type_name == "string":
            return value if isinstance(value, str) else str(value)
        return _json_safe(value)

    if kind == "enum":
        mapping = transform.get("mapping")
        mapping = mapping if isinstance(mapping, dict) else {}
        key = str(value)
        if key in mapping:
            return _json_safe(mapping[key])
        if "fallback" in transform:
            return _json_safe(transform["fallback"])
        issues.append(
            _issuer(
                path,
                "UNMAPPED_ENUM",
                f"source value {key!r} has no enum mapping; add a fallback or mapping entry",
            )
        )
        return None
    if kind == "string":
        return value if isinstance(value, str) else str(value)
    if kind == "trim":
        return str(value).strip()
    if kind == "upper":
        return str(value).upper()
    if kind == "lower":
        return str(value).lower()
    if kind == "integer":
        try:
            return int(value)
        except (TypeError, ValueError):
            issues.append(_issuer(path, "INVALID_TYPE", "expected an integer"))
            return None
    if kind == "decimal":
        try:
            return str(Decimal(str(value)))
        except (InvalidOperation, ValueError):
            issues.append(_issuer(path, "INVALID_TYPE", "expected a number"))
            return None
    if kind == "boolean":
        return _coerce_boolean(value, path, issues)
    if kind in {"date", "timestamp", "time"}:
        return _coerce_temporal(value, kind, path, issues)
    if kind == "json":
        if isinstance(value, str):
            try:
                return _json_safe(json.loads(value))
            except (TypeError, ValueError):
                issues.append(_issuer(path, "INVALID_JSON", "expected a JSON value"))
                return None
        return _json_safe(value)
    issues.append(
        _issuer(path, "UNKNOWN_TRANSFORM", f"unsupported transform kind: {kind}")
    )
    return None


def _coerce_watermark(value: str, column: Any) -> Any:
    try:
        python_type = column.type.python_type
    except (NotImplementedError, AttributeError):
        return value
    try:
        if issubclass(python_type, datetime):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        if issubclass(python_type, date):
            return date.fromisoformat(value)
        if issubclass(python_type, Decimal):
            return Decimal(value)
        if issubclass(python_type, float):
            return float(value)
        if issubclass(python_type, int):
            return int(value)
    except (TypeError, ValueError, InvalidOperation):
        return value
    return value


def _row_error(
    run: SyncRun,
    *,
    row_number: int,
    primary_key: str | None,
    code: str,
    message: str,
    column: str | None = None,
    property_name: str | None = None,
    raw_value: Any | None = None,
) -> SyncError:
    raw_text = None
    if raw_value is not None:
        raw_text = (
            raw_value
            if isinstance(raw_value, str)
            else json.dumps(_json_safe(raw_value), ensure_ascii=False, sort_keys=True)
        )
        raw_text = raw_text[:4096]
    return SyncError(
        tenant_id=run.tenant_id,
        project_id=run.project_id,
        run_id=run.id,
        row_number=row_number,
        primary_key=primary_key[:255] if primary_key else None,
        column_name=column,
        property_name=property_name,
        code=code,
        message=message[:1024],
        raw_value=raw_text,
    )


def _next_run_at(schedule: str, enabled: bool, base: datetime) -> datetime | None:
    if not enabled or schedule == "manual":
        return None
    interval = _SCHEDULE_INTERVALS.get(schedule)
    return base + interval if interval is not None else None


class IntegrationService:
    """Project-scoped connection, dataset, mapping, and object-sync operations."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Connections
    # ------------------------------------------------------------------

    def list_connections(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[ConnectionView, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        rows = self.session.scalars(
            select(Connection)
            .where(Connection.project_id == project.id)
            .order_by(Connection.name.asc())
        )
        return tuple(ConnectionView.from_record(row) for row in rows)

    def get_connection(
        self,
        project_id: uuid.UUID,
        connection_id: uuid.UUID,
        principal: Principal,
    ) -> ConnectionView:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        return ConnectionView.from_record(self._connection(project, connection_id))

    def create_connection(
        self,
        project_id: uuid.UUID,
        *,
        name: str,
        type: str,
        config: dict[str, Any],
        secret_ref: str | None,
        principal: Principal,
    ) -> ConnectionView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        if type not in {"postgresql", "rest", "csv", *PROTOCOL_TYPES}:
            raise MappingInvalid(
                [_issuer("type", "INVALID_CONNECTION_TYPE", "unsupported connection type")]
            )
        if type in PROTOCOL_TYPES:
            try:
                validate_protocol_config(type, config, secret_ref)
            except ProtocolConnectorError as exc:
                raise MappingInvalid(
                    [_issuer("config", "INVALID_PROTOCOL_CONFIG", str(exc))]
                ) from exc
        record = Connection(
            tenant_id=project.tenant_id,
            project_id=project.id,
            name=name.strip(),
            type=type,
            config_json=copy.deepcopy(config or {}),
            secret_ref=secret_ref,
        )
        self.session.add(record)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConnectionNameConflict(name) from exc
        return ConnectionView.from_record(record)

    def test_connection(
        self,
        project_id: uuid.UUID,
        connection_id: uuid.UUID,
        principal: Principal,
    ) -> ConnectionView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        record = self._connection(project, connection_id)
        try:
            if record.type == "rest":
                test_path = record.config_json.get("testPath") or record.config_json.get(
                    "test_path"
                )
                _rest_request_json(
                    record,
                    test_path if isinstance(test_path, str) else None,
                )
            elif record.type == "csv":
                _test_csv(record)
            elif record.type == "postgresql":
                engine = _source_engine(record)
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                engine.dispose()
            elif record.type in PROTOCOL_TYPES:
                adapter_for_connection(record).test()
            else:
                raise _ConnectorError(
                    f"unsupported connection type: {record.type}"
                )
        except Exception as exc:
            record.status = "error"
            record.last_error = str(exc)[:2048]
            record.last_tested_at = datetime.now(UTC)
            self.session.commit()
            raise ConnectionTestFailed(str(exc)) from exc
        record.status = "active"
        record.last_error = None
        record.last_tested_at = datetime.now(UTC)
        self.session.commit()
        return ConnectionView.from_record(record)

    # ------------------------------------------------------------------
    # Datasets
    # ------------------------------------------------------------------

    def list_datasets(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        connection_id: uuid.UUID | None = None,
    ) -> tuple[DatasetView, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        statement = select(Dataset).where(Dataset.project_id == project.id)
        if connection_id is not None:
            statement = statement.where(Dataset.connection_id == connection_id)
        rows = self.session.scalars(statement.order_by(Dataset.name.asc()))
        return tuple(self._dataset_view(row) for row in rows)

    def get_dataset(
        self,
        project_id: uuid.UUID,
        dataset_id: uuid.UUID,
        principal: Principal,
    ) -> DatasetView:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        return self._dataset_view(self._dataset(project, dataset_id))

    def create_dataset(
        self,
        project_id: uuid.UUID,
        *,
        connection_id: uuid.UUID,
        name: str,
        kind: str,
        physical_ref: str,
        config: dict[str, Any],
        principal: Principal,
    ) -> DatasetView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        connection = self._connection(project, connection_id)
        if kind not in {"table", "view", "file", "api"}:
            raise MappingInvalid([_issuer("kind", "INVALID_DATASET_KIND", "unsupported dataset kind")])
        if connection.type == "rest":
            if kind != "api":
                raise MappingInvalid(
                    [
                        _issuer(
                            "kind",
                            "INVALID_DATASET_KIND",
                            "REST connections require kind=api",
                        )
                    ]
                )
            if not _valid_rest_ref(physical_ref):
                raise MappingInvalid(
                    [
                        _issuer(
                            "physicalRef",
                            "INVALID_PHYSICAL_REF",
                            "physicalRef must be an API path or absolute URL",
                        )
                    ]
                )
        elif connection.type == "postgresql":
            if kind not in {"table", "view"}:
                raise MappingInvalid(
                    [
                        _issuer(
                            "kind",
                            "INVALID_DATASET_KIND",
                            "PostgreSQL connections require kind=table or view",
                        )
                    ]
                )
            if _parse_physical_ref(physical_ref) is None:
                raise MappingInvalid(
                    [
                        _issuer(
                            "physicalRef",
                            "INVALID_PHYSICAL_REF",
                            "physicalRef must be table or schema.table",
                        )
                    ]
                )
        elif connection.type == "csv":
            if kind != "file":
                raise MappingInvalid(
                    [
                        _issuer(
                            "kind",
                            "INVALID_DATASET_KIND",
                            "CSV connections require kind=file",
                        )
                    ]
                )
            if not _valid_csv_ref(physical_ref):
                raise MappingInvalid(
                    [
                        _issuer(
                            "physicalRef",
                            "INVALID_PHYSICAL_REF",
                            "physicalRef must be a relative path inside basePath",
                        )
                    ]
                )
            try:
                _csv_base_path(connection)
            except _ConnectorError as exc:
                raise MappingInvalid(
                    [
                        _issuer(
                            "connectionId",
                            "INVALID_CONNECTION_CONFIG",
                            str(exc),
                        )
                    ]
                ) from exc
        elif connection.type in PROTOCOL_TYPES:
            expected = _PROTOCOL_DATASET_KINDS[connection.type]
            if kind not in expected:
                raise MappingInvalid(
                    [
                        _issuer(
                            "kind",
                            "INVALID_DATASET_KIND",
                            f"{connection.type} connections require kind in "
                            + ", ".join(sorted(expected)),
                        )
                    ]
                )
            try:
                protocol_config = config_for_connection(connection)
                if physical_ref.strip() not in protocol_config.tables:
                    raise ProtocolConnectorError(
                        "physicalRef must be in the connection table allowlist"
                    )
            except ProtocolConnectorError as exc:
                raise MappingInvalid(
                    [_issuer("physicalRef", "INVALID_PHYSICAL_REF", str(exc))]
                ) from exc
        else:
            raise MappingInvalid(
                [
                    _issuer(
                        "connectionId",
                        "CONNECTOR_NOT_READY",
                        "this connector does not support dataset reads yet",
                    )
                ]
            )
        record = Dataset(
            tenant_id=project.tenant_id,
            project_id=project.id,
            connection_id=connection_id,
            name=name.strip(),
            kind=kind,
            physical_ref=physical_ref.strip(),
            config_json=copy.deepcopy(config or {}),
        )
        self.session.add(record)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise DatasetNameConflict(name) from exc
        return self._dataset_view(record)

    def profile_dataset(
        self,
        project_id: uuid.UUID,
        dataset_id: uuid.UUID,
        principal: Principal,
    ) -> DatasetView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        dataset = self._dataset(project, dataset_id)
        connection = self.session.get(Connection, dataset.connection_id)
        if connection is None:
            raise ConnectionNotFound(dataset.connection_id)
        try:
            if connection.type == "rest":
                rows = _rest_rows(connection, dataset)
                columns, primary_keys = _tabular_profile(rows, dataset)
                row_count = len(rows)
            elif connection.type == "csv":
                rows = _csv_rows(connection, dataset)
                columns, primary_keys = _tabular_profile(rows, dataset)
                row_count = len(rows)
            elif connection.type == "postgresql":
                engine = _source_engine(connection)
                try:
                    table = _source_table(engine, dataset)
                    inspector = sqlalchemy_inspect(engine)
                    parsed = _parse_physical_ref(dataset.physical_ref)
                    assert parsed is not None
                    schema, name = parsed
                    columns = [
                        dict(column)
                        for column in inspector.get_columns(name, schema=schema)
                    ]
                    primary_keys = set(
                        inspector.get_pk_constraint(name, schema=schema).get(
                            "constrained_columns"
                        )
                        or []
                    )
                    column_names = [str(column["name"]) for column in columns]
                    selectors: list[Any] = [func.count().label("row_count")]
                    for index, column_name in enumerate(column_names):
                        source_column = table.c.get(column_name)
                        if source_column is None:
                            continue
                        selectors.append(
                            func.count(source_column).label(f"non_null_{index}")
                        )
                        selectors.append(
                            func.count(
                                distinct(cast(source_column, Text))
                            ).label(f"distinct_{index}")
                        )
                    with engine.connect() as source:
                        metrics = source.execute(select(*selectors)).one()._mapping
                    row_count = int(metrics["row_count"] or 0)
                    null_counts: dict[str, int] = {}
                    distinct_counts: dict[str, int] = {}
                    for index, column_name in enumerate(column_names):
                        non_null = metrics.get(f"non_null_{index}")
                        if non_null is None:
                            continue
                        null_counts[column_name] = row_count - int(non_null)
                        distinct_counts[column_name] = int(
                            metrics.get(f"distinct_{index}") or 0
                        )
                    for column in columns:
                        column_name = str(column["name"])
                        column["null_count"] = null_counts.get(column_name, 0)
                        column["distinct_count"] = distinct_counts.get(column_name, 0)
                    if not primary_keys:
                        primary_keys = _suggest_primary_key(
                            column_names,
                            row_count=row_count,
                            null_counts=null_counts,
                            distinct_counts=distinct_counts,
                            dataset=dataset,
                        )
                finally:
                    engine.dispose()
            elif connection.type in PROTOCOL_TYPES:
                adapter = adapter_for_connection(connection)
                metadata_columns = adapter.profile(dataset.physical_ref)
                names = [column.name for column in metadata_columns]
                rows = adapter.read_rows(dataset.physical_ref, names, limit=1000)
                columns, primary_keys = _tabular_profile(rows, dataset)
                metadata_by_name = {column.name: column for column in metadata_columns}
                for column in columns:
                    meta_column = metadata_by_name.get(str(column["name"]))
                    if meta_column is not None and column.get("type") in (None, "unknown"):
                        column["type"] = meta_column.data_type
                    if meta_column is not None and not meta_column.nullable:
                        column["nullable"] = False
                row_count = len(rows)
            else:
                raise DatasetProfileFailed(
                    f"unsupported connection type: {connection.type}"
                )
        except Exception as exc:
            dataset.status = "error"
            dataset.last_error = str(exc)[:2048]
            self.session.commit()
            raise DatasetProfileFailed(str(exc)) from exc

        self.session.execute(delete(DatasetColumn).where(DatasetColumn.dataset_id == dataset.id))
        for ordinal, column in enumerate(columns):
            self.session.add(
                DatasetColumn(
                    dataset_id=dataset.id,
                    name=str(column["name"]),
                    data_type=str(column.get("type", "unknown"))[:80],
                    nullable=bool(column.get("nullable", True)),
                    ordinal=ordinal,
                    is_primary_key=str(column["name"]) in primary_keys,
                    null_count=int(column.get("null_count") or 0),
                    distinct_count=int(column.get("distinct_count") or 0),
                    sample_values=(
                        copy.deepcopy(column.get("samples"))
                        if column.get("samples")
                        else None
                    ),
                )
            )
        dataset.row_count = row_count
        dataset.last_profiled_at = datetime.now(UTC)
        dataset.status = "active"
        dataset.last_error = None
        self.session.commit()
        return self._dataset_view(dataset)

    # ------------------------------------------------------------------
    # Object mappings
    # ------------------------------------------------------------------

    def list_mappings(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        object_type: str | None = None,
    ) -> tuple[ObjectMappingView, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        statement = select(ObjectMapping).where(ObjectMapping.project_id == project.id)
        if object_type is not None:
            statement = statement.where(ObjectMapping.object_type == object_type)
        rows = self.session.scalars(statement.order_by(ObjectMapping.name.asc()))
        return tuple(self._mapping_view(row) for row in rows)

    def get_mapping(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
    ) -> ObjectMappingView:
        require_role(principal, MEMBER_ROLES)
        mapping = self._mapping(mapping_id)
        self._project(mapping.project_id, principal)
        return self._mapping_view(mapping)

    def create_mapping(
        self,
        project_id: uuid.UUID,
        payload: dict[str, Any],
        principal: Principal,
    ) -> ObjectMappingView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        version = self._require_published(project.id)
        object_type = str(payload.get("objectType") or "").strip()
        type_index = self._object_type_index(version, object_type)
        dataset = self._dataset(project, _uuid_value(payload.get("datasetId"), "datasetId"))

        mapping = ObjectMapping(
            tenant_id=project.tenant_id,
            project_id=project.id,
            dataset_id=dataset.id,
            name=str(payload.get("name") or f"{object_type} sync"),
            object_type=object_type,
            mode=_literal(payload.get("mode") or "full", "mode", {"full", "incremental"}),
            key_column=str(payload.get("keyColumn") or ""),
            watermark_column=_optional_text(payload.get("watermarkColumn")),
            tombstone_column=_optional_text(payload.get("tombstoneColumn")),
            batch_size=_positive_int(payload.get("batchSize"), 1000),
            conflict_policy=str(payload.get("conflictPolicy") or "source_wins"),
        )
        schedule = _literal(payload.get("schedule") or "manual", "schedule", set(_SCHEDULES))
        schedule_enabled = bool(payload.get("scheduleEnabled")) and schedule != "manual"
        mapping.schedule = schedule
        mapping.schedule_enabled = schedule_enabled
        mapping.next_run_at = _next_run_at(schedule, schedule_enabled, datetime.now(UTC))
        try:
            self.session.add(mapping)
            self.session.flush()
            self._replace_mapping_children(mapping, payload, type_index, dataset)
            issues = self._validate_mapping(mapping, project, version)
            if issues:
                raise MappingInvalid(issues)
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ObjectMappingConflict(object_type) from exc
        except Exception:
            self.session.rollback()
            raise
        return self._mapping_view(mapping)

    def update_mapping(
        self,
        mapping_id: uuid.UUID,
        payload: dict[str, Any],
        principal: Principal,
    ) -> ObjectMappingView:
        require_role(principal, BUILDER_ROLES)
        mapping = self._mapping(mapping_id)
        project = self._active_project(mapping.project_id, principal)
        version = self._require_published(project.id)
        object_type = str(payload.get("objectType") or mapping.object_type).strip()
        type_index = self._object_type_index(version, object_type)
        dataset = self._dataset(
            project,
            _uuid_value(payload.get("datasetId") or mapping.dataset_id, "datasetId"),
        )
        mapping.name = str(payload.get("name") or mapping.name)
        mapping.object_type = object_type
        mapping.dataset_id = dataset.id
        mapping.mode = _literal(payload.get("mode") or mapping.mode, "mode", {"full", "incremental"})
        mapping.key_column = str(payload.get("keyColumn") or mapping.key_column)
        mapping.watermark_column = _optional_text(
            payload.get("watermarkColumn", mapping.watermark_column)
        )
        mapping.tombstone_column = _optional_text(
            payload.get("tombstoneColumn", mapping.tombstone_column)
        )
        mapping.batch_size = _positive_int(payload.get("batchSize"), mapping.batch_size)
        mapping.conflict_policy = str(payload.get("conflictPolicy") or mapping.conflict_policy)
        schedule = _literal(payload.get("schedule") or mapping.schedule, "schedule", set(_SCHEDULES))
        schedule_enabled = bool(payload.get("scheduleEnabled", mapping.schedule_enabled)) and (
            schedule != "manual"
        )
        if schedule != mapping.schedule or schedule_enabled != mapping.schedule_enabled:
            mapping.next_run_at = _next_run_at(schedule, schedule_enabled, datetime.now(UTC))
        mapping.schedule = schedule
        mapping.schedule_enabled = schedule_enabled
        try:
            self._replace_mapping_children(mapping, payload, type_index, dataset)
            issues = self._validate_mapping(mapping, project, version)
            if issues:
                raise MappingInvalid(issues)
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise
        return self._mapping_view(mapping)

    def validate_mapping(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
    ) -> MappingValidationView:
        require_role(principal, MEMBER_ROLES)
        mapping = self._mapping(mapping_id)
        project = self._project(mapping.project_id, principal)
        version = self._require_published(project.id)
        issues = self._validate_mapping(mapping, project, version)
        return MappingValidationView(
            mapping_id=mapping.id,
            ok=not issues,
            issues=tuple(issues),
        )

    def preview_mapping(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 10,
    ) -> MappingPreviewView:
        require_role(principal, BUILDER_ROLES)
        mapping, project, version, type_index, dataset, connection, properties, links = (
            self._mapping_context(mapping_id, principal)
        )
        issues = self._validate_mapping(mapping, project, version)
        if issues:
            raise MappingInvalid(issues)
        rows = self._read_rows(mapping, dataset, connection, limit=limit)
        preview_rows: list[PreviewRowView] = []
        shared_types = shared_types_for(version)
        config = type_index.config_json
        for row_number, row in enumerate(rows, start=1):
            transformed, row_issues, tombstone, primary_key = self._transform_row(
                row,
                properties,
                config,
                shared_types,
                mapping.tombstone_column,
            )
            preview_rows.append(
                PreviewRowView(
                    row_number=row_number,
                    primary_key=primary_key,
                    data=transformed,
                    tombstone=tombstone,
                    issues=tuple(row_issues),
                )
            )
        return MappingPreviewView(mapping_id=mapping.id, rows=tuple(preview_rows))

    # ------------------------------------------------------------------
    # Sync
    # ------------------------------------------------------------------

    def sync_mapping(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
        *,
        mode: str | None = None,
        max_rows: int = _DEFAULT_MAX_ROWS,
        trigger: str = "manual",
        attempt: int = 1,
        retry_of: uuid.UUID | None = None,
        job_id: uuid.UUID | None = None,
    ) -> SyncRunView:
        require_role(principal, BUILDER_ROLES)
        resolved_trigger = _literal(
            trigger, "trigger", {"manual", "scheduled", "retry"}
        )
        # Serialize start attempts for one mapping so scheduled and manual runs
        # cannot overlap and double-write the same objects.
        self.session.execute(
            select(ObjectMapping.id).where(ObjectMapping.id == mapping_id).with_for_update()
        )
        running = self.session.scalar(
            select(SyncRun.id)
            .where(SyncRun.mapping_id == mapping_id, SyncRun.status == "running")
            .limit(1)
        )
        if running is not None:
            self.session.rollback()
            raise SyncAlreadyRunning(mapping_id)
        mapping, project, version, type_index, dataset, connection, properties, links = (
            self._mapping_context(mapping_id, principal)
        )
        issues = self._validate_mapping(mapping, project, version)
        if issues:
            raise MappingInvalid(issues)
        resolved_mode = _literal(mode or mapping.mode, "mode", {"full", "incremental"})
        if resolved_mode == "incremental" and not mapping.watermark_column:
            raise MappingInvalid(
                [_issuer("watermarkColumn", "WATERMARK_REQUIRED", "incremental sync needs a watermark")]
            )

        run = SyncRun(
            tenant_id=mapping.tenant_id,
            project_id=mapping.project_id,
            mapping_id=mapping.id,
            mode=resolved_mode,
            status="running",
            watermark_before=mapping.last_watermark,
            stats_json={},
            trigger_type=resolved_trigger,
            attempt=max(1, attempt),
            retry_of=retry_of,
            job_id=job_id,
            started_at=datetime.now(UTC),
        )
        self.session.add(run)
        self.session.commit()
        run_id = run.id
        persisted_run = self.session.get(SyncRun, run_id)
        assert persisted_run is not None
        run = persisted_run

        try:
            rows = self._read_rows(
                mapping,
                dataset,
                connection,
                limit=max_rows,
                mode=resolved_mode,
            )
            stats = _SyncStats(read=len(rows))
            config = type_index.config_json
            shared_types = shared_types_for(version)
            seen: dict[str, ObjectRecord] = {}
            tombstoned_ids: list[uuid.UUID] = []

            for row_number, row in enumerate(rows, start=1):
                transformed, row_issues, tombstone, primary_key = self._transform_row(
                    row,
                    properties,
                    config,
                    shared_types,
                    mapping.tombstone_column,
                )
                if row_issues:
                    stats.errors += 1
                    for issue in row_issues:
                        self.session.add(
                            _row_error(
                                run,
                                row_number=row_number,
                                primary_key=primary_key,
                                code=str(issue.get("code", "ROW_INVALID")),
                                message=str(issue.get("message", "row is invalid")),
                                column=_issue_column(issue, properties),
                                property_name=_issue_property(issue),
                                raw_value=issue.get("rawValue"),
                            )
                        )
                    continue
                if primary_key is None:
                    stats.errors += 1
                    self.session.add(
                        _row_error(
                            run,
                            row_number=row_number,
                            primary_key=None,
                            code="KEY_REQUIRED",
                            message="the source row has no primary key value",
                            column=mapping.key_column,
                        )
                    )
                    continue

                record = seen.get(primary_key)
                if record is None:
                    record = self.session.scalar(
                        select(ObjectRecord).where(
                            ObjectRecord.project_id == mapping.project_id,
                            ObjectRecord.object_type == mapping.object_type,
                            ObjectRecord.primary_key == primary_key,
                        )
                    )
                if tombstone:
                    if record is not None and record.deleted_at is None:
                        self._soft_delete(record, run, row_number, principal, config)
                        tombstoned_ids.append(record.id)
                        stats.deleted += 1
                    else:
                        stats.skipped += 1
                    if record is not None:
                        seen[primary_key] = record
                    continue

                if record is None:
                    record = self._create_from_row(
                        run,
                        project,
                        mapping,
                        config,
                        shared_types,
                        transformed,
                        primary_key,
                        row_number,
                        principal,
                        quality_rules=quality_rules_for(version),
                    )
                    if record is None:
                        stats.errors += 1
                        continue
                    seen[primary_key] = record
                    stats.created += 1
                    continue

                seen[primary_key] = record
                outcome = self._update_from_row(
                    record,
                    run,
                    row_number,
                    transformed,
                    primary_key,
                    principal,
                    config,
                    shared_types,
                    quality_rules=quality_rules_for(version),
                )
                if outcome is None:
                    stats.errors += 1
                elif outcome:
                    stats.updated += 1
                else:
                    stats.skipped += 1

            self.session.flush()
            if links:
                link_stats = self._materialize_links(
                    mapping,
                    project,
                    version,
                    links,
                    tombstoned_ids,
                )
                stats.links_created += link_stats[0]
                stats.links_deleted += link_stats[1]

            now = datetime.now(UTC)
            watermark_after = None
            if resolved_mode == "incremental" and mapping.watermark_column and rows:
                values = [row.get(mapping.watermark_column) for row in rows]
                values = [value for value in values if value is not None]
                if values:
                    if connection.type in {"rest", "csv", *PROTOCOL_TYPES}:
                        watermark_after = _serialized_watermark_text(
                            max(values, key=_serialized_watermark_key)
                        )
                    else:
                        watermark_after = _watermark_text(
                            max(values, key=_watermark_sort_key)
                        )
            if stats.errors:
                # A partial run must not claim a watermark: the persisted
                # mapping watermark stays put so failed rows are retried.
                watermark_after = None

            finished = self.session.get(SyncRun, run_id)
            assert finished is not None
            finished.status = "partial" if stats.errors else "succeeded"
            finished.stats_json = stats.to_dict()
            finished.finished_at = now
            finished.watermark_after = watermark_after
            mapping.last_synced_at = now
            mapping.last_run_id = run_id
            mapping.status = "active"
            if stats.errors == 0 and resolved_mode == "incremental" and watermark_after is not None:
                mapping.last_watermark = watermark_after
            self.session.add(
                AuditEvent(
                    tenant_id=mapping.tenant_id,
                    project_id=mapping.project_id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    grant_id=principal.grant_id,
                    event_type="sync.completed",
                    resource_type="object_mapping",
                    resource_id=str(mapping.id),
                    after={"runId": str(run_id), "stats": stats.to_dict()},
                    event_metadata={
                        "objectType": mapping.object_type,
                        "datasetId": str(mapping.dataset_id),
                        "mode": resolved_mode,
                    },
                )
            )
            enqueue_semantic_reindex(self.session, mapping.project_id, mapping.object_type)
            self.session.commit()
            return SyncRunView.from_record(finished)
        except Exception as exc:
            self.session.rollback()
            failed = self.session.get(SyncRun, run_id)
            if failed is not None:
                failed.status = "failed"
                failed.error = str(exc)[:2048]
                failed.finished_at = datetime.now(UTC)
                self.session.commit()
                failed_project = self.session.get(Project, failed.project_id)
                failed_mapping = self.session.get(ObjectMapping, failed.mapping_id)
                if failed_project is not None and failed_mapping is not None:
                    try:
                        notify_sync_failed(
                            self.session,
                            failed_project,
                            failed,
                            object_type=failed_mapping.object_type,
                            error=str(exc),
                        )
                        self.session.commit()
                    except Exception:  # notification must not mask the sync error
                        self.session.rollback()
            raise SyncFailed(run_id, str(exc)) from exc

    def rematerialize_links(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> LinkMaterializationView:
        """Reconcile links for every mapping after object types have synced.

        Parent-to-child links are declared on the parent mapping, so they often
        cannot materialize until the child object type has been synchronized.
        The demo importer calls this once after all mappings finish.
        """

        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        version = self._require_published(project.id)
        mappings = list(
            self.session.scalars(
                select(ObjectMapping)
                .where(ObjectMapping.project_id == project.id)
                .order_by(ObjectMapping.object_type.asc())
            )
        )
        created = 0
        deleted = 0
        touched = 0
        for mapping in mappings:
            links = self._link_rows(mapping.id)
            if not links:
                continue
            touched += 1
            mapping_created, mapping_deleted = self._materialize_links(
                mapping,
                project,
                version,
                links,
                [],
            )
            created += mapping_created
            deleted += mapping_deleted
        self.session.commit()
        return LinkMaterializationView(
            project_id=project.id,
            mappings=touched,
            created=created,
            deleted=deleted,
        )

    def list_runs(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> SyncPage:
        require_role(principal, MEMBER_ROLES)
        mapping = self._mapping(mapping_id)
        self._project(mapping.project_id, principal)
        _validate_page(limit, offset)
        total = self.session.scalar(
            select(func.count()).select_from(SyncRun).where(SyncRun.mapping_id == mapping.id)
        )
        rows = self.session.scalars(
            select(SyncRun)
            .where(SyncRun.mapping_id == mapping.id)
            .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return SyncPage(
            items=tuple(SyncRunView.from_record(row) for row in rows),
            total=int(total or 0),
            limit=limit,
            offset=offset,
        )

    def get_run(
        self,
        run_id: uuid.UUID,
        principal: Principal,
    ) -> SyncRunView:
        require_role(principal, MEMBER_ROLES)
        run = self.session.get(SyncRun, run_id)
        if run is None:
            raise SyncRunNotFound(run_id)
        self._project(run.project_id, principal)
        return SyncRunView.from_record(run)

    def list_failures(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        project_id: uuid.UUID | None = None,
        mapping_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[tuple[SyncFailureView, ...], int]:
        """Tenant-wide failed sync runs with mapping/connection context."""

        require_role(principal, MEMBER_ROLES)
        if principal.tenant_id is not None and principal.tenant_id != tenant_id:
            raise SyncTenantNotFound(tenant_id)
        filters = [SyncRun.status == "failed", ObjectMapping.tenant_id == tenant_id]
        if project_id is not None:
            filters.append(SyncRun.project_id == project_id)
        if mapping_id is not None:
            filters.append(SyncRun.mapping_id == mapping_id)
        statement = (
            select(SyncRun, ObjectMapping, Dataset, Connection, Project)
            .join(ObjectMapping, SyncRun.mapping_id == ObjectMapping.id)
            .join(Dataset, ObjectMapping.dataset_id == Dataset.id)
            .join(Connection, Dataset.connection_id == Connection.id)
            .join(Project, SyncRun.project_id == Project.id)
            .where(*filters)
            .order_by(SyncRun.started_at.desc(), SyncRun.id.desc())
        )
        rows = self.session.execute(statement.limit(limit).offset(offset)).all()
        views = tuple(
            SyncFailureView(
                run=SyncRunView.from_record(run),
                project_name=project.name,
                mapping_name=mapping.name,
                object_type=mapping.object_type,
                connection_name=connection.name,
                error_count=int(
                    self.session.scalar(
                        select(func.count()).select_from(SyncError).where(SyncError.run_id == run.id)
                    )
                    or 0
                ),
            )
            for run, mapping, _dataset, connection, project in rows
        )
        total = int(
            self.session.scalar(
                select(func.count())
                .select_from(SyncRun)
                .join(ObjectMapping, SyncRun.mapping_id == ObjectMapping.id)
                .where(*filters)
            )
            or 0
        )
        return views, total

    def retry_failed_run(
        self,
        run_id: uuid.UUID,
        principal: Principal,
    ) -> SyncRunView:
        require_role(principal, BUILDER_ROLES)
        run = self.session.get(SyncRun, run_id)
        if run is None:
            raise SyncRunNotFound(run_id)
        if run.status != "failed":
            raise IntegrationServiceError(
                "only failed sync runs can be retried",
                details=[{"syncRunId": str(run_id), "status": run.status}],
            )
        self._project(run.project_id, principal)
        return self.sync_mapping(
            run.mapping_id,
            principal,
            mode=run.mode,
            trigger="retry",
            attempt=run.attempt + 1,
            retry_of=run.id,
        )

    def list_errors(
        self,
        run_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[SyncErrorView, ...]:
        require_role(principal, MEMBER_ROLES)
        run = self.session.get(SyncRun, run_id)
        if run is None:
            raise SyncRunNotFound(run_id)
        self._project(run.project_id, principal)
        _validate_page(limit, offset)
        rows = self.session.scalars(
            select(SyncError)
            .where(SyncError.run_id == run.id)
            .order_by(SyncError.row_number.asc(), SyncError.id.asc())
            .limit(limit)
            .offset(offset)
        )
        return tuple(SyncErrorView.from_record(row) for row in rows)

    # ------------------------------------------------------------------
    # Lineage
    # ------------------------------------------------------------------

    def lineage(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> LineageView:
        """Return the source-to-ontology graph for one project.

        The graph is derived from live records: a connection owns datasets, a
        dataset can back several object mappings, and published actions that
        target a mapped object type are attached to it.
        """

        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)

        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == "published",
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        object_types = (
            tuple(
                self.session.scalars(
                    select(ObjectTypeIndex)
                    .where(ObjectTypeIndex.version_id == version.id)
                    .order_by(ObjectTypeIndex.api_name)
                )
            )
            if version is not None
            else ()
        )
        actions = (
            tuple(
                self.session.scalars(
                    select(ActionTypeIndex)
                    .where(ActionTypeIndex.version_id == version.id)
                    .order_by(ActionTypeIndex.api_name)
                )
            )
            if version is not None
            else ()
        )

        connections = tuple(
            self.session.scalars(
                select(Connection)
                .where(Connection.project_id == project.id)
                .order_by(Connection.name.asc())
            )
        )
        datasets = tuple(
            self.session.scalars(
                select(Dataset)
                .where(Dataset.project_id == project.id)
                .order_by(Dataset.name.asc())
            )
        )
        mappings = tuple(
            self.session.scalars(
                select(ObjectMapping)
                .where(ObjectMapping.project_id == project.id)
                .order_by(ObjectMapping.object_type.asc())
            )
        )

        dataset_ids = [dataset.id for dataset in datasets]
        mapping_ids = [mapping.id for mapping in mappings]
        last_run_ids = [mapping.last_run_id for mapping in mappings if mapping.last_run_id]

        column_counts: dict[uuid.UUID, int] = {}
        if dataset_ids:
            column_counts = {
                dataset_id: int(count)
                for dataset_id, count in self.session.execute(
                    select(DatasetColumn.dataset_id, func.count())
                    .where(DatasetColumn.dataset_id.in_(dataset_ids))
                    .group_by(DatasetColumn.dataset_id)
                )
            }
        property_counts: dict[uuid.UUID, int] = {}
        link_counts: dict[uuid.UUID, int] = {}
        if mapping_ids:
            property_counts = {
                mapping_id: int(count)
                for mapping_id, count in self.session.execute(
                    select(PropertyMapping.mapping_id, func.count())
                    .where(PropertyMapping.mapping_id.in_(mapping_ids))
                    .group_by(PropertyMapping.mapping_id)
                )
            }
            link_counts = {
                mapping_id: int(count)
                for mapping_id, count in self.session.execute(
                    select(LinkMapping.mapping_id, func.count())
                    .where(LinkMapping.mapping_id.in_(mapping_ids))
                    .group_by(LinkMapping.mapping_id)
                )
            }
        run_status: dict[uuid.UUID, str] = {}
        if last_run_ids:
            run_status = {
                run_id: status
                for run_id, status in self.session.execute(
                    select(SyncRun.id, SyncRun.status).where(SyncRun.id.in_(last_run_ids))
                )
            }
        object_counts = {
            object_type: int(count)
            for object_type, count in self.session.execute(
                select(ObjectRecord.object_type, func.count())
                .where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.deleted_at.is_(None),
                )
                .group_by(ObjectRecord.object_type)
            )
        }

        type_by_name = {row.api_name: row for row in object_types}
        actions_by_target: dict[str, list[LineageActionView]] = {}
        for action in actions:
            view = LineageActionView.from_record(action)
            if view.target_object_type:
                actions_by_target.setdefault(view.target_object_type, []).append(view)

        mapped_types = {mapping.object_type for mapping in mappings}
        object_types_by_dataset: dict[uuid.UUID, list[LineageObjectTypeView]] = {}
        for mapping in mappings:
            index = type_by_name.get(mapping.object_type)
            object_types_by_dataset.setdefault(mapping.dataset_id, []).append(
                LineageObjectTypeView(
                    api_name=mapping.object_type,
                    display_name=(
                        str(index.config_json.get("displayName") or index.api_name)
                        if index is not None
                        else mapping.object_type
                    ),
                    primary_key=index.primary_key if index is not None else "",
                    mapping_id=mapping.id,
                    mode=mapping.mode,
                    schedule=mapping.schedule,
                    schedule_enabled=mapping.schedule_enabled,
                    last_synced_at=_to_utc(mapping.last_synced_at),
                    last_run_status=(
                        run_status.get(mapping.last_run_id)
                        if mapping.last_run_id is not None
                        else None
                    ),
                    object_count=object_counts.get(mapping.object_type, 0),
                    property_count=property_counts.get(mapping.id, 0),
                    link_count=link_counts.get(mapping.id, 0),
                    action_types=tuple(actions_by_target.get(mapping.object_type, ())),
                )
            )

        datasets_by_connection: dict[uuid.UUID, list[LineageDatasetView]] = {}
        for dataset in datasets:
            datasets_by_connection.setdefault(dataset.connection_id, []).append(
                LineageDatasetView(
                    id=dataset.id,
                    name=dataset.name,
                    connection_id=dataset.connection_id,
                    kind=dataset.kind,
                    physical_ref=dataset.physical_ref,
                    status=dataset.status,
                    row_count=dataset.row_count,
                    last_profiled_at=_to_utc(dataset.last_profiled_at),
                    column_count=column_counts.get(dataset.id, 0),
                    object_types=tuple(object_types_by_dataset.get(dataset.id, ())),
                )
            )

        connection_views = tuple(
            LineageConnectionView(
                id=connection.id,
                name=connection.name,
                type=connection.type,
                status=connection.status,
                last_tested_at=_to_utc(connection.last_tested_at),
                last_error=connection.last_error,
                datasets=tuple(datasets_by_connection.get(connection.id, ())),
            )
            for connection in connections
        )
        unmapped = tuple(
            LineageUnmappedObjectTypeView(
                api_name=index.api_name,
                display_name=str(index.config_json.get("displayName") or index.api_name),
                primary_key=index.primary_key,
            )
            for index in object_types
            if index.api_name not in mapped_types
        )
        return LineageView(
            connections=connection_views,
            unmapped_object_types=unmapped,
            action_count=sum(
                len(items)
                for target, items in actions_by_target.items()
                if target in mapped_types
            ),
            object_type_count=len(object_types),
        )

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------

    def schedule_due(
        self,
        *,
        now: datetime | None = None,
        limit: int = 50,
    ) -> list[uuid.UUID]:
        """Queue sync jobs for enabled mappings whose next run is due.

        Intended for the background worker. Each mapping gets at most one
        pending/running job; ``next_run_at`` is advanced on every tick so a
        second tick in the same interval is a no-op.
        """

        moment = now or datetime.now(UTC)
        mappings = self.session.scalars(
            select(ObjectMapping)
            .where(
                ObjectMapping.schedule_enabled.is_(True),
                ObjectMapping.schedule != "manual",
                ObjectMapping.next_run_at.is_not(None),
                ObjectMapping.next_run_at <= moment,
            )
            .order_by(ObjectMapping.next_run_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        ).all()
        queued: list[uuid.UUID] = []
        for mapping in mappings:
            duplicate = self.session.scalar(
                select(JobQueue.id)
                .where(
                    JobQueue.type == _SYNC_JOB_TYPE,
                    JobQueue.status.in_(("pending", "running")),
                    JobQueue.payload["mappingId"].astext == str(mapping.id),
                )
                .limit(1)
            )
            if duplicate is None:
                job = JobQueue(
                    type=_SYNC_JOB_TYPE,
                    payload={
                        "mappingId": str(mapping.id),
                        "mode": mapping.mode,
                        "trigger": "scheduled",
                    },
                    available_at=moment,
                )
                self.session.add(job)
                self.session.flush()
                job.payload = {**job.payload, "jobId": str(job.id)}
                queued.append(job.id)
            mapping.last_scheduled_at = moment
            mapping.next_run_at = _next_run_at(mapping.schedule, True, moment)
        self.session.commit()
        return queued

    # ------------------------------------------------------------------
    # Mapping internals
    # ------------------------------------------------------------------

    def _mapping_context(
        self,
        mapping_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[
        ObjectMapping,
        Project,
        OntologyVersion,
        ObjectTypeIndex,
        Dataset,
        Connection,
        tuple[PropertyMapping, ...],
        tuple[LinkMapping, ...],
    ]:
        mapping = self._mapping(mapping_id)
        project = self._project(mapping.project_id, principal)
        version = self._require_published(project.id)
        type_index = self._object_type_index(version, mapping.object_type)
        dataset = self._dataset(project, mapping.dataset_id)
        connection = self.session.get(Connection, dataset.connection_id)
        if connection is None:
            raise ConnectionNotFound(dataset.connection_id)
        properties = self._property_rows(mapping.id)
        links = self._link_rows(mapping.id)
        return mapping, project, version, type_index, dataset, connection, properties, links

    def _replace_mapping_children(
        self,
        mapping: ObjectMapping,
        payload: dict[str, Any],
        type_index: ObjectTypeIndex,
        dataset: Dataset,
    ) -> None:
        self.session.execute(
            delete(PropertyMapping).where(PropertyMapping.mapping_id == mapping.id)
        )
        self.session.execute(delete(LinkMapping).where(LinkMapping.mapping_id == mapping.id))
        columns = {
            column.name
            for column in self.session.scalars(
                select(DatasetColumn).where(DatasetColumn.dataset_id == dataset.id)
            )
        }
        config_properties = property_map(type_index.config_json)
        raw_properties = payload.get("properties")
        if raw_properties is None:
            raw_properties = [
                {"propertyName": name, "columnName": name}
                for name in config_properties
                if name in columns
            ]
        if not isinstance(raw_properties, list):
            raise MappingInvalid(
                [_issuer("properties", "INVALID_MAPPING", "properties must be a list")]
            )
        for item in raw_properties:
            if not isinstance(item, dict):
                raise MappingInvalid(
                    [_issuer("properties", "INVALID_MAPPING", "property mapping must be an object")]
                )
            self.session.add(
                PropertyMapping(
                    mapping_id=mapping.id,
                    property_name=str(item.get("propertyName") or ""),
                    column_name=_optional_text(item.get("columnName")),
                    expression=_optional_text(item.get("expression")),
                    transform_json=copy.deepcopy(item.get("transform") or {}),
                    default_value=copy.deepcopy(item.get("defaultValue")),
                )
            )
        raw_links = payload.get("links") or []
        if not isinstance(raw_links, list):
            raise MappingInvalid([_issuer("links", "INVALID_MAPPING", "links must be a list")])
        for item in raw_links:
            if not isinstance(item, dict):
                raise MappingInvalid(
                    [_issuer("links", "INVALID_MAPPING", "link mapping must be an object")]
                )
            self.session.add(
                LinkMapping(
                    mapping_id=mapping.id,
                    link_type=str(item.get("linkType") or ""),
                    from_property=str(item.get("fromProperty") or ""),
                    to_property=_optional_text(item.get("toProperty")),
                )
            )
        self.session.flush()

    def _validate_mapping(
        self,
        mapping: ObjectMapping,
        project: Project,
        version: OntologyVersion,
    ) -> list[dict[str, Any]]:
        issues: list[dict[str, Any]] = []
        if mapping.project_id != project.id:
            issues.append(_issuer("project", "PROJECT_MISMATCH", "mapping belongs to another project"))
            return issues
        try:
            type_index = self._object_type_index(version, mapping.object_type)
        except ObjectTypeNotFound:
            return [
                _issuer(
                    "objectType",
                    "OBJECT_TYPE_NOT_FOUND",
                    f"object type is not in the published ontology: {mapping.object_type}",
                )
            ]
        dataset = self.session.get(Dataset, mapping.dataset_id)
        if dataset is None or dataset.project_id != project.id:
            return [
                _issuer("datasetId", "DATASET_NOT_FOUND", "dataset is not in this project")
            ]
        config = type_index.config_json
        properties = property_map(config)
        columns = {
            column.name: column
            for column in self.session.scalars(
                select(DatasetColumn).where(DatasetColumn.dataset_id == dataset.id)
            )
        }
        if not columns:
            issues.append(
                _issuer(
                    "datasetId",
                    "DATASET_NOT_PROFILED",
                    "profile the dataset before validating its mapping",
                )
            )
        if mapping.mode not in {"full", "incremental"}:
            issues.append(_issuer("mode", "INVALID_MODE", "mode must be full or incremental"))
        if mapping.mode == "incremental" and not mapping.watermark_column:
            issues.append(
                _issuer(
                    "watermarkColumn",
                    "WATERMARK_REQUIRED",
                    "incremental sync needs a watermark column",
                )
            )
        cdc_config = dataset.config_json.get("cdc") if dataset else None
        if isinstance(cdc_config, dict) and not mapping.tombstone_column:
            issues.append(
                _issuer(
                    "tombstoneColumn",
                    "CDC_TOMBSTONE_REQUIRED",
                    "CDC changelog mappings need a tombstone column for delete events",
                )
            )
        for path, column in (
            ("keyColumn", mapping.key_column),
            ("watermarkColumn", mapping.watermark_column),
            ("tombstoneColumn", mapping.tombstone_column),
        ):
            if column and columns and column not in columns:
                issues.append(
                    _issuer(path, "COLUMN_NOT_FOUND", f"dataset column not found: {column}")
                )
        primary_key = str(config.get("primaryKey") or type_index.primary_key)
        title_key = str(config.get("titleKey") or "")
        rows = self._property_rows(mapping.id)
        mapped = {row.property_name: row for row in rows}
        if not mapped:
            issues.append(
                _issuer("properties", "PROPERTIES_REQUIRED", "at least the primary key must be mapped")
            )
        for row in rows:
            path = f"properties.{row.property_name or '<empty>'}"
            if row.property_name not in properties:
                issues.append(
                    _issuer(
                        path,
                        "PROPERTY_NOT_FOUND",
                        f"object property not found: {row.property_name}",
                    )
                )
                continue
            if row.expression is not None:
                issues.append(
                    _issuer(
                        path,
                        "EXPRESSION_UNSUPPORTED",
                        "expressions are reserved for a later milestone; map a column instead",
                    )
                )
            if row.column_name is None:
                if row.default_value is None:
                    issues.append(
                        _issuer(
                            path,
                            "COLUMN_REQUIRED",
                            "map a column or provide a defaultValue",
                        )
                    )
            elif columns and row.column_name not in columns:
                issues.append(
                    _issuer(
                        path,
                        "COLUMN_NOT_FOUND",
                        f"dataset column not found: {row.column_name}",
                    )
                )
            transform = row.transform_json if isinstance(row.transform_json, dict) else {}
            kind = transform.get("kind")
            if kind is not None and kind not in _TRANSFORM_KINDS:
                issues.append(
                    _issuer(path, "UNKNOWN_TRANSFORM", f"unsupported transform kind: {kind}")
                )
            if kind == "enum" and not isinstance(transform.get("mapping"), dict):
                issues.append(
                    _issuer(
                        path,
                        "ENUM_MAPPING_REQUIRED",
                        "enum transform needs a mapping object",
                    )
                )
        key_mapping = mapped.get(primary_key)
        if key_mapping is None:
            issues.append(
                _issuer(
                    f"properties.{primary_key}",
                    "PRIMARY_KEY_NOT_MAPPED",
                    "the object primary key must be mapped",
                )
            )
        elif key_mapping.column_name != mapping.key_column:
            issues.append(
                _issuer(
                    "keyColumn",
                    "KEY_COLUMN_MISMATCH",
                    f"keyColumn must equal the primary key mapping column ({key_mapping.column_name})",
                )
            )
        if title_key and title_key not in mapped:
            issues.append(
                _issuer(
                    f"properties.{title_key}",
                    "TITLE_NOT_MAPPED",
                    "the object title property must be mapped",
                )
            )
        for name, config_property in properties.items():
            if not config_property.get("required"):
                continue
            mapping_row = mapped.get(name)
            if (
                mapping_row is None
                or (mapping_row.column_name is None and mapping_row.default_value is None)
            ) and "default" not in config_property:
                issues.append(
                    _issuer(
                        f"properties.{name}",
                        "REQUIRED_PROPERTY_NOT_MAPPED",
                        "required property needs a column mapping or default value",
                    )
                )
        for link in self._link_rows(mapping.id):
            path = f"links.{link.link_type or '<empty>'}"
            link_index = self.session.scalar(
                select(LinkTypeIndex).where(
                    LinkTypeIndex.version_id == version.id,
                    LinkTypeIndex.api_name == link.link_type,
                )
            )
            if link_index is None:
                issues.append(
                    _issuer(path, "LINK_TYPE_NOT_FOUND", f"link type not found: {link.link_type}")
                )
                continue
            if link_index.from_type != mapping.object_type:
                issues.append(
                    _issuer(
                        path,
                        "LINK_DIRECTION_UNSUPPORTED",
                        "map the link from its source object type; incoming links are derived",
                    )
                )
                continue
            if link.from_property not in properties:
                issues.append(
                    _issuer(
                        path,
                        "LINK_PROPERTY_NOT_FOUND",
                        f"source property not found: {link.from_property}",
                    )
                )
            target_config = self.session.scalar(
                select(ObjectTypeIndex).where(
                    ObjectTypeIndex.version_id == version.id,
                    ObjectTypeIndex.api_name == link_index.to_type,
                )
            )
            target_pk = (
                link.to_property
                or (target_config.primary_key if target_config is not None else None)
            )
            if target_config is None or not target_pk:
                issues.append(
                    _issuer(path, "LINK_TARGET_NOT_FOUND", "link target object type is not published")
                )
            elif target_pk not in property_map(target_config.config_json):
                issues.append(
                    _issuer(
                        path,
                        "LINK_TARGET_PROPERTY_NOT_FOUND",
                        f"target property not found: {target_pk}",
                    )
                )
        return issues

    def _read_rows(
        self,
        mapping: ObjectMapping,
        dataset: Dataset,
        connection: Connection,
        *,
        limit: int,
        mode: str | None = None,
    ) -> list[dict[str, Any]]:
        resolved_mode = mode or mapping.mode
        if connection.type in PROTOCOL_TYPES:
            adapter = adapter_for_connection(connection)
            properties = self._property_rows(mapping.id)
            protocol_needed = [mapping.key_column]
            protocol_needed.extend(
                row.column_name for row in properties if row.column_name is not None
            )
            if mapping.watermark_column:
                protocol_needed.append(mapping.watermark_column)
            if mapping.tombstone_column:
                protocol_needed.append(mapping.tombstone_column)
            cdc_config = dataset.config_json.get("cdc")
            if isinstance(cdc_config, dict):
                delete_column = cdc_config.get("deleteColumn")
                if isinstance(delete_column, str) and delete_column:
                    protocol_needed.append(delete_column)
            columns: list[str] = []
            for name in protocol_needed:
                if name and name not in columns:
                    columns.append(name)
            rows = adapter.read_rows(
                dataset.physical_ref,
                columns,
                watermark_column=mapping.watermark_column
                if resolved_mode == "incremental"
                else None,
                watermark=mapping.last_watermark if resolved_mode == "incremental" else None,
                limit=limit,
            )
            return _apply_changelog(rows, cdc_config, mapping)
        if connection.type in {"rest", "csv"}:
            if connection.type == "rest":
                query: dict[str, Any] = {}
                watermark_param = dataset.config_json.get(
                    "watermarkParam"
                ) or dataset.config_json.get("watermark_param")
                if (
                    resolved_mode == "incremental"
                    and mapping.watermark_column
                    and mapping.last_watermark
                    and isinstance(watermark_param, str)
                    and watermark_param.strip()
                ):
                    query[watermark_param.strip()] = mapping.last_watermark
                rows = _rest_rows(connection, dataset, params=query)
            else:
                rows = _csv_rows(connection, dataset)
            watermark_column = mapping.watermark_column
            if (
                resolved_mode == "incremental"
                and watermark_column
                and mapping.last_watermark
            ):
                threshold = _serialized_watermark_key(mapping.last_watermark)
                rows = [
                    row
                    for row in rows
                    if row.get(watermark_column) is not None
                    and _serialized_watermark_key(row.get(watermark_column)) > threshold
                ]
            if watermark_column:
                rows.sort(
                    key=lambda row: (
                        _serialized_watermark_key(row.get(watermark_column)),
                        str(row.get(mapping.key_column) or ""),
                    )
                )
            else:
                rows.sort(key=lambda row: str(row.get(mapping.key_column) or ""))
            rows = _apply_changelog(rows, dataset.config_json.get("cdc"), mapping)
            return rows[:limit]

        engine = _source_engine(connection)
        try:
            table = _source_table(engine, dataset)
            properties = self._property_rows(mapping.id)
            needed: list[str] = [mapping.key_column]
            needed.extend(
                row.column_name for row in properties if row.column_name is not None
            )
            if mapping.watermark_column:
                needed.append(mapping.watermark_column)
            if mapping.tombstone_column:
                needed.append(mapping.tombstone_column)
            cdc_config = dataset.config_json.get("cdc")
            if isinstance(cdc_config, dict):
                delete_column = cdc_config.get("deleteColumn")
                if isinstance(delete_column, str) and delete_column:
                    needed.append(delete_column)
            ordered_columns: list[str] = []
            for name in needed:
                if name and name not in ordered_columns:
                    ordered_columns.append(name)
            missing = [name for name in ordered_columns if name not in table.c]
            if missing:
                raise DatasetProfileFailed(
                    "dataset columns are missing from the source table: " + ", ".join(missing)
                )
            selected = [table.c[name] for name in ordered_columns]
            statement = select(*selected)
            if (
                resolved_mode == "incremental"
                and mapping.watermark_column
                and mapping.last_watermark
            ):
                column = table.c[mapping.watermark_column]
                watermark = _coerce_watermark(mapping.last_watermark, column)
                statement = statement.where(
                    column > bindparam("odp_watermark", watermark, type_=column.type)
                )
            if mapping.watermark_column:
                column = table.c[mapping.watermark_column]
                statement = statement.order_by(column.asc(), table.c[mapping.key_column].asc())
            else:
                statement = statement.order_by(table.c[mapping.key_column].asc())
            statement = statement.limit(limit)
            with engine.connect() as source:
                pg_rows = source.execute(statement).mappings().all()
            rows = [dict(row) for row in pg_rows]
            return _apply_changelog(rows, cdc_config, mapping)
        finally:
            engine.dispose()

    def _transform_row(
        self,
        row: dict[str, Any],
        properties: tuple[PropertyMapping, ...],
        config: dict[str, Any],
        shared_types: dict[str, dict[str, Any]],
        tombstone_column: str | None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], bool, str | None]:
        property_configs = property_map(config)
        primary_key = str(config.get("primaryKey") or "")
        issues: list[dict[str, Any]] = []
        data: dict[str, Any] = {}
        for item in properties:
            property_config = property_configs.get(item.property_name)
            if property_config is None:
                continue
            raw = row.get(item.column_name) if item.column_name else None
            if raw is None and item.default_value is not None:
                raw = item.default_value
            data_type = resolve_data_type(property_config.get("dataType"), shared_types)
            value = _apply_transform(
                raw,
                item.transform_json if isinstance(item.transform_json, dict) else {},
                data_type,
                f"data.{item.property_name}",
                issues,
            )
            data[item.property_name] = value if value is not None else raw
        primary_key_value = data.get(primary_key) if primary_key else None
        key_text = None
        if primary_key_value is not None:
            key_text = str(_json_safe(primary_key_value))
        tombstone = _truthy(row.get(tombstone_column)) if tombstone_column else False
        return _json_safe(data), issues, tombstone, key_text

    def _create_from_row(
        self,
        run: SyncRun,
        project: Project,
        mapping: ObjectMapping,
        config: dict[str, Any],
        shared_types: dict[str, dict[str, Any]],
        transformed: dict[str, Any],
        primary_key: str,
        row_number: int,
        principal: Principal,
        quality_rules: Sequence[dict[str, Any]] = (),
    ) -> ObjectRecord | None:
        violations = [
            violation
            for violation in evaluate_write_quality(
                quality_rules, str(config.get("apiName") or ""), transformed
            )
            if violation.enforcement == "quarantine"
        ]
        if violations:
            quarantined = quarantine_payload(
                self.session,
                project,
                principal,
                object_type=str(config.get("apiName") or ""),
                data=transformed,
                violations=violations,
                source="sync",
                primary_key=primary_key,
            )
            self.session.add(
                _row_error(
                    run,
                    row_number=row_number,
                    primary_key=primary_key,
                    code="QUALITY_QUARANTINED",
                    message=f"diverted to quarantine {quarantined.id}",
                )
            )
            return None
        validated, issues = build_object_data(
            config,
            shared_types,
            transformed,
            allow_form_hidden=True,
            quality_rules=quality_rules,
        )
        if issues:
            for issue in issues:
                property_name = _validation_property(issue)
                self.session.add(
                    _row_error(
                        run,
                        row_number=row_number,
                        primary_key=primary_key,
                        code=issue.code,
                        message=issue.message,
                        property_name=property_name,
                        raw_value=transformed.get(property_name) if property_name else None,
                    )
                )
            return None
        now = datetime.now(UTC)
        record = ObjectRecord(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            object_type=mapping.object_type,
            primary_key=primary_key,
            title=title_for(config, validated, primary_key),
            data=validated,
            revision=1,
            created_at=now,
            updated_at=now,
            search_vector=_search_vector_expression(
                property_map(config),
                shared_types,
                title_for(config, validated, primary_key),
                primary_key,
                validated,
            ),
        )
        self.session.add(record)
        self._audit_object(project, principal, record, None, validated, run, row_number)
        self._outbox_object(project, record, run, row_number)
        return record

    def _update_from_row(
        self,
        record: ObjectRecord,
        run: SyncRun,
        row_number: int,
        transformed: dict[str, Any],
        primary_key: str,
        principal: Principal,
        config: dict[str, Any],
        shared_types: dict[str, dict[str, Any]],
        quality_rules: Sequence[dict[str, Any]] = (),
    ) -> bool | None:
        merged = copy.deepcopy(record.data)
        merged.update(transformed)
        violations = [
            violation
            for violation in evaluate_write_quality(
                quality_rules, str(config.get("apiName") or ""), merged
            )
            if violation.enforcement == "quarantine"
        ]
        if violations:
            project = self.session.get(Project, run.project_id)
            if project is not None:
                quarantined = quarantine_payload(
                    self.session,
                    project,
                    principal,
                    object_type=str(config.get("apiName") or ""),
                    data=merged,
                    violations=violations,
                    source="sync",
                    primary_key=primary_key,
                )
                self.session.add(
                    _row_error(
                        run,
                        row_number=row_number,
                        primary_key=primary_key,
                        code="QUALITY_QUARANTINED",
                        message=f"diverted to quarantine {quarantined.id}",
                    )
                )
            return None
        validated, issues = build_object_data(
            config,
            shared_types,
            merged,
            allow_form_hidden=True,
            quality_rules=quality_rules,
        )
        if issues:
            for issue in issues:
                property_name = _validation_property(issue)
                self.session.add(
                    _row_error(
                        run,
                        row_number=row_number,
                        primary_key=primary_key,
                        code=issue.code,
                        message=issue.message,
                        property_name=property_name,
                        raw_value=merged.get(property_name) if property_name else None,
                    )
                )
            return None
        title = title_for(config, validated, primary_key)
        if record.data == validated and record.title == title and record.deleted_at is None:
            return False
        before = copy.deepcopy(record.data)
        record.data = validated
        record.title = title
        record.search_vector = _search_vector_expression(
            property_map(config), shared_types, title, primary_key, validated
        )
        record.revision += 1
        record.deleted_at = None
        record.updated_at = datetime.now(UTC)
        project = self.session.get(Project, record.project_id)
        if project is None:
            raise ProjectNotFound(record.project_id)
        self._audit_object(project, principal, record, before, validated, run, row_number)
        self._outbox_object(project, record, run, row_number)
        return True

    def _soft_delete(
        self,
        record: ObjectRecord,
        run: SyncRun,
        row_number: int,
        principal: Principal,
        config: dict[str, Any],
    ) -> None:
        project = self.session.get(Project, record.project_id)
        if project is None:
            raise ProjectNotFound(record.project_id)
        before = copy.deepcopy(record.data)
        record.deleted_at = datetime.now(UTC)
        record.revision += 1
        record.updated_at = datetime.now(UTC)
        self._audit_object(project, principal, record, before, record.data, run, row_number)
        self._outbox_object(project, record, run, row_number)

    def _materialize_links(
        self,
        mapping: ObjectMapping,
        project: Project,
        version: OntologyVersion,
        links: tuple[LinkMapping, ...],
        tombstoned_ids: list[uuid.UUID],
    ) -> tuple[int, int]:
        created = 0
        deleted = 0
        for link in links:
            link_index = self.session.scalar(
                select(LinkTypeIndex).where(
                    LinkTypeIndex.version_id == version.id,
                    LinkTypeIndex.api_name == link.link_type,
                )
            )
            if link_index is None or link_index.from_type != mapping.object_type:
                continue
            target_config = self.session.scalar(
                select(ObjectTypeIndex).where(
                    ObjectTypeIndex.version_id == version.id,
                    ObjectTypeIndex.api_name == link_index.to_type,
                )
            )
            if target_config is None:
                continue
            target_pk = link.to_property or target_config.primary_key
            sources = list(
                self.session.scalars(
                    select(ObjectRecord).where(
                        ObjectRecord.project_id == project.id,
                        ObjectRecord.object_type == mapping.object_type,
                        ObjectRecord.deleted_at.is_(None),
                    )
                )
            )
            source_ids = [source.id for source in sources]
            target_value = (
                ObjectRecord.primary_key
                if target_pk == target_config.primary_key
                else ObjectRecord.data[target_pk].astext
            )
            target_rows = self.session.execute(
                select(ObjectRecord.id, target_value).where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == link_index.to_type,
                    ObjectRecord.deleted_at.is_(None),
                )
            ).all()
            targets: dict[str, uuid.UUID] = {}
            for target_id, key in target_rows:
                if key in (None, ""):
                    continue
                targets.setdefault(str(key), type_cast(uuid.UUID, target_id))
            desired: dict[uuid.UUID, uuid.UUID] = {}
            for source in sources:
                value = source.data.get(link.from_property)
                if isinstance(value, dict):
                    value = value.get("primaryKey")
                if value in (None, ""):
                    continue
                target_id = targets.get(str(value))
                if target_id is not None and target_id != source.id:
                    desired[source.id] = target_id
            existing: list[ObjectLink] = []
            for offset in range(0, len(source_ids), _LINK_ID_BATCH):
                existing.extend(
                    self.session.scalars(
                        select(ObjectLink).where(
                            ObjectLink.project_id == project.id,
                            ObjectLink.link_type == link.link_type,
                            ObjectLink.from_object_id.in_(
                                source_ids[offset : offset + _LINK_ID_BATCH]
                            ),
                        )
                    )
                )
            by_source: dict[uuid.UUID, list[ObjectLink]] = {}
            for edge in existing:
                by_source.setdefault(edge.from_object_id, []).append(edge)
            for source in sources:
                current = {edge.to_object_id: edge for edge in by_source.get(source.id, [])}
                want = desired.get(source.id)
                if want is None:
                    for edge in current.values():
                        self.session.delete(edge)
                        deleted += 1
                    continue
                if want not in current:
                    self.session.add(
                        ObjectLink(
                            tenant_id=project.tenant_id,
                            project_id=project.id,
                            link_type=link.link_type,
                            from_object_id=source.id,
                            to_object_id=want,
                        )
                    )
                    created += 1
                for target_id, edge in current.items():
                    if target_id != want:
                        self.session.delete(edge)
                        deleted += 1
        if tombstoned_ids:
            for link in links:
                stale = list(
                    self.session.scalars(
                        select(ObjectLink).where(
                            ObjectLink.project_id == project.id,
                            ObjectLink.link_type == link.link_type,
                            ObjectLink.from_object_id.in_(tombstoned_ids),
                        )
                    )
                )
                for edge in stale:
                    self.session.delete(edge)
                    deleted += 1
        return created, deleted

    def _audit_object(
        self,
        project: Project,
        principal: Principal,
        record: ObjectRecord,
        before: dict[str, Any] | None,
        after: dict[str, Any],
        run: SyncRun,
        row_number: int,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                grant_id=principal.grant_id,
                event_type="object.synced",
                resource_type="object",
                resource_id=str(record.id),
                before=before,
                after=copy.deepcopy(after),
                event_metadata={
                    "objectType": record.object_type,
                    "primaryKey": record.primary_key,
                    "syncRunId": str(run.id),
                    "rowNumber": row_number,
                },
            )
        )

    def _outbox_object(
        self,
        project: Project,
        record: ObjectRecord,
        run: SyncRun,
        row_number: int,
    ) -> None:
        self.session.add(
            OutboxEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                topic="object.synced",
                payload={
                    "action": f"system:sync:{record.object_type}",
                    "object": {
                        "id": str(record.id),
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "title": record.title,
                        "data": copy.deepcopy(record.data),
                        "revision": record.revision,
                        "deletedAt": _isoformat(record.deleted_at),
                    },
                    "syncRunId": str(run.id),
                    "rowNumber": row_number,
                },
                idempotency_key=f"sync:{run.id}:{row_number}",
            )
        )

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def _project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool = False,
    ) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        if lock:
            statement = statement.with_for_update()
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active_project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        project = self._project(project_id, principal)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ProjectArchived(project_id)
        return project

    def _require_published(self, project_id: uuid.UUID) -> OntologyVersion:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == "published",
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            raise OntologyNotPublished(project_id)
        return version

    def _object_type_index(self, version: OntologyVersion, object_type: str) -> ObjectTypeIndex:
        index = self.session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name == object_type,
            )
        )
        if index is None:
            raise ObjectTypeNotFound(object_type)
        return index

    def _connection(self, project: Project, connection_id: uuid.UUID) -> Connection:
        record = self.session.get(Connection, connection_id)
        if record is None or record.project_id != project.id:
            raise ConnectionNotFound(connection_id)
        return record

    def _dataset(self, project: Project, dataset_id: uuid.UUID) -> Dataset:
        record = self.session.get(Dataset, dataset_id)
        if record is None or record.project_id != project.id:
            raise DatasetNotFound(dataset_id)
        return record

    def _mapping(self, mapping_id: uuid.UUID) -> ObjectMapping:
        record = self.session.get(ObjectMapping, mapping_id)
        if record is None:
            raise ObjectMappingNotFound(mapping_id)
        return record

    def _property_rows(self, mapping_id: uuid.UUID) -> tuple[PropertyMapping, ...]:
        return tuple(
            self.session.scalars(
                select(PropertyMapping)
                .where(PropertyMapping.mapping_id == mapping_id)
                .order_by(PropertyMapping.property_name.asc())
            )
        )

    def _link_rows(self, mapping_id: uuid.UUID) -> tuple[LinkMapping, ...]:
        return tuple(
            self.session.scalars(
                select(LinkMapping)
                .where(LinkMapping.mapping_id == mapping_id)
                .order_by(LinkMapping.link_type.asc())
            )
        )

    def _mapping_view(self, mapping: ObjectMapping) -> ObjectMappingView:
        return ObjectMappingView.from_record(
            mapping,
            properties=tuple(
                PropertyMappingView.from_record(row)
                for row in self._property_rows(mapping.id)
            ),
            links=tuple(LinkMappingView.from_record(row) for row in self._link_rows(mapping.id)),
        )

    def _dataset_view(self, dataset: Dataset) -> DatasetView:
        columns = tuple(
            DatasetColumnView.from_record(row)
            for row in self.session.scalars(
                select(DatasetColumn)
                .where(DatasetColumn.dataset_id == dataset.id)
                .order_by(DatasetColumn.ordinal.asc())
            )
        )
        return DatasetView.from_record(dataset, columns=columns)


def _uuid_value(value: Any, path: str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise MappingInvalid([_issuer(path, "INVALID_UUID", "expected a UUID")]) from exc


def _literal(value: Any, path: str, allowed: set[str]) -> str:
    text_value = str(value)
    if text_value not in allowed:
        raise MappingInvalid(
            [_issuer(path, "INVALID_VALUE", f"value must be one of: {', '.join(sorted(allowed))}")]
        )
    return text_value


def _positive_int(value: Any, fallback: int) -> int:
    if value is None:
        return fallback
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise MappingInvalid([_issuer("batchSize", "INVALID_VALUE", "expected an integer")]) from exc
    if parsed < 1 or parsed > 100_000:
        raise MappingInvalid(
            [_issuer("batchSize", "INVALID_VALUE", "batchSize must be between 1 and 100000")]
        )
    return parsed


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value or None


def _issue_property(issue: dict[str, Any]) -> str | None:
    path = issue.get("path")
    if isinstance(path, str) and path.startswith("data."):
        return path[5:]
    return None


def _issue_column(
    issue: dict[str, Any],
    properties: tuple[PropertyMapping, ...],
) -> str | None:
    property_name = _issue_property(issue)
    if property_name is None:
        return None
    for item in properties:
        if item.property_name == property_name:
            return item.column_name
    return None


def _validation_property(issue: ObjectValidationIssue) -> str | None:
    if issue.path.startswith("data."):
        return issue.path[5:].split(".", 1)[0]
    return None


def _validate_page(limit: int, offset: int) -> None:
    if limit < 1 or limit > 200:
        raise IntegrationServiceError("limit must be between 1 and 200")
    if offset < 0:
        raise IntegrationServiceError("offset must be zero or greater")


# ----------------------------------------------------------------------
# Worker entry points
# ----------------------------------------------------------------------


def system_principal(tenant_id: uuid.UUID) -> Principal:
    """Principal used by scheduled jobs, which run without a user session."""

    return Principal(
        subject="sync-worker",
        actor_type=ActorType.SYSTEM,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )


def run_sync_job(payload: dict[str, Any], session: Session | None = None) -> None:
    """Execute a queued ``sync_mapping`` job.

    The worker owns retries: each attempt creates its own sync run, and failed
    attempts are linked through ``retry_of`` so the run history stays auditable.
    """

    if session is None:
        from odp_db.session import SessionLocal

        with SessionLocal() as owned:
            _run_sync_job(payload, owned)
        return
    _run_sync_job(payload, session)


def _run_sync_job(payload: dict[str, Any], session: Session) -> None:
    mapping_id = uuid.UUID(str(payload["mappingId"]))
    job: JobQueue | None = None
    job_text = payload.get("jobId")
    if job_text:
        job = session.get(JobQueue, uuid.UUID(str(job_text)))
    mapping = session.get(ObjectMapping, mapping_id)
    if mapping is None:
        return

    attempt = (job.attempts + 1) if job is not None else int(payload.get("attempt") or 1)
    trigger = "scheduled" if attempt <= 1 else "retry"
    retry_of: uuid.UUID | None = None
    if job is not None:
        retry_of = session.scalar(
            select(SyncRun.id)
            .where(SyncRun.job_id == job.id, SyncRun.status == "failed")
            .order_by(SyncRun.started_at.desc())
            .limit(1)
        )

    service = IntegrationService(session)
    try:
        service.sync_mapping(
            mapping.id,
            system_principal(mapping.tenant_id),
            mode=payload.get("mode"),
            trigger=trigger,
            attempt=attempt,
            retry_of=retry_of,
            job_id=job.id if job is not None else None,
        )
    except SyncAlreadyRunning:
        # A manual run is in flight; the next scheduled tick will catch up.
        return
