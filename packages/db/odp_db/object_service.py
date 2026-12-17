"""Object instance service: manual entry, reads, links, idempotency, audit, outbox."""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import re
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from typing import cast as py_cast

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Numeric,
    Select,
    String,
    Time,
    bindparam,
    case,
    cast,
    false,
    func,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import (
    OBJECT_WRITE_KEY_SCOPES,
    Principal,
    require_api_key_scope,
    require_role,
)
from odp_core.cel import CelError, evaluate_cel
from odp_core.enums import (
    BUILDER_ROLES,
    MANAGER_ROLES,
    MEMBER_ROLES,
    OPERATOR_ROLES,
    ActorType,
    OntologyVersionStatus,
    ProjectStatus,
    Role,
)
from odp_core.ontology import (
    CELL_CLASSIFICATION_KEY,
    CELL_MARKINGS_KEY,
    evaluate_write_quality,
    format_display_values,
    mask_cell_data,
    masked_properties,
    object_allowed,
)
from odp_db.derived_sql import compile_derived_sql
from odp_db.marking_propagation import allowed_record_ids
from odp_db.models import (
    AuditEvent,
    IdempotencyKey,
    LinkTypeIndex,
    ObjectLink,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    OutboxEvent,
    Project,
)
from odp_db.ontology_service import (
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectNotFound,
)
from odp_db.quality_gate_service import quarantine_payload
from odp_db.semantic_index_jobs import enqueue_semantic_index_object
from odp_db.usage_service import UsageService

_NUMERIC_PATTERN = re.compile(r"-?\d+(?:\.\d+)?")
_JSON_SCALARS = (str, int, float, bool)


class ObjectServiceError(OntologyServiceError):
    """Base error raised by the object data service."""

    code = "OBJECT_ERROR"
    status_code = 400


class ObjectNotFound(ObjectServiceError):
    code = "OBJECT_NOT_FOUND"
    status_code = 404

    def __init__(self, object_type: str, primary_key: str) -> None:
        super().__init__(
            "object not found",
            details=[{"objectType": object_type, "primaryKey": primary_key}],
        )


class ObjectAlreadyExists(ObjectServiceError):
    code = "OBJECT_ALREADY_EXISTS"
    status_code = 409

    def __init__(self, object_type: str, primary_key: str) -> None:
        super().__init__(
            "an active object with this primary key already exists",
            details=[{"objectType": object_type, "primaryKey": primary_key}],
        )


class LinkNotFound(ObjectServiceError):
    code = "LINK_NOT_FOUND"
    status_code = 404

    def __init__(self, link_id: uuid.UUID) -> None:
        super().__init__(
            "object link not found",
            details=[{"linkId": str(link_id)}],
        )


class ObjectRestoreConflict(ObjectServiceError):
    code = "OBJECT_RESTORE_CONFLICT"
    status_code = 409

    def __init__(self, object_type: str, primary_key: str) -> None:
        super().__init__(
            "cannot restore while an active object with this primary key exists",
            details=[{"objectType": object_type, "primaryKey": primary_key}],
        )


class ObjectRevisionConflict(ObjectServiceError):
    code = "VERSION_CONFLICT"
    status_code = 409

    def __init__(self, expected_revision: int | None, actual_revision: int) -> None:
        super().__init__(
            "object revision conflict",
            details=[
                {
                    "expectedRevision": expected_revision,
                    "actualRevision": actual_revision,
                }
            ],
        )


class ObjectValidationFailed(ObjectServiceError):
    code = "OBJECT_VALIDATION_FAILED"
    status_code = 422

    def __init__(self, issues: list[ObjectValidationIssue]) -> None:
        super().__init__(
            "object data failed validation",
            details=[issue.to_dict() for issue in issues],
        )
        self.issues = issues


class QualityQuarantined(ObjectServiceError):
    code = "QUALITY_QUARANTINED"
    status_code = 422

    def __init__(self, quarantine_id: uuid.UUID, violations: list[Any]) -> None:
        super().__init__(
            "object was diverted to quality quarantine",
            details=[
                {
                    "quarantineId": str(quarantine_id),
                    "violations": [violation.to_dict() for violation in violations],
                }
            ],
        )
        self.quarantine_id = quarantine_id


class IdempotencyConflict(ObjectServiceError):
    code = "ACTION_ALREADY_EXECUTED"
    status_code = 409

    def __init__(self, idempotency_key: str, action_type: str) -> None:
        super().__init__(
            "idempotency key was already used for a different request",
            details=[{"idempotencyKey": idempotency_key, "actionType": action_type}],
        )


class HumanSessionRequired(ObjectServiceError):
    code = "HUMAN_SESSION_REQUIRED"
    status_code = 403

    def __init__(self) -> None:
        super().__init__("manual object entry requires a human session")


class LinkTypeNotFound(ObjectServiceError):
    code = "LINK_TYPE_NOT_FOUND"
    status_code = 404

    def __init__(self, link_type: str) -> None:
        super().__init__("link type not found", details=[{"apiName": link_type}])


class ObjectProjectArchived(ObjectServiceError):
    code = "PROJECT_ARCHIVED"
    status_code = 409

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "archived projects cannot change object data",
            details=[{"projectId": str(project_id)}],
        )


class InvalidObjectQuery(ObjectServiceError):
    code = "INVALID_FILTER"
    status_code = 400


class InvalidAggregateQuery(InvalidObjectQuery):
    code = "INVALID_AGGREGATE"
    status_code = 400


class InvalidFacetQuery(InvalidObjectQuery):
    code = "INVALID_FACET"
    status_code = 400


_FILTER_OPERATORS = frozenset({"eq", "neq", "in", "contains", "gt", "gte", "lt", "lte"})
_SORT_DIRECTIONS = frozenset({"asc", "desc"})
_MAX_FILTERS = 5
_MAX_SORTS = 2
_EXPORT_BATCH = 500
_EXPORT_SPECIAL_COLUMNS = {"primaryKey", "title", "updatedAt", "createdAt", "id"}
_AGGREGATE_FUNCTIONS = frozenset({"count", "sum", "avg", "min", "max"})
_MAX_AGGREGATE_METRICS = 10
_MAX_GROUP_BY = 3
_MAX_FACETS = 3
_MAX_FACET_LIMIT = 100
_AGGREGATE_ALIAS_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class ObjectFilter:
    """A validated property filter passed to :meth:`ObjectService.list_objects`."""

    property: str
    operator: str
    value: str

    @classmethod
    def parse(cls, raw: str) -> ObjectFilter:
        parts = raw.split(":", 2)
        if len(parts) != 3 or not parts[0] or parts[1] not in _FILTER_OPERATORS:
            raise InvalidObjectQuery(
                "filter must use property:operator:value with operator "
                "eq, neq, in, contains, gt, or lt",
                details=[{"filter": raw}],
            )
        return cls(property=parts[0], operator=parts[1], value=parts[2])


@dataclass(frozen=True, slots=True)
class ObjectSort:
    """A validated property sort passed to :meth:`ObjectService.list_objects`."""

    property: str
    direction: str

    @classmethod
    def parse(cls, raw: str) -> ObjectSort:
        parts = raw.split(":", 1)
        if len(parts) != 2 or not parts[0] or parts[1] not in _SORT_DIRECTIONS:
            raise InvalidObjectQuery(
                "sort must use property:asc or property:desc",
                details=[{"sort": raw}],
            )
        return cls(property=parts[0], direction=parts[1])


@dataclass(frozen=True, slots=True)
class AggregateMetric:
    """One aggregate metric requested over an object type."""

    function: str
    property: str | None = None
    alias: str | None = None

    def resolved_alias(self) -> str:
        if self.alias:
            return self.alias
        return self.function if self.property is None else f"{self.function}_{self.property}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "function": self.function,
            "property": self.property,
            "alias": self.resolved_alias(),
        }


@dataclass(frozen=True, slots=True)
class ObjectAggregateRow:
    group: dict[str, Any]
    metrics: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"group": copy.deepcopy(self.group), "metrics": copy.deepcopy(self.metrics)}


@dataclass(frozen=True, slots=True)
class ObjectAggregateResult:
    object_type: str
    total: int
    group_by: tuple[str, ...]
    metrics: tuple[AggregateMetric, ...]
    rows: tuple[ObjectAggregateRow, ...]
    limit: int
    offset: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "total": self.total,
            "groupBy": list(self.group_by),
            "metrics": [metric.to_dict() for metric in self.metrics],
            "rows": [row.to_dict() for row in self.rows],
            "limit": self.limit,
            "offset": self.offset,
        }


@dataclass(frozen=True, slots=True)
class ObjectFacetValue:
    value: str
    count: int
    lower: float | None = None
    upper: float | None = None
    upper_inclusive: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "count": self.count,
            "lower": self.lower,
            "upper": self.upper,
            "upperInclusive": self.upper_inclusive,
        }


@dataclass(frozen=True, slots=True)
class ObjectFacet:
    property: str
    values: tuple[ObjectFacetValue, ...]
    kind: str = "scalar"

    def to_dict(self) -> dict[str, Any]:
        return {
            "property": self.property,
            "kind": self.kind,
            "values": [value.to_dict() for value in self.values],
        }


@dataclass(frozen=True, slots=True)
class ObjectFacetResult:
    object_type: str
    total: int
    facets: tuple[ObjectFacet, ...]
    limit: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "total": self.total,
            "facets": [facet.to_dict() for facet in self.facets],
            "limit": self.limit,
        }


@dataclass(frozen=True, slots=True)
class ObjectValidationIssue:
    path: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "code": self.code, "message": self.message}


@dataclass(frozen=True, slots=True)
class ObjectView:
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    data: dict[str, Any]
    revision: int
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    masked_fields: tuple[str, ...] = ()
    display_values: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_record(cls, record: ObjectRecord) -> ObjectView:
        return cls(
            id=record.id,
            object_type=record.object_type,
            primary_key=record.primary_key,
            title=record.title,
            data=copy.deepcopy(record.data),
            revision=record.revision,
            deleted_at=_to_utc(record.deleted_at),
            created_at=_to_utc_required(record.created_at),
            updated_at=_to_utc_required(record.updated_at),
        )

    def to_dict(self) -> dict[str, Any]:
        data = copy.deepcopy(self.data)
        for key in self.masked_fields:
            if key in data:
                data[key] = "••••"
        return {
            "id": str(self.id),
            "objectType": self.object_type,
            "primaryKey": self.primary_key,
            "title": self.title,
            "data": data,
            "revision": self.revision,
            "deletedAt": _isoformat(self.deleted_at),
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
            "displayValues": copy.deepcopy(self.display_values),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ObjectView:
        return cls(
            id=uuid.UUID(str(payload["id"])),
            object_type=str(payload["objectType"]),
            primary_key=str(payload["primaryKey"]),
            title=str(payload["title"]),
            data=copy.deepcopy(payload["data"]),
            revision=int(payload["revision"]),
            deleted_at=_to_utc(_parse_datetime(payload.get("deletedAt"))),
            created_at=_parse_required_datetime(payload["createdAt"]),
            updated_at=_parse_required_datetime(payload["updatedAt"]),
        )


@dataclass(frozen=True, slots=True)
class ObjectSummary:
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    revision: int

    @classmethod
    def from_record(cls, record: ObjectRecord) -> ObjectSummary:
        return cls(
            id=record.id,
            object_type=record.object_type,
            primary_key=record.primary_key,
            title=record.title,
            revision=record.revision,
        )


@dataclass(frozen=True, slots=True)
class ObjectLinkView:
    link_id: uuid.UUID
    link_type: str
    direction: Literal["outgoing", "incoming"]
    object: ObjectSummary
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ObjectAuditView:
    id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    event_metadata: dict[str, Any] | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ObjectPage:
    items: tuple[ObjectView, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class ObjectLinkPage:
    links: tuple[ObjectLinkView, ...]
    total: int
    limit: int
    offset: int


def _to_utc_required(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _to_utc(value: datetime | None) -> datetime | None:
    return _to_utc_required(value) if value is not None else None


def _isoformat(value: datetime | None) -> str | None:
    normalized = _to_utc(value)
    return normalized.isoformat() if normalized is not None else None


def _parse_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_required_datetime(value: str) -> datetime:
    parsed = _parse_datetime(value)
    assert parsed is not None
    return _to_utc_required(parsed)


def _request_hash(
    method: str,
    object_type: str,
    primary_key: str | None,
    data: dict[str, Any] | None,
) -> str:
    canonical = json.dumps(
        {
            "method": method,
            "objectType": object_type,
            "primaryKey": primary_key,
            "data": data,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _like_pattern(query: str) -> str:
    return f"%{_escape_like(query)}%"


def _like_prefix(query: str) -> str:
    return f"{_escape_like(query)}%"


def _escape_like(query: str) -> str:
    return query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_SEARCH_RUN = re.compile(r"[A-Za-z0-9]+|[\u3400-\u9fff\uf900-\ufaff]+")


def _search_tokens(text: str) -> list[tuple[str, bool]]:
    """Split text into alphanumeric words and CJK runs, lowercased (§9.56)."""

    tokens: list[tuple[str, bool]] = []
    for match in _SEARCH_RUN.finditer(text):
        run = match.group()
        tokens.append((run.lower(), not run.isascii()))
    return tokens


def _cjk_bigrams(run: str) -> list[str]:
    """CJK runs are indexed as overlapping bigrams (no zhparser needed, §9.56)."""

    if len(run) <= 1:
        return [run]
    return [run[index : index + 2] for index in range(len(run) - 1)]


def _segment_search_text(text: str) -> str:
    """Render document text as space-joined tokens for to_tsvector('simple')."""

    parts: list[str] = []
    for run, is_cjk in _search_tokens(text):
        parts.extend(_cjk_bigrams(run) if is_cjk else [run])
    return " ".join(parts)


def _search_tsquery(query: str) -> Any | None:
    """Build an AND-of-tokens tsquery; None when the query has no tokens."""

    parts: list[str] = []
    for run, is_cjk in _search_tokens(query):
        if is_cjk:
            parts.extend(_cjk_bigrams(run))
        else:
            parts.append(f"{run}:*")
    if not parts:
        return None
    return func.to_tsquery("simple", " & ".join(parts))


def _searchable_text(
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    title: Any,
    primary_key: Any,
    data: dict[str, Any],
) -> str:
    """Assemble and segment the text that feeds a record's search vector."""

    values = [
        str(data[name])
        for name in _searchable_text_properties(properties, shared_types)
        if data.get(name) is not None
    ]
    return _segment_search_text(" ".join([str(title), str(primary_key), *values]))


def _search_vector_expression(
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    title: Any,
    primary_key: Any,
    data: dict[str, Any],
) -> Any:
    """SQL expression computing a record's tsvector at write time (§9.56)."""

    return func.to_tsvector(
        "simple",
        _searchable_text(properties, shared_types, title, primary_key, data),
    )


def resolve_data_type(
    data_type: dict[str, Any] | None,
    shared_types: dict[str, dict[str, Any]],
    *,
    depth: int = 0,
) -> dict[str, Any]:
    """Resolve shared property references to their concrete data type."""

    if not isinstance(data_type, dict) or depth > 20:
        return {}
    if data_type.get("type") != "shared":
        return data_type
    shared_name = data_type.get("sharedPropertyType")
    shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
    shared_type = shared.get("dataType") if isinstance(shared, dict) else None
    return resolve_data_type(shared_type, shared_types, depth=depth + 1)


_COMPLEX_TYPE_NAMES = frozenset(
    {"array", "struct", "json", "objectSet", "attachment", "geopoint", "timeseries"}
)
_TEMPORAL_TYPE_NAMES = frozenset({"date", "timestamp", "time"})
_NUMERIC_TYPE_NAMES = frozenset({"integer", "long", "double", "decimal"})
_TEXT_TYPE_NAMES = frozenset({"string", "duration", "enum", "objectRef"})


def _filter_expression(
    data_type: dict[str, Any],
    operator: str,
    value: str,
    field: str,
    text_expression: Any | None = None,
) -> Any:
    """Build a type-aware JSONB comparison for one filter.

    ``text_expression`` lets queryable derived properties supply a compiled
    numeric SQL expression in place of the raw JSONB field.
    """

    type_name = data_type.get("type")
    if type_name == "array":
        return _array_filter_expression(data_type, operator, value, field)
    if not isinstance(type_name, str) or type_name in _COMPLEX_TYPE_NAMES or type_name == "shared":
        raise InvalidObjectQuery(
            "filtering is not supported for this property type",
            details=[{"field": field, "dataType": type_name}],
        )

    text = text_expression if text_expression is not None else ObjectRecord.data[field].astext
    if operator == "contains":
        if type_name not in _TEXT_TYPE_NAMES:
            raise InvalidObjectQuery(
                "contains is only supported for text properties",
                details=[{"field": field, "operator": operator}],
            )
        return text.ilike(_like_pattern(value), escape="\\")

    if operator == "in":
        values = [item.strip() for item in value.split(",")]
        if not values or any(item == "" for item in values):
            raise InvalidObjectQuery(
                "in filter requires a comma-separated list",
                details=[{"field": field}],
            )
        if type_name in _NUMERIC_TYPE_NAMES:
            return cast(text, Numeric).in_([_parse_number(item, field) for item in values])
        if type_name in _TEMPORAL_TYPE_NAMES:
            return cast(text, _temporal_sql_type(type_name)).in_(
                [_parse_temporal(type_name, item, field) for item in values]
            )
        if type_name == "boolean":
            return cast(text, Boolean).in_([_parse_boolean(item, field) for item in values])
        return text.in_(values)

    if operator in {"eq", "neq"}:
        if type_name in _NUMERIC_TYPE_NAMES:
            compare_left: Any = cast(text, Numeric)
            compare_right: Any = _parse_number(value, field)
        elif type_name in _TEMPORAL_TYPE_NAMES:
            compare_left = cast(text, _temporal_sql_type(type_name))
            compare_right = _parse_temporal(type_name, value, field)
        elif type_name == "boolean":
            compare_left = cast(text, Boolean)
            compare_right = _parse_boolean(value, field)
        else:
            compare_left = text
            compare_right = value
        comparison = (
            compare_left != compare_right if operator == "neq" else compare_left == compare_right
        )
        if operator == "neq":
            return or_(text.is_(None), comparison)
        return comparison

    if operator in {"gt", "gte", "lt", "lte"}:
        if type_name in _NUMERIC_TYPE_NAMES:
            left: Any = cast(text, Numeric)
            right: Any = _parse_number(value, field)
        elif type_name in _TEMPORAL_TYPE_NAMES:
            left = cast(text, _temporal_sql_type(type_name))
            right = _parse_temporal(type_name, value, field)
        elif type_name in _TEXT_TYPE_NAMES and operator in {"gt", "lt"}:
            left = text
            right = value
        else:
            raise InvalidObjectQuery(
                "range operators are only supported for numeric or temporal properties "
                "(gt/lt also accept text)",
                details=[{"field": field, "operator": operator}],
            )
        if operator == "gt":
            return left > right
        if operator == "gte":
            return left >= right
        if operator == "lt":
            return left < right
        return left <= right

    raise InvalidObjectQuery(
        "unsupported filter operator",
        details=[{"field": field, "operator": operator}],
    )


def _array_filter_expression(
    data_type: dict[str, Any],
    operator: str,
    value: str,
    field: str,
) -> Any:
    """Filter on a scalar array property via JSONB containment (§9.55)."""

    item_type = data_type.get("itemType")
    item_name = item_type.get("type") if isinstance(item_type, dict) else None
    if not isinstance(item_name, str) or item_name in _COMPLEX_TYPE_NAMES or item_name == "shared":
        raise InvalidObjectQuery(
            "filtering is not supported for arrays of this item type",
            details=[{"field": field, "itemType": item_name}],
        )

    def containment(raw: str) -> Any:
        # 以 String 绑定再 CAST 成 JSONB：若直接按 JSONB 类型绑定，
        # psycopg 会把已序列化的 JSON 字符串再包一层引号（§9.55）。
        payload = cast(bindparam(None, json.dumps([raw]), String), JSONB)
        return ObjectRecord.data[field].contains(payload)

    if operator == "eq":
        return containment(value)
    if operator == "neq":
        return ~containment(value)
    if operator == "in":
        raw_values = [item.strip() for item in value.split(",")]
        if not raw_values or any(item == "" for item in raw_values):
            raise InvalidObjectQuery(
                "in filter requires a comma-separated list",
                details=[{"field": field}],
            )
        return or_(*(containment(item) for item in raw_values))
    raise InvalidObjectQuery(
        "operator is only supported for eq, neq, and in on array properties",
        details=[{"field": field, "operator": operator}],
    )


def _sort_expression(
    data_type: dict[str, Any], field: str, text_expression: Any | None = None
) -> Any:
    type_name = data_type.get("type")
    text = text_expression if text_expression is not None else ObjectRecord.data[field].astext
    if type_name in _NUMERIC_TYPE_NAMES:
        return cast(text, Numeric)
    if type_name in _TEMPORAL_TYPE_NAMES:
        return cast(text, _temporal_sql_type(type_name))
    if type_name == "boolean":
        return cast(text, Boolean)
    return text


def _temporal_sql_type(type_name: str) -> Any:
    if type_name == "date":
        return Date
    if type_name == "timestamp":
        return DateTime(timezone=True)
    return Time


def _parse_number(value: str, field: str) -> Decimal:
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise InvalidObjectQuery(
            "filter value is not a valid number",
            details=[{"field": field, "value": value}],
        ) from exc


def _parse_temporal(type_name: str, value: str, field: str) -> Any:
    try:
        if type_name == "date":
            return date.fromisoformat(value)
        if type_name == "timestamp":
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        return time.fromisoformat(value)
    except ValueError as exc:
        raise InvalidObjectQuery(
            "filter value is not a valid date or time",
            details=[{"field": field, "value": value}],
        ) from exc


def _parse_boolean(value: str, field: str) -> bool:
    normalized = value.strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    raise InvalidObjectQuery(
        "filter value is not a valid boolean",
        details=[{"field": field, "value": value}],
    )


def _searchable_text_properties(
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
) -> list[str]:
    """Return persisted text-like properties that participate in free-text search."""

    names: list[str] = []
    for name, config in properties.items():
        if not isinstance(config, dict):
            continue
        if isinstance(config.get("derived"), dict) or config.get("sensitive") is True:
            continue
        projections = config.get("projections")
        if isinstance(projections, dict) and projections.get("search") is False:
            continue
        data_type = resolve_data_type(config.get("dataType"), shared_types)
        if data_type.get("type") in _TEXT_TYPE_NAMES:
            names.append(name)
    return names


def _search_rank(query: str) -> Any:
    """Rank title/primary-key matches ahead of property-only matches."""

    term = query.strip()
    if not term:
        return None
    lowered = term.lower()
    pattern = _like_pattern(term)
    prefix = _like_prefix(term)
    title_lower = func.lower(ObjectRecord.title)
    primary_key_lower = func.lower(ObjectRecord.primary_key)
    return case(
        (
            or_(title_lower == lowered, primary_key_lower == lowered),
            0,
        ),
        (
            or_(
                title_lower.like(prefix, escape="\\"),
                primary_key_lower.like(prefix, escape="\\"),
            ),
            1,
        ),
        (
            or_(
                ObjectRecord.title.ilike(pattern, escape="\\"),
                ObjectRecord.primary_key.ilike(pattern, escape="\\"),
            ),
            2,
        ),
        else_=3,
    )


def _object_policy_sql(
    policies: Sequence[dict[str, Any]],
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    principal: Principal | None,
) -> Any | None:
    """Build a row-level allow predicate from object policies."""

    if not policies or principal is None:
        return None
    roles = {role.value for role in principal.roles}
    eligible = [policy for policy in policies if roles.intersection(policy.get("roles") or [])]
    if not eligible:
        return false()
    conditions: list[Any] = []
    for policy in eligible:
        condition = py_cast(dict[str, Any], policy.get("condition") or {})
        name = condition.get("property")
        if not isinstance(name, str) or name not in properties:
            continue
        data_type = resolve_data_type(properties[name].get("dataType"), shared_types)
        try:
            conditions.append(
                _filter_expression(
                    data_type,
                    str(condition.get("operator")),
                    str(condition.get("value")),
                    name,
                )
            )
        except InvalidObjectQuery:
            continue
    return or_(*conditions) if conditions else false()


def _object_query_filters(
    project_id: uuid.UUID,
    object_type: str,
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    filters: Sequence[ObjectFilter],
    *,
    query: str | None = None,
    include_archived: bool = False,
    policies: Sequence[dict[str, Any]] = (),
    principal: Principal | None = None,
) -> list[Any]:
    query_filters: list[Any] = [
        ObjectRecord.project_id == project_id,
        ObjectRecord.object_type == object_type,
    ]
    if not include_archived:
        query_filters.append(ObjectRecord.deleted_at.is_(None))
    if query and query.strip():
        term = query.strip()
        tsquery = _search_tsquery(term)
        if tsquery is not None:
            # 词级匹配走 GIN 索引的 tsvector（含 CJK bigram，§9.56）；
            # 剩下的 title/主键子串匹配保留 ILIKE 回退。
            query_filters.append(
                or_(
                    ObjectRecord.search_vector.op("@@")(tsquery),
                    ObjectRecord.title.ilike(_like_pattern(term), escape="\\"),
                    ObjectRecord.primary_key.ilike(_like_pattern(term), escape="\\"),
                )
            )
        else:
            # 纯通配符/标点查询没有 token，退回 title/主键 ILIKE。
            pattern = _like_pattern(term)
            query_filters.append(
                or_(
                    ObjectRecord.title.ilike(pattern, escape="\\"),
                    ObjectRecord.primary_key.ilike(pattern, escape="\\"),
                )
            )
    for item in filters:
        property_config = properties.get(item.property)
        if property_config is None:
            raise InvalidObjectQuery(
                f"unknown filter property: {item.property}",
                details=[{"field": item.property}],
            )
        data_type = resolve_data_type(property_config.get("dataType"), shared_types)
        derived = property_config.get("derived")
        derived_expression: Any | None = None
        if isinstance(derived, dict):
            derived_expression = compile_derived_sql(
                derived.get("expression"),
                properties,
                shared_types,
                link_refs=derived.get("linkRefs"),
                object_type=object_type,
            )
            if derived_expression is None:
                raise InvalidObjectQuery(
                    "filtering is not supported for this derived expression",
                    details=[{"field": item.property}],
                )
        query_filters.append(
            _filter_expression(
                data_type,
                item.operator,
                item.value,
                item.property,
                text_expression=derived_expression,
            )
        )
    policy_sql = _object_policy_sql(policies, properties, shared_types, principal)
    if policy_sql is not None:
        query_filters.append(policy_sql)
    return query_filters


def _queryable_derived_sql(
    name: str,
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    object_type: str | None = None,
) -> Any | None:
    """Return compiled SQL for a derived property, or ``None`` if read-time only."""

    config = properties.get(name)
    if not isinstance(config, dict):
        return None
    derived = config.get("derived")
    if not isinstance(derived, dict):
        return None
    return compile_derived_sql(
        derived.get("expression"),
        properties,
        shared_types,
        link_refs=derived.get("linkRefs"),
        object_type=object_type,
    )


def _validate_facets(
    facets: Sequence[str],
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    object_type: str | None = None,
) -> list[tuple[str, str]]:
    """Validate facet properties and classify them as scalar/array/range (§9.55)."""

    if len(facets) > _MAX_FACETS:
        raise InvalidFacetQuery(
            f"at most {_MAX_FACETS} facets are allowed",
            details=[{"count": len(facets)}],
        )
    normalized: list[tuple[str, str]] = []
    for name in facets:
        if not isinstance(name, str) or not name:
            raise InvalidFacetQuery("facet property must be a non-empty string")
        if any(existing == name for existing, _ in normalized):
            raise InvalidFacetQuery(
                "facet properties must be unique",
                details=[{"field": name}],
            )
        property_config = properties.get(name)
        if property_config is None:
            raise InvalidFacetQuery(
                f"unknown facet property: {name}",
                details=[{"field": name}],
            )
        if isinstance(property_config.get("derived"), dict) and _queryable_derived_sql(
            name, properties, shared_types, object_type
        ) is None:
            raise InvalidFacetQuery(
                "facets are not supported for this derived expression",
                details=[{"field": name}],
            )
        if property_config.get("sensitive") is True:
            raise InvalidFacetQuery(
                "facets are not supported for sensitive properties",
                details=[{"field": name}],
            )
        data_type = resolve_data_type(property_config.get("dataType"), shared_types)
        type_name = data_type.get("type")
        if not isinstance(type_name, str):
            raise InvalidFacetQuery(
                "facets are not supported for this property type",
                details=[{"field": name, "dataType": type_name}],
            )
        if type_name == "array":
            if isinstance(property_config.get("derived"), dict):
                raise InvalidFacetQuery(
                    "array facets are not supported for derived properties",
                    details=[{"field": name}],
                )
            if not _is_scalar_array(data_type):
                raise InvalidFacetQuery(
                    "facets are only supported for arrays of scalar items",
                    details=[{"field": name, "itemType": data_type.get("itemType")}],
                )
            normalized.append((name, "array"))
            continue
        if type_name in _COMPLEX_TYPE_NAMES or type_name == "shared":
            raise InvalidFacetQuery(
                "facets are not supported for this property type",
                details=[{"field": name, "dataType": type_name}],
            )
        if type_name in _NUMERIC_TYPE_NAMES:
            normalized.append((name, "range"))
            continue
        normalized.append((name, "scalar"))
    return normalized


def _is_scalar_array(data_type: dict[str, Any]) -> bool:
    item_type = data_type.get("itemType")
    item_name = item_type.get("type") if isinstance(item_type, dict) else None
    return (
        isinstance(item_name, str)
        and item_name not in _COMPLEX_TYPE_NAMES
        and item_name != "shared"
    )


def _format_number(value: Any) -> str:
    """Render a bucket bound without trailing zeros (§9.55)."""

    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    return f"{number:g}"


def _validate_group_by(
    group_by: Sequence[str],
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    object_type: str | None = None,
) -> list[str]:
    normalized: list[str] = []
    for name in group_by:
        if not isinstance(name, str) or not name:
            raise InvalidAggregateQuery("group-by property must be a non-empty string")
        if name in normalized:
            raise InvalidAggregateQuery(
                "group-by properties must be unique",
                details=[{"field": name}],
            )
        property_config = properties.get(name)
        if property_config is None:
            raise InvalidAggregateQuery(
                f"unknown group-by property: {name}",
                details=[{"field": name}],
            )
        if isinstance(property_config.get("derived"), dict) and _queryable_derived_sql(
            name, properties, shared_types, object_type
        ) is None:
            raise InvalidAggregateQuery(
                "group-by is not supported for this derived expression",
                details=[{"field": name}],
            )
        data_type = resolve_data_type(property_config.get("dataType"), shared_types)
        type_name = data_type.get("type")
        if (
            not isinstance(type_name, str)
            or type_name in _COMPLEX_TYPE_NAMES
            or type_name == "shared"
        ):
            raise InvalidAggregateQuery(
                "group-by is not supported for this property type",
                details=[{"field": name, "dataType": type_name}],
            )
        normalized.append(name)
    return normalized


def _aggregate_expressions(
    metrics: Sequence[AggregateMetric],
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    derived_sql: dict[str, Any] | None = None,
) -> tuple[list[Any], list[str], list[str | None]]:
    expressions: list[Any] = []
    aliases: list[str] = []
    type_names: list[str | None] = []
    for metric in metrics:
        if metric.function not in _AGGREGATE_FUNCTIONS:
            raise InvalidAggregateQuery(
                "unsupported aggregate function",
                details=[{"function": metric.function}],
            )
        alias = metric.resolved_alias()
        if not _AGGREGATE_ALIAS_PATTERN.match(alias):
            raise InvalidAggregateQuery(
                "aggregate alias must be an identifier",
                details=[{"alias": alias}],
            )
        if alias in aliases:
            raise InvalidAggregateQuery(
                "aggregate metric aliases must be unique",
                details=[{"alias": alias}],
            )
        data_type: dict[str, Any] = {}
        metric_expression: Any | None = None
        if metric.property is not None:
            property_config = properties.get(metric.property)
            if property_config is None:
                raise InvalidAggregateQuery(
                    f"unknown aggregate property: {metric.property}",
                    details=[{"field": metric.property}],
                )
            if isinstance(property_config.get("derived"), dict):
                metric_expression = (derived_sql or {}).get(metric.property)
                if metric_expression is None:
                    raise InvalidAggregateQuery(
                        "aggregation is not supported for this derived expression",
                        details=[{"field": metric.property}],
                    )
            data_type = resolve_data_type(property_config.get("dataType"), shared_types)
        elif metric.function != "count":
            raise InvalidAggregateQuery(
                f"{metric.function} requires a property",
                details=[{"function": metric.function}],
            )
        expressions.append(
            _aggregate_expression(metric, data_type, metric_expression).label(alias)
        )
        aliases.append(alias)
        type_name = data_type.get("type")
        type_names.append(type_name if isinstance(type_name, str) else None)
    return expressions, aliases, type_names


def _aggregate_expression(
    metric: AggregateMetric, data_type: dict[str, Any], expression: Any | None = None
) -> Any:
    type_name = data_type.get("type")
    function = metric.function
    if function == "count":
        if metric.property is None:
            return func.count()
        return func.count(expression if expression is not None else ObjectRecord.data[metric.property].astext)

    assert metric.property is not None
    text_value = expression if expression is not None else ObjectRecord.data[metric.property].astext
    if function in {"sum", "avg"}:
        if type_name not in _NUMERIC_TYPE_NAMES:
            raise InvalidAggregateQuery(
                f"{function} requires a numeric property",
                details=[{"field": metric.property, "dataType": type_name}],
            )
        numeric = cast(text_value, Numeric)
        return func.sum(numeric) if function == "sum" else func.avg(numeric)

    if type_name in _NUMERIC_TYPE_NAMES:
        value: Any = cast(text_value, Numeric)
    elif type_name in _TEMPORAL_TYPE_NAMES:
        value = cast(text_value, _temporal_sql_type(str(type_name)))
    elif type_name == "boolean":
        value = cast(text_value, Boolean)
    elif type_name in _TEXT_TYPE_NAMES:
        value = text_value
    else:
        raise InvalidAggregateQuery(
            f"{function} is not supported for this property type",
            details=[{"field": metric.property, "dataType": type_name}],
        )
    return func.min(value) if function == "min" else func.max(value)


def _aggregate_output_value(
    metric: AggregateMetric,
    type_name: str | None,
    value: Any,
) -> Any:
    if value is None:
        return None
    if metric.function == "count":
        return int(value)
    if metric.function == "avg":
        return float(value)
    if type_name in {"integer", "long"}:
        return int(value)
    if type_name in {"double", "decimal"}:
        return float(value)
    if type_name == "boolean":
        return bool(value)
    if type_name in _TEMPORAL_TYPE_NAMES:
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    return value if isinstance(value, _JSON_SCALARS) else str(value)


def property_map(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    properties = config.get("properties")
    if not isinstance(properties, list):
        return {}
    return {
        item["apiName"]: item
        for item in properties
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def _property_map(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Backward-compatible private alias used by existing object-service code."""

    return property_map(config)


def _csv_value(value: Any) -> Any:
    """Render an object property for CSV without losing structure."""

    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def derived_property_map(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return property name -> derived configuration for an object type."""

    return {
        name: item["derived"]
        for name, item in property_map(config).items()
        if isinstance(item.get("derived"), dict)
    }


def _aggregate_values(values: list[Any], function: Any) -> Any:
    """Apply a declared aggregate function to values from linked objects."""

    if function == "count":
        return len([value for value in values if value is not None])
    numbers = [
        value
        for value in values
        if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)
    ]
    if not numbers:
        return None
    if function == "sum":
        return sum(numbers)
    if function == "avg":
        return sum(numbers) / len(numbers)
    if function == "min":
        return min(numbers)
    if function == "max":
        return max(numbers)
    return None


def apply_derived_properties(
    config: dict[str, Any],
    data: dict[str, Any],
    *,
    link_values: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Compute read-time derived properties, including cross-link aggregates.

    ``link_values`` maps ``(linkType, direction)`` to the data of linked objects.
    A declared ``aggregate`` is exposed to an optional expression as ``aggregate``.
    """

    derived = derived_property_map(config)
    if not derived:
        return data
    properties = property_map(config)
    resolved = copy.deepcopy(data)
    context = copy.deepcopy(data)
    for name, derived_config in derived.items():
        value: Any = None
        aggregate = derived_config.get("aggregate")
        aggregate_value: Any = None
        link_refs = derived_config.get("linkRefs")
        if isinstance(link_refs, dict):
            for alias, ref in link_refs.items():
                if not isinstance(ref, dict) or not isinstance(alias, str):
                    continue
                rows = (link_values or {}).get(
                    (str(ref.get("linkType")), str(ref.get("direction"))), ()
                )
                first = rows[0] if rows else {}
                context[alias] = {str(ref.get("property")): first.get(str(ref.get("property")))}
        if isinstance(aggregate, dict):
            link_type = aggregate.get("linkType")
            direction = aggregate.get("direction")
            property_name = aggregate.get("property")
            if isinstance(link_type, str) and isinstance(direction, str):
                rows = (link_values or {}).get((link_type, direction), ())
                values = [
                    row.get(property_name)
                    for row in rows
                    if isinstance(row, dict) and isinstance(property_name, str)
                ]
                aggregate_value = _aggregate_values(values, aggregate.get("function"))
            value = aggregate_value
            context["aggregate"] = aggregate_value
        expression = derived_config.get("expression")
        if isinstance(expression, str) and expression.strip():
            try:
                value = evaluate_cel(expression, context)
            except CelError:
                if aggregate_value is None:
                    value = None
        property_config = properties.get(name, {})
        value = _coerce_derived_value(value, property_config.get("dataType"))
        resolved[name] = value
        context[name] = value
    return resolved


def apply_materialized_derived_properties(
    config: dict[str, Any],
    data: dict[str, Any],
    *,
    link_values: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Persist materialized derived values into the object's data document.

    Only properties declared with ``derived.materialized: true`` are written;
    read-time derived properties stay computed on read. Expression-based
    materializations are refreshed on every write through ``build_object_data``;
    cross-link aggregates can be refreshed explicitly with the derived
    materialization service once their links exist.
    """

    names = {
        name
        for name, derived in derived_property_map(config).items()
        if derived.get("materialized") is True
    }
    if not names:
        return data
    subset = copy.deepcopy(config)
    properties = subset.get("properties")
    if isinstance(properties, list):
        subset["properties"] = [
            item for item in properties if isinstance(item, dict) and item.get("apiName") in names
        ]
    computed = apply_derived_properties(subset, data, link_values=link_values)
    for name in names:
        data[name] = computed.get(name)
    return data


def _sensitive_fields(config: dict[str, Any]) -> tuple[str, ...]:
    properties = _property_map(config)
    fields: list[str] = []
    for name, property_config in properties.items():
        if not isinstance(property_config, dict):
            continue
        classification = property_config.get("classification")
        if property_config.get("sensitive") is True or classification in {
            "confidential",
            "restricted",
        }:
            fields.append(str(name))
    return tuple(fields)


def _can_read_sensitive(principal: Principal) -> bool:
    return bool(
        principal.roles.intersection(MANAGER_ROLES) or Role.AUDITOR in principal.roles
    )


def apply_field_masking(
    view: ObjectView,
    config: dict[str, Any],
    principal: Principal,
) -> ObjectView:
    """Mask sensitive property values for principals without a privileged role."""

    if _can_read_sensitive(principal):
        return view
    masked = _sensitive_fields(config)
    if not masked:
        return view
    return replace(view, masked_fields=masked)


def apply_cell_markings(view: ObjectView, principal: Principal) -> ObjectView:
    """Mask cell-level marked values before any derived value is computed."""

    data, hidden = mask_cell_data(view.data, principal)
    if not hidden:
        return view
    return replace(
        view,
        data=data,
        masked_fields=tuple(set(view.masked_fields) | hidden),
    )


def apply_markings(
    view: ObjectView, config: dict[str, Any], principal: Principal
) -> ObjectView | None:
    """Hide objects or fields the principal is not cleared to see."""

    if not object_allowed(principal, config):
        return None
    hidden = masked_properties(principal, config)
    if not hidden:
        return view
    return replace(view, masked_fields=tuple(set(view.masked_fields) | hidden))


def apply_display_formatting(
    view: ObjectView,
    config: dict[str, Any],
) -> ObjectView:
    """Attach metadata-driven display hints without changing stored values."""

    formatted = format_display_values(config, view.data)
    if not formatted:
        return view
    return replace(view, display_values=formatted)


def apply_view_derived(
    view: ObjectView,
    config: dict[str, Any],
    *,
    link_values: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
) -> ObjectView:
    """Return a view with read-time derived properties merged into its data."""

    data = apply_derived_properties(config, view.data, link_values=link_values)
    if data is view.data:
        return view
    return replace(view, data=data)


def _coerce_derived_value(value: Any, data_type: Any) -> Any:
    if value is None:
        return None
    if not isinstance(data_type, dict):
        return _derived_json_value(value)
    type_name = data_type.get("type")
    try:
        if type_name in {"integer", "long"}:
            return int(value)
        if type_name in {"double", "decimal"}:
            return float(value)
        if type_name == "boolean":
            return bool(value)
        if type_name in {"string", "enum", "duration"}:
            return value if isinstance(value, str) else str(value)
        if type_name in _TEMPORAL_TYPE_NAMES:
            return value.isoformat() if hasattr(value, "isoformat") else str(value)
        if type_name == "array" and isinstance(value, (list, tuple)):
            item_type = data_type.get("itemType")
            return [_coerce_derived_value(item, item_type) for item in value]
    except (TypeError, ValueError):
        return None
    return _derived_json_value(value)


def _derived_json_value(value: Any) -> Any:
    if value is None or isinstance(value, _JSON_SCALARS):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _derived_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_derived_json_value(item) for item in value]
    return value


def _form_visible(property_config: dict[str, Any]) -> bool:
    projections = property_config.get("projections")
    if not isinstance(projections, dict):
        return True
    return projections.get("form", True) is not False


def shared_types_for(version: OntologyVersion) -> dict[str, dict[str, Any]]:
    spec = version.schema_json.get("spec")
    spec = spec if isinstance(spec, dict) else {}
    items = spec.get("sharedPropertyTypes")
    if not isinstance(items, list):
        return {}
    return {
        item["apiName"]: item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def _policy_allows_record(
    policies: Sequence[dict[str, Any]],
    principal: Principal,
    data: dict[str, Any],
) -> bool:
    """Python-side equivalent of object policy evaluation for single reads."""

    if not policies:
        return True
    roles = {role.value for role in principal.roles}
    eligible = [policy for policy in policies if roles.intersection(policy.get("roles") or [])]
    if not eligible:
        return False
    for policy in eligible:
        condition = py_cast(dict[str, Any], policy.get("condition") or {})
        name = condition.get("property")
        operator = condition.get("operator")
        expected = condition.get("value")
        if not isinstance(name, str) or not isinstance(expected, str):
            continue
        actual = data.get(name)
        if actual is None:
            continue
        try:
            if operator == "eq" and str(actual) == expected:
                return True
            if operator == "neq" and str(actual) != expected:
                return True
            if operator == "contains" and expected in str(actual):
                return True
            if operator in {"gt", "gte", "lt", "lte"}:
                left = Decimal(str(actual))
                right = Decimal(expected)
                if (
                    (operator == "gt" and left > right)
                    or (operator == "gte" and left >= right)
                    or (operator == "lt" and left < right)
                    or (operator == "lte" and left <= right)
                ):
                    return True
        except (InvalidOperation, ValueError, TypeError):
            continue
    return False


def policies_for_version(
    version: OntologyVersion, object_type: str
) -> list[dict[str, Any]]:
    """Object-level policies declared for one object type."""

    spec = version.schema_json.get("spec")
    if not isinstance(spec, dict):
        return []
    items = spec.get("objectPolicies") or []
    return [
        item
        for item in items
        if isinstance(item, dict) and item.get("objectType") == object_type
    ]


def title_for(config: dict[str, Any], data: dict[str, Any], primary_key: str) -> str:
    title_key = config.get("titleKey") or config.get("primaryKey")
    value = data.get(title_key) if isinstance(title_key, str) else None
    if value is None or value == "":
        value = primary_key
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    else:
        text = str(value)
    return text[:512]


def _title_for(config: dict[str, Any], data: dict[str, Any], primary_key: str) -> str:
    """Backward-compatible private alias used by tests and older callers."""

    return title_for(config, data, primary_key)


def _issue(path: str, code: str, message: str) -> ObjectValidationIssue:
    return ObjectValidationIssue(path=path, code=code, message=message)


def _validate_value_type(
    value: Any,
    config: dict[str, Any],
    path: str,
    issues: list[ObjectValidationIssue],
) -> None:
    """Apply reusable value-type constraints on top of the concrete data type."""

    if _is_number(value):
        minimum = config.get("minimum")
        maximum = config.get("maximum")
        if isinstance(minimum, (int, float)) and value < minimum:
            issues.append(
                _issue(path, "VALUE_TYPE_MIN", f"value is below minimum {minimum}")
            )
        if isinstance(maximum, (int, float)) and value > maximum:
            issues.append(
                _issue(path, "VALUE_TYPE_MAX", f"value is above maximum {maximum}")
            )
        scale = config.get("scale")
        if isinstance(scale, int):
            try:
                decimal_value = Decimal(str(value)).normalize()
                exponent = decimal_value.as_tuple().exponent
                if isinstance(exponent, int) and -exponent > scale:
                    issues.append(
                        _issue(path, "VALUE_TYPE_SCALE", f"value exceeds scale {scale}")
                    )
            except InvalidOperation:
                pass
        precision = config.get("precision")
        if isinstance(precision, int):
            try:
                digits = len(Decimal(str(value)).normalize().as_tuple().digits)
                if digits > precision:
                    issues.append(
                        _issue(path, "VALUE_TYPE_PRECISION", f"value exceeds precision {precision}")
                    )
            except InvalidOperation:
                pass

    base_type = config.get("baseType")
    if base_type == "date" and not _valid_date(value):
        issues.append(_issue(path, "VALUE_TYPE_DATE_INVALID", "value is not an ISO date"))
    elif base_type == "timestamp" and not _valid_timestamp(value):
        issues.append(_issue(path, "VALUE_TYPE_TIMESTAMP_INVALID", "value is not an ISO timestamp"))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_date(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _valid_time(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        time.fromisoformat(value)
    except ValueError:
        return False
    return True


def _validate_object_ref(value: Any, path: str, issues: list[ObjectValidationIssue]) -> None:
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        return
    if isinstance(value, dict) and isinstance(value.get("primaryKey"), (str, int)):
        return
    issues.append(_issue(path, "INVALID_TYPE", "expected an object reference"))


def _validate_value(
    data_type: dict[str, Any],
    value: Any,
    shared_types: dict[str, dict[str, Any]],
    path: str,
    issues: list[ObjectValidationIssue],
    *,
    depth: int = 0,
) -> None:
    if value is None:
        return
    if depth > 20:
        issues.append(_issue(path, "INVALID_TYPE", "nested data type is too deep"))
        return

    type_name = data_type.get("type")
    if not isinstance(type_name, str):
        issues.append(_issue(path, "UNKNOWN_DATA_TYPE", "property has no data type"))
        return

    if type_name == "string":
        if not isinstance(value, str):
            issues.append(_issue(path, "INVALID_TYPE", "expected a string"))
    elif type_name in {"integer", "long"}:
        if not isinstance(value, int) or isinstance(value, bool):
            issues.append(_issue(path, "INVALID_TYPE", "expected an integer"))
    elif type_name in {"double", "decimal"}:
        if not (
            _is_number(value) or (isinstance(value, str) and _NUMERIC_PATTERN.fullmatch(value))
        ):
            issues.append(_issue(path, "INVALID_TYPE", "expected a number"))
    elif type_name == "boolean":
        if not isinstance(value, bool):
            issues.append(_issue(path, "INVALID_TYPE", "expected a boolean"))
    elif type_name == "date":
        if not _valid_date(value):
            issues.append(_issue(path, "INVALID_TYPE", "expected an ISO date (YYYY-MM-DD)"))
    elif type_name == "timestamp":
        if not _valid_timestamp(value):
            issues.append(_issue(path, "INVALID_TYPE", "expected an ISO timestamp"))
    elif type_name == "time":
        if not _valid_time(value):
            issues.append(_issue(path, "INVALID_TYPE", "expected an ISO time"))
    elif type_name == "duration":
        if not isinstance(value, str):
            issues.append(_issue(path, "INVALID_TYPE", "expected a duration string"))
    elif type_name == "json":
        if not isinstance(value, _JSON_SCALARS + (dict, list)) and value is not None:
            issues.append(_issue(path, "INVALID_TYPE", "expected a JSON value"))
    elif type_name in {"geopoint", "attachment"}:
        if not isinstance(value, (str, dict)):
            issues.append(_issue(path, "INVALID_TYPE", f"expected a {type_name}"))
    elif type_name == "enum":
        values = data_type.get("values")
        allowed = values if isinstance(values, list) else []
        if value not in allowed:
            issues.append(
                _issue(
                    path, "INVALID_ENUM", f"value must be one of: {', '.join(map(str, allowed))}"
                )
            )
    elif type_name == "objectRef":
        _validate_object_ref(value, path, issues)
    elif type_name == "objectSet":
        if not isinstance(value, list):
            issues.append(_issue(path, "INVALID_TYPE", "expected a list of object references"))
        else:
            for index, item in enumerate(value):
                _validate_object_ref(item, f"{path}[{index}]", issues)
    elif type_name == "shared":
        shared_name = data_type.get("sharedPropertyType")
        shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
        if shared is None:
            issues.append(
                _issue(
                    path, "UNKNOWN_SHARED_TYPE", f"shared property type not found: {shared_name}"
                )
            )
            return
        shared_type = shared.get("dataType")
        if isinstance(shared_type, dict):
            _validate_value(shared_type, value, shared_types, path, issues, depth=depth + 1)
    elif type_name == "array":
        item_type = data_type.get("itemType")
        if not isinstance(value, list):
            issues.append(_issue(path, "INVALID_TYPE", "expected a list"))
        elif isinstance(item_type, dict):
            for index, item in enumerate(value):
                _validate_value(
                    item_type,
                    item,
                    shared_types,
                    f"{path}[{index}]",
                    issues,
                    depth=depth + 1,
                )
    elif type_name == "timeseries":
        if not isinstance(value, list):
            issues.append(_issue(path, "INVALID_TYPE", "expected a list of time-series points"))
        else:
            item_type = data_type.get("itemType")
            for index, point in enumerate(value):
                point_path = f"{path}[{index}]"
                if not isinstance(point, dict):
                    issues.append(_issue(point_path, "INVALID_TYPE", "expected a point object"))
                    continue
                if not _valid_timestamp(point.get("at")):
                    issues.append(
                        _issue(point_path, "INVALID_TIMESTAMP", "point needs an ISO timestamp 'at'")
                    )
                if isinstance(item_type, dict):
                    _validate_value(
                        item_type,
                        point.get("value"),
                        shared_types,
                        f"{point_path}.value",
                        issues,
                        depth=depth + 1,
                    )
    elif type_name == "struct":
        fields = data_type.get("fields")
        if not isinstance(value, dict):
            issues.append(_issue(path, "INVALID_TYPE", "expected an object"))
            return
        fields = fields if isinstance(fields, dict) else {}
        for key in value:
            if key not in fields:
                issues.append(_issue(f"{path}.{key}", "UNKNOWN_PROPERTY", f"unknown field: {key}"))
        for key, field_type in fields.items():
            if key not in value:
                continue
            if isinstance(field_type, dict):
                _validate_value(
                    field_type,
                    value[key],
                    shared_types,
                    f"{path}.{key}",
                    issues,
                    depth=depth + 1,
                )
    else:
        issues.append(_issue(path, "UNKNOWN_DATA_TYPE", f"unsupported data type: {type_name}"))


def quality_rules_for(version: Any) -> list[dict[str, Any]]:
    """Declared quality rules from a published ontology version."""

    if version is None:
        return []
    spec = version.schema_json.get("spec")
    if not isinstance(spec, dict):
        return []
    rules = spec.get("qualityRules")
    return [rule for rule in rules if isinstance(rule, dict)] if isinstance(rules, list) else []


def build_object_data(
    config: dict[str, Any],
    shared_types: dict[str, dict[str, Any]],
    supplied: dict[str, Any],
    *,
    existing: dict[str, Any] | None = None,
    allow_form_hidden: bool = False,
    quality_rules: Sequence[dict[str, Any]] = (),
) -> tuple[dict[str, Any], list[ObjectValidationIssue]]:
    """Merge defaults and validate object data.

    ``existing`` is provided for a partial update: supplied fields are merged
    over the current data and the merged document is validated as a whole.
    ``allow_form_hidden`` lets CSV imports write properties that are not shown
    in generated forms (for example arrays and non-shared structs).
    """

    properties = _property_map(config)
    derived_names = set(derived_property_map(config))
    primary_key = config.get("primaryKey")
    issues: list[ObjectValidationIssue] = []

    if existing is None:
        data: dict[str, Any] = {}
        for name, value in supplied.items():
            if name in {CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY}:
                data[name] = copy.deepcopy(value)
                continue
            property_config = properties.get(name)
            if property_config is None:
                issues.append(
                    _issue(f"data.{name}", "UNKNOWN_PROPERTY", f"unknown property: {name}")
                )
                continue
            if name in derived_names:
                issues.append(
                    _issue(
                        f"data.{name}",
                        "DERIVED_PROPERTY_READ_ONLY",
                        f"derived property is read-only: {name}",
                    )
                )
                continue
            if property_config.get("editOnly") is True:
                issues.append(
                    _issue(
                        f"data.{name}",
                        "EDIT_ONLY_ON_CREATE",
                        f"property is edit-only and cannot be set on creation: {name}",
                    )
                )
                continue
            if not allow_form_hidden and not _form_visible(property_config):
                issues.append(
                    _issue(
                        f"data.{name}",
                        "FORM_READ_ONLY",
                        f"property is not writable from manual entry: {name}",
                    )
                )
                continue
            data[name] = copy.deepcopy(value)

        for name, property_config in properties.items():
            if name in derived_names:
                continue
            if name not in data and "default" in property_config:
                data[name] = copy.deepcopy(property_config["default"])
    else:
        data = {
            key: copy.deepcopy(value) for key, value in existing.items() if key not in derived_names
        }
        for name, value in supplied.items():
            if name in {CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY}:
                data[name] = copy.deepcopy(value)
                continue
            property_config = properties.get(name)
            if property_config is None:
                issues.append(
                    _issue(f"data.{name}", "UNKNOWN_PROPERTY", f"unknown property: {name}")
                )
                continue
            if name in derived_names:
                issues.append(
                    _issue(
                        f"data.{name}",
                        "DERIVED_PROPERTY_READ_ONLY",
                        f"derived property is read-only: {name}",
                    )
                )
                continue
            if not allow_form_hidden and not _form_visible(property_config):
                issues.append(
                    _issue(
                        f"data.{name}",
                        "FORM_READ_ONLY",
                        f"property is not writable from manual entry: {name}",
                    )
                )
                continue
            if isinstance(primary_key, str) and name == primary_key:
                issues.append(
                    _issue(
                        f"data.{name}",
                        "PRIMARY_KEY_IMMUTABLE",
                        "primary key cannot be changed",
                    )
                )
                continue
            data[name] = copy.deepcopy(value)

    for name, property_config in properties.items():
        if name in derived_names or not property_config.get("required"):
            continue
        if name not in data or data[name] is None:
            issues.append(_issue(f"data.{name}", "REQUIRED", f"property is required: {name}"))

    if isinstance(primary_key, str):
        if primary_key not in data or data[primary_key] in (None, ""):
            issues.append(
                _issue(f"data.{primary_key}", "REQUIRED", f"primary key is required: {primary_key}")
            )
        elif not isinstance(data[primary_key], (str, int)) or isinstance(data[primary_key], bool):
            issues.append(
                _issue(
                    f"data.{primary_key}",
                    "INVALID_TYPE",
                    "primary key must be a string or integer",
                )
            )
        elif len(str(data[primary_key])) > 255:
            issues.append(
                _issue(f"data.{primary_key}", "VALUE_TOO_LONG", "primary key exceeds 255 chars")
            )

    for name, value in data.items():
        if name in derived_names:
            continue
        property_config = properties.get(name)
        if property_config is None:
            continue
        data_type = property_config.get("dataType")
        if isinstance(data_type, dict):
            _validate_value(data_type, value, shared_types, f"data.{name}", issues)
        value_type_config = property_config.get("_valueTypeConfig")
        if isinstance(value_type_config, dict):
            _validate_value_type(value, value_type_config, f"data.{name}", issues)

    for violation in evaluate_write_quality(
        quality_rules, str(config.get("apiName") or ""), data
    ):
        if violation.enforcement == "block":
            issues.append(
                ObjectValidationIssue(
                    path=f"data.{violation.property}",
                    code="QUALITY_RULE_FAILED",
                    message=f"{violation.rule}: {violation.message}",
                )
            )

    data = apply_materialized_derived_properties(config, data)
    return data, issues


class ObjectService:
    """Project-scoped object instance operations.

    Writes lock the project row, then re-check idempotency and object revision
    before mutating. A successful write commits the object, audit event,
    outbox event, and idempotency record in one transaction.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def list_objects(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
        query: str | None = None,
        filters: Sequence[ObjectFilter] = (),
        sorts: Sequence[ObjectSort] = (),
        include_archived: bool = False,
    ) -> ObjectPage:
        self._validate_page(limit, offset)
        type_index, _, _, query_filters, order_by = self._prepare_list_query(
            project_id,
            object_type,
            principal,
            query=query,
            filters=filters,
            sorts=sorts,
            include_archived=include_archived,
        )

        total = self.session.scalar(
            select(func.count()).select_from(ObjectRecord).where(*query_filters)
        )
        rows = list(
            self.session.scalars(
                select(ObjectRecord)
                .where(*query_filters)
                .order_by(*order_by)
                .limit(limit)
                .offset(offset)
            )
        )
        grouped = self._link_aggregate_values(project_id, rows, type_index, principal)
        allowed_ids = self._propagation_allowed_ids(
            project_id, object_type, [row.id for row in rows], principal
        )
        items: list[ObjectView] = []
        for row in rows:
            if row.id not in allowed_ids:
                continue
            view = apply_display_formatting(
                apply_field_masking(
                    apply_view_derived(
                        apply_cell_markings(ObjectView.from_record(row), principal),
                        type_index.config_json,
                        link_values={
                            key: values.get(row.id, []) for key, values in grouped.items()
                        },
                    ),
                    type_index.config_json,
                    principal,
                ),
                type_index.config_json,
            )
            marked = apply_markings(view, type_index.config_json, principal)
            if marked is not None:
                items.append(marked)
        return ObjectPage(
            items=tuple(items),
            total=int(total or 0),
            limit=limit,
            offset=offset,
        )

    def iter_export(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        query: str | None = None,
        filters: Sequence[ObjectFilter] = (),
        sorts: Sequence[ObjectSort] = (),
        columns: Sequence[str] = (),
    ) -> Iterator[str]:
        """Stream the filtered object list as CSV.

        Authorization and column validation run eagerly so the router can still
        return 403/404/422 before the streaming response starts. The CSV always
        starts with the primary key, then the requested list columns (the same
        ``cols`` configuration the Web table uses), then ``updatedAt``.
        """

        type_index, properties, shared_types, query_filters, order_by = self._prepare_list_query(
            project_id,
            object_type,
            principal,
            query=query,
            filters=filters,
            sorts=sorts,
        )
        selected = self._export_columns(type_index, properties, shared_types, columns)
        statement = (
            select(ObjectRecord)
            .where(*query_filters)
            .order_by(*order_by)
            .execution_options(yield_per=_EXPORT_BATCH)
        )
        return self._export_rows(
            statement, type_index.config_json, selected, principal, project_id, object_type
        )

    def _export_rows(
        self,
        statement: Select[Any],
        type_config: dict[str, Any],
        columns: Sequence[str],
        principal: Principal,
        project_id: uuid.UUID | None = None,
        object_type: str | None = None,
    ) -> Iterator[str]:
        primary_key = str(type_config.get("primaryKey") or "")
        title_key = str(type_config.get("titleKey") or primary_key)
        include_title = bool(title_key) and title_key != primary_key
        header = ["primaryKey"]
        if include_title:
            header.append("title")
        header.extend(columns)
        header.append("updatedAt")

        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(header)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)

        export_rows: list[ObjectRecord] = list(self.session.execute(statement).scalars())
        export_allowed = (
            self._propagation_allowed_ids(
                project_id, object_type, [row.id for row in export_rows], principal
            )
            if project_id is not None and object_type is not None
            else {row.id for row in export_rows}
        )
        record: ObjectRecord
        for record in export_rows:
            if not object_allowed(principal, type_config) or record.id not in export_allowed:
                continue
            view = apply_field_masking(
                apply_view_derived(
                    apply_cell_markings(ObjectView.from_record(record), principal),
                    type_config,
                ),
                type_config,
                principal,
            )
            marked = apply_markings(view, type_config, principal)
            if marked is None:
                continue
            view = marked
            row: list[Any] = [view.primary_key]
            if include_title:
                row.append(view.title)
            for column in columns:
                row.append(_csv_value(view.data.get(column)))
            row.append(view.updated_at.isoformat())
            writer.writerow(row)
            if buffer.tell() >= 64 * 1024:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

        remaining = buffer.getvalue()
        if remaining:
            yield remaining

    def _prepare_list_query(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        query: str | None,
        filters: Sequence[ObjectFilter],
        sorts: Sequence[ObjectSort],
        include_archived: bool = False,
    ) -> tuple[ObjectTypeIndex, dict[str, Any], dict[str, Any], list[Any], list[Any]]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        shared_types = self._shared_types(version)
        properties = _property_map(type_index.config_json)
        policies = policies_for_version(version, object_type)

        if len(filters) > _MAX_FILTERS:
            raise InvalidObjectQuery(
                f"at most {_MAX_FILTERS} filters are allowed",
                details=[{"count": len(filters)}],
            )
        if len(sorts) > _MAX_SORTS:
            raise InvalidObjectQuery(
                f"at most {_MAX_SORTS} sorts are allowed",
                details=[{"count": len(sorts)}],
            )

        query_filters = _object_query_filters(
            project.id,
            object_type,
            properties,
            shared_types,
            filters,
            query=query,
            include_archived=include_archived,
            policies=policies,
            principal=principal,
        )

        order_by: list[Any] = []
        for sort_item in sorts:
            property_config = properties.get(sort_item.property)
            if property_config is None:
                raise InvalidObjectQuery(
                    f"unknown sort property: {sort_item.property}",
                    details=[{"field": sort_item.property}],
                )
            data_type = resolve_data_type(property_config.get("dataType"), shared_types)
            derived = property_config.get("derived")
            derived_expression: Any | None = None
            if isinstance(derived, dict):
                derived_expression = compile_derived_sql(
                    derived.get("expression"),
                    properties,
                    shared_types,
                    link_refs=derived.get("linkRefs"),
                    object_type=object_type,
                )
                if derived_expression is None:
                    raise InvalidObjectQuery(
                        "sorting is not supported for this derived expression",
                        details=[{"field": sort_item.property}],
                    )
            expression = _sort_expression(
                data_type, sort_item.property, text_expression=derived_expression
            )
            ordered = expression.asc() if sort_item.direction == "asc" else expression.desc()
            order_by.append(ordered.nulls_last())
        if not order_by:
            rank = _search_rank(query or "")
            if rank is not None:
                order_by.append(rank.asc())
            order_by.append(ObjectRecord.updated_at.desc())
        order_by.extend([ObjectRecord.updated_at.desc(), ObjectRecord.primary_key.asc()])
        return type_index, properties, shared_types, query_filters, order_by

    def _export_columns(
        self,
        type_index: ObjectTypeIndex,
        properties: dict[str, Any],
        shared_types: dict[str, Any],
        columns: Sequence[str],
    ) -> list[str]:
        primary_key = str(type_index.config_json.get("primaryKey") or "")
        title_key = str(type_index.config_json.get("titleKey") or primary_key)
        excluded = {primary_key, title_key}
        resolved: list[str] = []
        for column in columns:
            if column in excluded or column in resolved:
                continue
            if column not in properties:
                raise InvalidObjectQuery(
                    f"unknown export column: {column}",
                    details=[{"field": column}],
                )
            resolved.append(column)
        if columns:
            return resolved

        for name, config in properties.items():
            if name in excluded or name in resolved:
                continue
            if isinstance(config.get("derived"), dict):
                continue
            data_type = resolve_data_type(config.get("dataType"), shared_types)
            if isinstance(data_type, dict) and data_type.get("type") == "json":
                continue
            resolved.append(name)
            if len(resolved) == 5:
                break
        return resolved

    def aggregate_objects(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        filters: Sequence[ObjectFilter] = (),
        group_by: Sequence[str] = (),
        metrics: Sequence[AggregateMetric] = (),
        limit: int = 100,
        offset: int = 0,
    ) -> ObjectAggregateResult:
        """Aggregate objects with the same filter language as list_objects."""

        self._validate_aggregate_page(limit, offset)
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        shared_types = self._shared_types(version)
        properties = _property_map(type_index.config_json)
        policies = policies_for_version(version, object_type)

        if len(filters) > _MAX_FILTERS:
            raise InvalidAggregateQuery(
                f"at most {_MAX_FILTERS} filters are allowed",
                details=[{"count": len(filters)}],
            )
        if len(group_by) > _MAX_GROUP_BY:
            raise InvalidAggregateQuery(
                f"at most {_MAX_GROUP_BY} group-by properties are allowed",
                details=[{"count": len(group_by)}],
            )
        if len(metrics) > _MAX_AGGREGATE_METRICS:
            raise InvalidAggregateQuery(
                f"at most {_MAX_AGGREGATE_METRICS} metrics are allowed",
                details=[{"count": len(metrics)}],
            )
        if not metrics:
            raise InvalidAggregateQuery("at least one aggregate metric is required")

        normalized_group_by = _validate_group_by(group_by, properties, shared_types, object_type)
        derived_sql = {
            name: sql
            for name in set(normalized_group_by)
            | {metric.property for metric in metrics if metric.property}
            if (sql := _queryable_derived_sql(name, properties, shared_types, object_type)) is not None
        }
        expressions, aliases, type_names = _aggregate_expressions(
            metrics,
            properties,
            shared_types,
            derived_sql,
        )

        query_filters = _object_query_filters(
            project.id,
            object_type,
            properties,
            shared_types,
            filters,
            policies=policies,
            principal=principal,
        )
        total = self.session.scalar(
            select(func.count()).select_from(ObjectRecord).where(*query_filters)
        )

        group_expressions = []
        for index, name in enumerate(normalized_group_by):
            compiled = derived_sql.get(name)
            source = compiled if compiled is not None else ObjectRecord.data[name].astext
            group_expressions.append(source.label(f"group_{index}"))
        statement = select(*group_expressions, *expressions).where(*query_filters)
        if group_expressions:
            statement = (
                statement.group_by(*group_expressions)
                .order_by(*[expression.asc().nulls_last() for expression in group_expressions])
                .limit(limit)
                .offset(offset)
            )
        rows = self.session.execute(statement).all()

        result_rows = tuple(
            ObjectAggregateRow(
                group={
                    name: row._mapping[f"group_{index}"]
                    for index, name in enumerate(normalized_group_by)
                },
                metrics={
                    alias: _aggregate_output_value(metric, type_name, row._mapping[alias])
                    for metric, alias, type_name in zip(
                        metrics,
                        aliases,
                        type_names,
                        strict=True,
                    )
                },
            )
            for row in rows
        )
        return ObjectAggregateResult(
            object_type=object_type,
            total=int(total or 0),
            group_by=tuple(normalized_group_by),
            metrics=tuple(metrics),
            rows=result_rows,
            limit=limit,
            offset=offset,
        )

    def facet_objects(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        query: str | None = None,
        filters: Sequence[ObjectFilter] = (),
        facets: Sequence[str] = (),
        limit: int = 10,
    ) -> ObjectFacetResult:
        """Return value counts for up to three scalar properties."""

        if limit < 1 or limit > _MAX_FACET_LIMIT:
            raise InvalidFacetQuery(f"facet limit must be between 1 and {_MAX_FACET_LIMIT}")
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        shared_types = self._shared_types(version)
        properties = _property_map(type_index.config_json)
        policies = policies_for_version(version, object_type)

        if len(filters) > _MAX_FILTERS:
            raise InvalidFacetQuery(
                f"at most {_MAX_FILTERS} filters are allowed",
                details=[{"count": len(filters)}],
            )
        normalized_facets = _validate_facets(facets, properties, shared_types, object_type)
        query_filters = _object_query_filters(
            project.id,
            object_type,
            properties,
            shared_types,
            filters,
            query=query,
            policies=policies,
            principal=principal,
        )
        total = self.session.scalar(
            select(func.count()).select_from(ObjectRecord).where(*query_filters)
        )

        result_facets: list[ObjectFacet] = []
        for name, kind in normalized_facets:
            derived_sql = _queryable_derived_sql(name, properties, shared_types, object_type)
            if kind == "array":
                result_facets.append(
                    ObjectFacet(
                        property=name,
                        kind="array",
                        values=self._array_facet_values(name, query_filters, limit),
                    )
                )
            elif kind == "range":
                result_facets.append(
                    ObjectFacet(
                        property=name,
                        kind="range",
                        values=self._range_facet_values(name, query_filters, derived_sql),
                    )
                )
            else:
                value = derived_sql if derived_sql is not None else ObjectRecord.data[name].astext
                count = func.count().label("facet_count")
                statement = (
                    select(value.label("facet_value"), count)
                    .where(*query_filters, value.is_not(None))
                    .group_by(value)
                    .order_by(count.desc(), value.asc())
                    .limit(limit)
                )
                rows = self.session.execute(statement).all()
                result_facets.append(
                    ObjectFacet(
                        property=name,
                        kind="scalar",
                        values=tuple(
                            ObjectFacetValue(
                                value=str(row._mapping["facet_value"]),
                                count=int(row._mapping["facet_count"]),
                            )
                            for row in rows
                        ),
                    )
                )

        return ObjectFacetResult(
            object_type=object_type,
            total=int(total or 0),
            facets=tuple(result_facets),
            limit=limit,
        )

    _RANGE_BUCKET_COUNT = 4

    def _array_facet_values(
        self,
        name: str,
        query_filters: list[Any],
        limit: int,
    ) -> tuple[ObjectFacetValue, ...]:
        """Count per-element values of a scalar array property (§9.55)."""

        elements = func.jsonb_array_elements_text(ObjectRecord.data[name]).table_valued(
            "value", lateral=True
        )
        count = func.count().label("facet_count")
        statement = (
            select(elements.c.value.label("facet_value"), count)
            .select_from(ObjectRecord)
            .join(elements, ObjectRecord.data[name].is_not(None))
            .where(*query_filters)
            .group_by(elements.c.value)
            .order_by(count.desc(), elements.c.value.asc())
            .limit(limit)
        )
        rows = self.session.execute(statement).all()
        return tuple(
            ObjectFacetValue(
                value=str(row._mapping["facet_value"]),
                count=int(row._mapping["facet_count"]),
            )
            for row in rows
        )

    def _range_facet_values(
        self,
        name: str,
        query_filters: list[Any],
        expression: Any | None = None,
    ) -> tuple[ObjectFacetValue, ...]:
        """Bucket a numeric property into equal-width ranges (§9.55)."""

        numeric = expression if expression is not None else cast(ObjectRecord.data[name].astext, Numeric)
        bounds = self.session.execute(
            select(func.min(numeric), func.max(numeric)).where(
                *query_filters,
                numeric.is_not(None),
            )
        ).one()
        minimum = bounds._mapping["min"]
        maximum = bounds._mapping["max"]
        if minimum is None or maximum is None:
            return ()
        total_count = self.session.scalar(
            select(func.count())
            .select_from(ObjectRecord)
            .where(
                *query_filters,
                numeric.is_not(None),
            )
        )
        if minimum == maximum:
            return (
                ObjectFacetValue(
                    value=f"{_format_number(minimum)} – {_format_number(maximum)}",
                    count=int(total_count or 0),
                    lower=float(minimum),
                    upper=float(maximum),
                    upper_inclusive=True,
                ),
            )
        bucket_index = func.width_bucket(numeric, minimum, maximum, self._RANGE_BUCKET_COUNT)
        count = func.count().label("facet_count")
        rows = self.session.execute(
            select(bucket_index.label("bucket"), count)
            .where(*query_filters, numeric.is_not(None))
            .group_by(bucket_index)
            .order_by(bucket_index)
        ).all()
        # PostgreSQL 的 width_bucket 把等于上界的值放进 n+1 桶——收拢回最后一桶。
        bucket_counts: dict[int, int] = {}
        for row in rows:
            index = min(int(row._mapping["bucket"]), self._RANGE_BUCKET_COUNT)
            bucket_counts[index] = bucket_counts.get(index, 0) + int(row._mapping["facet_count"])
        width = (maximum - minimum) / self._RANGE_BUCKET_COUNT
        values: list[ObjectFacetValue] = []
        for index in sorted(bucket_counts):
            count_value = bucket_counts[index]
            lower = minimum + (index - 1) * width
            is_last = index == self._RANGE_BUCKET_COUNT
            upper = maximum if is_last else minimum + index * width
            label = f"{_format_number(lower)} – {_format_number(upper)}"
            values.append(
                ObjectFacetValue(
                    value=label,
                    count=count_value,
                    lower=float(lower),
                    upper=float(upper),
                    upper_inclusive=is_last,
                )
            )
        return tuple(values)

    def get_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
    ) -> ObjectView:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        record = self._active_record(project.id, object_type, primary_key)
        if not object_allowed(principal, type_index.config_json):
            raise ObjectNotFound(object_type, primary_key)
        policies = policies_for_version(version, object_type)
        if not _policy_allows_record(policies, principal, record.data):
            raise ObjectNotFound(object_type, primary_key)
        if not self._propagation_allowed_ids(project.id, object_type, [record.id], principal):
            raise ObjectNotFound(object_type, primary_key)
        grouped = self._link_aggregate_values(
            project.id, (record,), type_index, principal
        )
        link_values = {key: values.get(record.id, []) for key, values in grouped.items()}
        view = apply_display_formatting(
            apply_field_masking(
                apply_view_derived(
                    apply_cell_markings(ObjectView.from_record(record), principal),
                    type_index.config_json,
                    link_values=link_values,
                ),
                type_index.config_json,
                principal,
            ),
            type_index.config_json,
        )
        marked = apply_markings(view, type_index.config_json, principal)
        assert marked is not None  # object_allowed was checked above
        return marked

    def list_links(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        link_type: str,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
        direction: Literal["outgoing", "incoming"] | None = None,
    ) -> ObjectLinkPage:
        self._validate_page(limit, offset)
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        self._object_type_index(version, object_type)
        link_index = self._link_type_index(version, link_type)
        record = self._active_record(project.id, object_type, primary_key)

        outgoing = link_index.from_type == object_type
        incoming = link_index.to_type == object_type
        items: list[ObjectLinkView] = []

        if outgoing and direction in {None, "outgoing"}:
            items.extend(
                self._link_rows(
                    project.id,
                    link_type,
                    ObjectLink.from_object_id == record.id,
                    ObjectLink.to_object_id,
                    "outgoing",
                    principal,
                )
            )
        if incoming and direction in {None, "incoming"}:
            items.extend(
                self._link_rows(
                    project.id,
                    link_type,
                    ObjectLink.to_object_id == record.id,
                    ObjectLink.from_object_id,
                    "incoming",
                    principal,
                )
            )

        if not self._propagation_allowed_ids(
            project.id, object_type, [record.id], principal
        ):
            items = []
        by_type: dict[str, list[uuid.UUID]] = {}
        for item in items:
            by_type.setdefault(item.object.object_type, []).append(item.object.id)
        visible_ids: set[uuid.UUID] = set()
        for linked_type, linked_ids in by_type.items():
            visible_ids.update(
                self._propagation_allowed_ids(project.id, linked_type, linked_ids, principal)
            )
        items = [item for item in items if item.object.id in visible_ids]
        items.sort(key=lambda item: (item.object.title.lower(), str(item.link_id)))
        total = len(items)
        return ObjectLinkPage(
            links=tuple(items[offset : offset + limit]),
            total=total,
            limit=limit,
            offset=offset,
        )

    def list_object_audit(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
        *,
        limit: int = 50,
    ) -> tuple[ObjectAuditView, ...]:
        if limit < 1 or limit > 200:
            raise InvalidObjectQuery("limit must be between 1 and 200")
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        record = self._active_record(project.id, object_type, primary_key)
        if not object_allowed(principal, type_index.config_json):
            return ()
        hidden = masked_properties(principal, type_index.config_json)

        def mask_payload(payload: dict[str, Any] | None) -> dict[str, Any] | None:
            if payload is None or not hidden:
                return payload
            result = copy.deepcopy(payload)
            data = result.get("data")
            if isinstance(data, dict):
                for key in hidden:
                    if key in data:
                        data[key] = "••••"
            return result

        rows = self.session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project.id,
                AuditEvent.resource_type == "object",
                AuditEvent.resource_id == str(record.id),
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
        )
        return tuple(
            ObjectAuditView(
                id=row.id,
                event_type=row.event_type,
                actor_type=row.actor_type,
                actor_id=row.actor_id,
                before=mask_payload(row.before),
                after=mask_payload(row.after),
                event_metadata=copy.deepcopy(row.event_metadata),
                created_at=_to_utc_required(row.created_at),
            )
            for row in rows
        )

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def _quarantine_if_needed(
        self,
        project: Project,
        principal: Principal,
        object_type: str,
        data: dict[str, Any],
        quality_rules: Sequence[dict[str, Any]],
        *,
        primary_key: str | None = None,
        source: str = "manual",
    ) -> None:
        violations = [
            violation
            for violation in evaluate_write_quality(quality_rules, object_type, data)
            if violation.enforcement == "quarantine"
        ]
        if not violations:
            return
        row = quarantine_payload(
            self.session,
            project,
            principal,
            object_type=object_type,
            data=data,
            violations=violations,
            source=source,
            primary_key=primary_key,
            commit=True,
        )
        raise QualityQuarantined(row.id, violations)

    def create_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        data: dict[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ObjectView:
        action_type = f"system:create:{object_type}"
        request_hash = _request_hash("POST", object_type, None, data)

        self._require_human(principal)
        require_role(principal, OPERATOR_ROLES)
        require_api_key_scope(principal, OBJECT_WRITE_KEY_SCOPES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        self._require_risk_role(principal, type_index.config_json)

        cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
        if cached is not None:
            return cached
        UsageService(self.session).meter(project.tenant_id, "object_writes")

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
            if cached is not None:
                return cached

            version = self._require_published(project)
            type_index = self._object_type_index(version, object_type)
            self._require_risk_role(principal, type_index.config_json)
            shared_types = self._shared_types(version)
            self._quarantine_if_needed(
                project,
                principal,
                object_type,
                data,
                quality_rules_for(version),
                primary_key=str(data.get(type_index.primary_key)) if type_index.primary_key else None,
            )
            validated, issues = build_object_data(
                type_index.config_json,
                shared_types,
                data,
                quality_rules=quality_rules_for(version),
            )
            if issues:
                raise ObjectValidationFailed(issues)

            properties = _property_map(type_index.config_json)
            primary_key = str(validated[type_index.primary_key])
            self._check_unique(type_index, project.id, validated, primary_key)
            now = datetime.now(UTC)
            record = ObjectRecord(
                tenant_id=project.tenant_id,
                project_id=project.id,
                object_type=object_type,
                primary_key=primary_key,
                title=title_for(type_index.config_json, validated, primary_key),
                data=validated,
                revision=1,
                created_at=now,
                updated_at=now,
                search_vector=_search_vector_expression(
                    properties,
                    shared_types,
                    title_for(type_index.config_json, validated, primary_key),
                    primary_key,
                    validated,
                ),
            )
            self.session.add(record)
            try:
                self.session.flush()
            except IntegrityError as exc:
                raise ObjectAlreadyExists(object_type, primary_key) from exc

            view = apply_view_derived(
                ObjectView.from_record(record),
                type_index.config_json,
            )
            self._audit(
                project,
                principal,
                event_type="object.created",
                view=view,
                before=None,
                idempotency_key=idempotency_key,
            )
            self._outbox(project, "object.created", view, action_type, idempotency_key)
            self._remember(project, action_type, idempotency_key, request_hash, view)
            enqueue_semantic_index_object(self.session, project.id, object_type, primary_key)
            return view

    def update_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        data: dict[str, Any],
        expected_revision: int,
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ObjectView:
        action_type = f"system:update:{object_type}"
        request_hash = _request_hash("PATCH", object_type, primary_key, data)

        self._require_human(principal)
        require_role(principal, OPERATOR_ROLES)
        require_api_key_scope(principal, OBJECT_WRITE_KEY_SCOPES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        self._require_risk_role(principal, type_index.config_json)

        cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
        if cached is not None:
            return cached
        UsageService(self.session).meter(project.tenant_id, "object_writes")

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
            if cached is not None:
                return cached

            version = self._require_published(project)
            type_index = self._object_type_index(version, object_type)
            self._require_risk_role(principal, type_index.config_json)
            shared_types = self._shared_types(version)
            record = self._active_record(project.id, object_type, primary_key)
            if expected_revision != record.revision:
                raise ObjectRevisionConflict(expected_revision, record.revision)

            before = apply_view_derived(
                ObjectView.from_record(record),
                type_index.config_json,
            )
            self._quarantine_if_needed(
                project,
                principal,
                object_type,
                {**record.data, **data},
                quality_rules_for(version),
                primary_key=primary_key,
            )
            validated, issues = build_object_data(
                type_index.config_json,
                shared_types,
                data,
                existing=record.data,
                quality_rules=quality_rules_for(version),
            )
            if issues:
                raise ObjectValidationFailed(issues)

            validated_key = str(validated[type_index.primary_key])
            self._check_unique(
                type_index,
                project.id,
                validated,
                validated_key,
                exclude_id=record.id,
            )
            now = datetime.now(UTC)
            record.data = validated
            record.title = title_for(type_index.config_json, validated, validated_key)
            record.search_vector = _search_vector_expression(
                _property_map(type_index.config_json),
                shared_types,
                record.title,
                validated_key,
                validated,
            )
            record.revision += 1
            record.updated_at = now
            self.session.flush()

            view = apply_view_derived(
                ObjectView.from_record(record),
                type_index.config_json,
            )
            self._audit(
                project,
                principal,
                event_type="object.updated",
                view=view,
                before=before,
                idempotency_key=idempotency_key,
            )
            self._outbox(project, "object.updated", view, action_type, idempotency_key)
            self._remember(project, action_type, idempotency_key, request_hash, view)
            enqueue_semantic_index_object(self.session, project.id, object_type, primary_key)
            return view

    def archive_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        expected_revision: int,
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ObjectView:
        action_type = f"system:archive:{object_type}"
        request_hash = _request_hash("DELETE", object_type, primary_key, None)

        self._require_human(principal)
        require_role(principal, MANAGER_ROLES)
        require_api_key_scope(principal, OBJECT_WRITE_KEY_SCOPES)
        project = self._project(project_id, principal)
        self._require_published(project)

        cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
        if cached is not None:
            return cached

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
            if cached is not None:
                return cached

            record = self._active_record(project.id, object_type, primary_key)
            if expected_revision != record.revision:
                raise ObjectRevisionConflict(expected_revision, record.revision)

            before = ObjectView.from_record(record)
            now = datetime.now(UTC)
            record.deleted_at = now
            record.revision += 1
            record.updated_at = now
            self.session.flush()

            view = ObjectView.from_record(record)
            self._audit(
                project,
                principal,
                event_type="object.archived",
                view=view,
                before=before,
                idempotency_key=idempotency_key,
            )
            self._outbox(project, "object.archived", view, action_type, idempotency_key)
            self._remember(project, action_type, idempotency_key, request_hash, view)
            enqueue_semantic_index_object(self.session, project.id, object_type, primary_key)
            return view

    def restore_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        expected_revision: int,
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ObjectView:
        """Undo a soft archive, restoring the most recently archived record.

        The archived record keeps its id and data; only ``deleted_at`` is cleared
        and the revision bumped. A live object with the same primary key blocks
        the restore because the active-primary-key unique index would conflict.
        """
        action_type = f"system:restore:{object_type}"
        request_hash = _request_hash("POST", object_type, primary_key, None)

        self._require_human(principal)
        require_role(principal, MANAGER_ROLES)
        require_api_key_scope(principal, OBJECT_WRITE_KEY_SCOPES)
        project = self._project(project_id, principal)
        self._require_published(project)

        cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
        if cached is not None:
            return cached

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            cached = self._idempotent_result(project, action_type, idempotency_key, request_hash)
            if cached is not None:
                return cached

            record = self.session.scalar(
                select(ObjectRecord)
                .where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.primary_key == primary_key,
                    ObjectRecord.deleted_at.is_not(None),
                )
                .order_by(ObjectRecord.deleted_at.desc(), ObjectRecord.id.desc())
            )
            if record is None:
                raise ObjectNotFound(object_type, primary_key)
            if expected_revision != record.revision:
                raise ObjectRevisionConflict(expected_revision, record.revision)
            active = self.session.scalar(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.primary_key == primary_key,
                    ObjectRecord.deleted_at.is_(None),
                )
            )
            if active is not None:
                raise ObjectRestoreConflict(object_type, primary_key)

            before = ObjectView.from_record(record)
            now = datetime.now(UTC)
            record.deleted_at = None
            record.revision += 1
            record.updated_at = now
            self.session.flush()

            view = ObjectView.from_record(record)
            self._audit(
                project,
                principal,
                event_type="object.restored",
                view=view,
                before=before,
                idempotency_key=idempotency_key,
            )
            self._outbox(project, "object.restored", view, action_type, idempotency_key)
            self._remember(project, action_type, idempotency_key, request_hash, view)
            enqueue_semantic_index_object(self.session, project.id, object_type, primary_key)
            return view

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @contextmanager
    def _write(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    @staticmethod
    def _validate_page(limit: int, offset: int) -> None:
        if limit < 1 or limit > 200:
            raise InvalidObjectQuery("limit must be between 1 and 200")
        if offset < 0:
            raise InvalidObjectQuery("offset must be zero or greater")

    @staticmethod
    def _validate_aggregate_page(limit: int, offset: int) -> None:
        if limit < 1 or limit > 1000:
            raise InvalidAggregateQuery("aggregate limit must be between 1 and 1000")
        if offset < 0:
            raise InvalidAggregateQuery("aggregate offset must be zero or greater")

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

    def _active_project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool,
    ) -> Project:
        project = self._project(project_id, principal, lock=lock)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ObjectProjectArchived(project_id)
        return project

    def _require_published(self, project: Project) -> OntologyVersion:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            raise OntologyNotPublished(project.id)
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

    def _published_object_config(
        self, project_id: uuid.UUID, object_type: str, principal: Principal
    ) -> dict[str, Any]:
        project = self._project(project_id, principal)
        version = self._require_published(project)
        return self._object_type_index(version, object_type).config_json

    def _propagation_allowed_ids(
        self,
        project_id: uuid.UUID,
        object_type: str,
        record_ids: Sequence[uuid.UUID],
        principal: Principal,
    ) -> set[uuid.UUID]:
        project = self._project(project_id, principal)
        version = self._require_published(project)
        return allowed_record_ids(
            self.session, project.id, version, object_type, record_ids, principal
        )

    def _link_type_index(self, version: OntologyVersion, link_type: str) -> LinkTypeIndex:
        index = self.session.scalar(
            select(LinkTypeIndex).where(
                LinkTypeIndex.version_id == version.id,
                LinkTypeIndex.api_name == link_type,
            )
        )
        if index is None:
            raise LinkTypeNotFound(link_type)
        return index

    @staticmethod
    def _shared_types(version: OntologyVersion) -> dict[str, dict[str, Any]]:
        return shared_types_for(version)

    def _active_record(
        self, project_id: uuid.UUID, object_type: str, primary_key: str
    ) -> ObjectRecord:
        record = self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.primary_key == primary_key,
                ObjectRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise ObjectNotFound(object_type, primary_key)
        return record

    def _link_aggregate_values(
        self,
        project_id: uuid.UUID,
        records: Sequence[ObjectRecord],
        type_index: ObjectTypeIndex,
        principal: Principal | None = None,
    ) -> dict[tuple[str, str], dict[uuid.UUID, list[dict[str, Any]]]]:
        """Load linked-object data needed by cross-link derived aggregates."""

        derived_configs = [
            item["derived"]
            for item in (type_index.config_json.get("properties") or [])
            if isinstance(item, dict) and isinstance(item.get("derived"), dict)
        ]
        link_specs: list[dict[str, Any]] = []
        for config in derived_configs:
            aggregate = config.get("aggregate")
            if isinstance(aggregate, dict):
                link_specs.append(aggregate)
            link_refs = config.get("linkRefs")
            if isinstance(link_refs, dict):
                link_specs.extend(ref for ref in link_refs.values() if isinstance(ref, dict))
        if not link_specs or not records:
            return {}

        source_ids = {record.id for record in records}
        result: dict[tuple[str, str], dict[uuid.UUID, list[dict[str, Any]]]] = {}
        for aggregate in link_specs:
            link_type = aggregate.get("linkType")
            direction = aggregate.get("direction")
            if not isinstance(link_type, str) or direction not in {"outgoing", "incoming"}:
                continue
            source_column = (
                ObjectLink.from_object_id if direction == "outgoing" else ObjectLink.to_object_id
            )
            related_column = (
                ObjectLink.to_object_id if direction == "outgoing" else ObjectLink.from_object_id
            )
            rows = self.session.execute(
                select(source_column, ObjectRecord.id, ObjectRecord.data, ObjectRecord.object_type)
                .join(ObjectRecord, related_column == ObjectRecord.id)
                .where(
                    ObjectLink.project_id == project_id,
                    ObjectLink.link_type == link_type,
                    source_column.in_(source_ids),
                    ObjectRecord.deleted_at.is_(None),
                )
            ).all()
            key = (link_type, direction)
            grouped = result.setdefault(key, {})
            propagation_visible: dict[str, set[uuid.UUID]] = {}
            for source_id, linked_id, data, linked_type in rows:
                if isinstance(linked_type, str) and principal is not None:
                    if linked_type not in propagation_visible:
                        propagation_visible[linked_type] = self._propagation_allowed_ids(
                            project_id,
                            linked_type,
                            [row[1] for row in rows if row[3] == linked_type],
                            principal,
                        )
                    if linked_id not in propagation_visible[linked_type]:
                        continue
                    config = self._published_object_config(project_id, linked_type, principal)
                    if not object_allowed(principal, config):
                        continue
                    visible, _hidden = mask_cell_data(
                        dict(data) if isinstance(data, dict) else {}, principal
                    )
                else:
                    visible = dict(data) if isinstance(data, dict) else {}
                grouped.setdefault(uuid.UUID(str(source_id)), []).append(visible)
        return result

    def update_link_data(
        self,
        project_id: uuid.UUID,
        link_id: uuid.UUID,
        data: dict[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ObjectLinkView:
        """Set the properties of one link instance (R1-3b)."""

        require_role(principal, OPERATOR_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        link = self.session.scalar(
            select(ObjectLink).where(ObjectLink.id == link_id, ObjectLink.project_id == project.id)
        )
        if link is None:
            raise LinkNotFound(link_id)

        spec = version.schema_json.get("spec")
        spec = spec if isinstance(spec, dict) else {}
        link_types = spec.get("linkTypes") or []
        link_config = next(
            (
                item
                for item in link_types
                if isinstance(item, dict) and item.get("apiName") == link.link_type
            ),
            None,
        )
        link_properties = link_config.get("properties") if link_config else None
        if isinstance(link_properties, list) and link_properties:
            validated, issues = build_object_data(
                {"properties": link_properties}, {}, data, allow_form_hidden=True
            )
            if issues:
                raise ObjectValidationFailed(issues)
        else:
            # Link types without declared properties accept free-form data.
            validated = dict(data)

        link.data = validated
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="link.updated",
                resource_type="link",
                resource_id=str(link.id),
                after=validated,
                event_metadata={
                    "linkType": link.link_type,
                    "idempotencyKey": idempotency_key,
                },
            )
        )
        self.session.commit()
        return ObjectLinkView(
            link_id=link.id,
            link_type=link.link_type,
            direction="outgoing",
            object=ObjectSummary.from_record(link.to_object),
            data=dict(link.data),
        )

    def _link_rows(
        self,
        project_id: uuid.UUID,
        link_type: str,
        anchor_filter: Any,
        related_column: Any,
        direction: Literal["outgoing", "incoming"],
        principal: Principal | None = None,
    ) -> list[ObjectLinkView]:
        rows = self.session.execute(
            select(ObjectLink, ObjectRecord)
            .join(ObjectRecord, related_column == ObjectRecord.id)
            .where(
                ObjectLink.project_id == project_id,
                ObjectLink.link_type == link_type,
                anchor_filter,
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.title.asc(), ObjectLink.id.asc())
        )
        return [
            ObjectLinkView(
                link_id=link.id,
                link_type=link.link_type,
                direction=direction,
                object=ObjectSummary.from_record(record),
                data=dict(link.data),
            )
            for link, record in rows
            if principal is None
            or object_allowed(
                principal,
                self._published_object_config(project_id, record.object_type, principal),
            )
        ]

    def _check_unique(
        self,
        type_index: ObjectTypeIndex,
        project_id: uuid.UUID,
        data: dict[str, Any],
        primary_key: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        base = select(ObjectRecord.id).where(
            ObjectRecord.project_id == project_id,
            ObjectRecord.object_type == type_index.api_name,
            ObjectRecord.deleted_at.is_(None),
        )
        if exclude_id is not None:
            base = base.where(ObjectRecord.id != exclude_id)

        active_key = self.session.scalar(base.where(ObjectRecord.primary_key == primary_key))
        if active_key is not None:
            raise ObjectAlreadyExists(type_index.api_name, primary_key)

        issues: list[ObjectValidationIssue] = []
        for name, property_config in _property_map(type_index.config_json).items():
            if not property_config.get("unique"):
                continue
            value = data.get(name)
            if value is None:
                continue
            duplicate = self.session.scalar(
                base.where(ObjectRecord.data[name].astext == str(value)).limit(1)
            )
            if duplicate is not None:
                issues.append(
                    _issue(
                        f"data.{name}",
                        "DUPLICATE_VALUE",
                        f"value already exists for unique property: {name}",
                    )
                )
        if issues:
            raise ObjectValidationFailed(issues)

    @staticmethod
    def _require_human(principal: Principal) -> None:
        # API keys are explicit integration credentials minted by an owner or
        # admin (audited at creation), so they may drive the same writes as an
        # operator; agents remain excluded.
        if principal.actor_type not in {
            ActorType.USER,
            ActorType.DEVELOPMENT,
            ActorType.FDE_SUPPORT,
            ActorType.API_KEY,
        }:
            raise HumanSessionRequired()

    @staticmethod
    def _require_risk_role(principal: Principal, config: dict[str, Any]) -> None:
        governance = config.get("governance")
        governance = governance if isinstance(governance, dict) else {}
        risk_tier = governance.get("riskTier")
        if risk_tier in {"high", "critical"}:
            require_role(principal, BUILDER_ROLES)

    def _idempotent_result(
        self,
        project: Project,
        action_type: str,
        idempotency_key: str,
        request_hash: str,
    ) -> ObjectView | None:
        record = self.session.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.tenant_id == project.tenant_id,
                IdempotencyKey.project_id == project.id,
                IdempotencyKey.action_type == action_type,
                IdempotencyKey.idempotency_key == idempotency_key,
            )
        )
        if record is None:
            return None
        if record.request_hash != request_hash:
            raise IdempotencyConflict(idempotency_key, action_type)
        return ObjectView.from_dict(record.response_json)

    def _remember(
        self,
        project: Project,
        action_type: str,
        idempotency_key: str,
        request_hash: str,
        view: ObjectView,
    ) -> None:
        self.session.add(
            IdempotencyKey(
                tenant_id=project.tenant_id,
                project_id=project.id,
                action_type=action_type,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                response_json=view.to_dict(),
                resource_id=str(view.id),
            )
        )

    def _audit(
        self,
        project: Project,
        principal: Principal,
        *,
        event_type: str,
        view: ObjectView,
        before: ObjectView | None,
        idempotency_key: str,
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="object",
                resource_id=str(view.id),
                before=before.to_dict() if before is not None else None,
                after=view.to_dict(),
                grant_id=principal.grant_id,
                event_metadata={
                    "objectType": view.object_type,
                    "primaryKey": view.primary_key,
                    "idempotencyKey": idempotency_key,
                },
            )
        )

    def _outbox(
        self,
        project: Project,
        topic: str,
        view: ObjectView,
        action_type: str,
        idempotency_key: str,
    ) -> None:
        outbox_key = f"{action_type}:{idempotency_key}"
        if len(outbox_key) > 255:
            outbox_key = hashlib.sha256(outbox_key.encode("utf-8")).hexdigest()
        self.session.add(
            OutboxEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                topic=topic,
                payload={"action": action_type, "object": view.to_dict()},
                idempotency_key=outbox_key,
            )
        )
