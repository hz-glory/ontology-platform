"""Project-scoped saved object sets.

An object set stores a named query definition (search text, filters, sorts, and
default columns) for one object type. Definitions are validated against the
published ontology when saved and re-executed through :class:`ObjectService`
when run, so object permissions, project isolation, and derived-property rules
stay in one place.
"""

from __future__ import annotations

import copy
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, MEMBER_ROLES, OntologyVersionStatus, ProjectStatus
from odp_core.ids import uuid7
from odp_db.action_service import ActionValidationIssue
from odp_db.models import ObjectSet, ObjectTypeIndex, OntologyVersion, Project
from odp_db.object_service import (
    InvalidObjectQuery,
    ObjectFilter,
    ObjectPage,
    ObjectService,
    ObjectSort,
)
from odp_db.ontology_service import (
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectArchived,
    ProjectNotFound,
)

_API_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_FILTER_OPERATORS = frozenset({"eq", "neq", "in", "contains", "gt", "lt"})
_SORT_DIRECTIONS = frozenset({"asc", "desc"})
_DEFINITION_KEYS = frozenset({"query", "filters", "sorts", "columns"})
_FILTER_KEYS = frozenset({"property", "operator", "value"})
_SORT_KEYS = frozenset({"property", "direction"})
_MAX_FILTERS = 5
_MAX_SORTS = 2
_MAX_COLUMNS = 5
_MAX_QUERY = 200
_MAX_DESCRIPTION = 2000


class ObjectSetError(OntologyServiceError):
    """Base error raised by the saved object set service."""

    code = "OBJECT_SET_ERROR"
    status_code = 400


class ObjectSetNotFound(ObjectSetError):
    code = "OBJECT_SET_NOT_FOUND"
    status_code = 404

    def __init__(self, object_set_id: uuid.UUID) -> None:
        super().__init__(
            "object set not found",
            details=[{"objectSetId": str(object_set_id)}],
        )


class ObjectSetNameConflict(ObjectSetError):
    code = "OBJECT_SET_NAME_CONFLICT"
    status_code = 409

    def __init__(self, api_name: str) -> None:
        super().__init__(
            "object set apiName already exists in this project",
            details=[{"apiName": api_name}],
        )


class ObjectSetRevisionConflict(ObjectSetError):
    code = "OBJECT_SET_REVISION_CONFLICT"
    status_code = 409

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(
            "object set revision does not match",
            details=[{"expectedRevision": expected, "actualRevision": actual}],
        )


class ObjectSetValidationFailed(ObjectSetError):
    code = "INVALID_OBJECT_SET"
    status_code = 422

    def __init__(self, issues: Sequence[ActionValidationIssue]) -> None:
        super().__init__(
            "object set definition failed validation",
            details=[issue.to_dict() for issue in issues],
        )
        self.issues = tuple(issues)


@dataclass(frozen=True, slots=True)
class ObjectSetView:
    id: uuid.UUID
    project_id: uuid.UUID
    api_name: str
    display_name: str
    description: str | None
    object_type: str
    definition: dict[str, Any]
    revision: int
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: ObjectSet) -> ObjectSetView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            api_name=record.api_name,
            display_name=record.display_name,
            description=record.description,
            object_type=record.object_type,
            definition=copy.deepcopy(record.definition),
            revision=record.revision,
            created_by=record.created_by,
            updated_by=record.updated_by,
            created_at=_to_utc(record.created_at),
            updated_at=_to_utc(record.updated_at),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "apiName": self.api_name,
            "displayName": self.display_name,
            "description": self.description,
            "objectType": self.object_type,
            "definition": copy.deepcopy(self.definition),
            "revision": self.revision,
            "createdBy": self.created_by,
            "updatedBy": self.updated_by,
            "createdAt": self.created_at.isoformat(),
            "updatedAt": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class ObjectSetRun:
    object_set: ObjectSetView
    page: ObjectPage


class ObjectSetService:
    """Create, edit, delete, and run saved object sets."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.objects = ObjectService(session)

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------
    def list_object_sets(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        object_type: str | None = None,
    ) -> tuple[ObjectSetView, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        statement = select(ObjectSet).where(ObjectSet.project_id == project.id)
        if object_type is not None:
            statement = statement.where(ObjectSet.object_type == object_type)
        records = self.session.scalars(
            statement.order_by(ObjectSet.display_name.asc(), ObjectSet.api_name.asc())
        )
        return tuple(ObjectSetView.from_record(record) for record in records)

    def get_object_set(
        self,
        project_id: uuid.UUID,
        object_set_id: uuid.UUID,
        principal: Principal,
    ) -> ObjectSetView:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        return ObjectSetView.from_record(self._object_set(project, object_set_id))

    def run_object_set(
        self,
        project_id: uuid.UUID,
        object_set_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> ObjectSetRun:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        record = self._object_set(project, object_set_id)
        view = ObjectSetView.from_record(record)
        page = self.objects.list_objects(
            project.id,
            view.object_type,
            principal,
            limit=limit,
            offset=offset,
            query=_definition_query(view.definition),
            filters=_definition_filters(view.definition),
            sorts=_definition_sorts(view.definition),
        )
        return ObjectSetRun(object_set=view, page=page)

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------
    def create_object_set(
        self,
        project_id: uuid.UUID,
        *,
        api_name: str | None,
        display_name: str,
        description: str | None,
        object_type: str,
        definition: dict[str, Any],
        principal: Principal,
    ) -> ObjectSetView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        normalized = self._validate_definition(
            project,
            type_index,
            definition,
            principal,
        )
        resolved_name = _resolve_api_name(api_name)
        record = ObjectSet(
            tenant_id=project.tenant_id,
            project_id=project.id,
            api_name=resolved_name,
            display_name=_display_name(display_name),
            description=_description(description),
            object_type=object_type,
            definition=normalized,
            revision=1,
            created_by=principal.subject,
            updated_by=principal.subject,
        )
        self.session.add(record)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ObjectSetNameConflict(resolved_name) from exc
        return ObjectSetView.from_record(record)

    def update_object_set(
        self,
        project_id: uuid.UUID,
        object_set_id: uuid.UUID,
        *,
        display_name: str,
        description: str | None,
        object_type: str,
        definition: dict[str, Any],
        expected_revision: int,
        principal: Principal,
    ) -> ObjectSetView:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        record = self._object_set(project, object_set_id)
        if record.revision != expected_revision:
            raise ObjectSetRevisionConflict(expected_revision, record.revision)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        normalized = self._validate_definition(
            project,
            type_index,
            definition,
            principal,
        )
        record.display_name = _display_name(display_name)
        record.description = _description(description)
        record.object_type = object_type
        record.definition = normalized
        record.revision += 1
        record.updated_by = principal.subject
        self.session.commit()
        return ObjectSetView.from_record(record)

    def delete_object_set(
        self,
        project_id: uuid.UUID,
        object_set_id: uuid.UUID,
        *,
        expected_revision: int,
        principal: Principal,
    ) -> None:
        require_role(principal, BUILDER_ROLES)
        project = self._active_project(project_id, principal)
        record = self._object_set(project, object_set_id)
        if record.revision != expected_revision:
            raise ObjectSetRevisionConflict(expected_revision, record.revision)
        self.session.delete(record)
        self.session.commit()

    # ------------------------------------------------------------------
    # Validation / internals
    # ------------------------------------------------------------------
    def _validate_definition(
        self,
        project: Project,
        type_index: ObjectTypeIndex,
        raw: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        issues: list[ActionValidationIssue] = []
        definition = _normalize_definition(raw, issues)
        config = type_index.config_json
        properties = {
            item["apiName"]: item
            for item in config.get("properties", [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        }
        primary_key = config.get("primaryKey")
        title_key = config.get("titleKey")
        for column in definition["columns"]:
            if column not in properties:
                issues.append(
                    _issue(
                        f"definition.columns.{column}",
                        "UNKNOWN_PROPERTY",
                        f"unknown column property: {column}",
                    )
                )
            elif column in {primary_key, title_key}:
                issues.append(
                    _issue(
                        f"definition.columns.{column}",
                        "COLUMN_NOT_SELECTABLE",
                        "primary key and title key are always displayed",
                    )
                )
        if issues:
            raise ObjectSetValidationFailed(issues)

        try:
            self.objects.list_objects(
                project.id,
                type_index.api_name,
                principal,
                limit=1,
                query=_definition_query(definition),
                filters=_definition_filters(definition),
                sorts=_definition_sorts(definition),
            )
        except InvalidObjectQuery as exc:
            field = None
            if exc.details and isinstance(exc.details[0], dict):
                candidate = exc.details[0].get("field")
                if isinstance(candidate, str):
                    field = candidate
            issues.append(
                _issue(
                    f"definition.{field}" if field else "definition",
                    exc.code,
                    exc.message,
                )
            )
            raise ObjectSetValidationFailed(issues) from exc
        return definition

    def _project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active_project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        project = self._project(project_id, principal)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ProjectArchived(project_id)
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

    def _object_set(self, project: Project, object_set_id: uuid.UUID) -> ObjectSet:
        record = self.session.scalar(
            select(ObjectSet).where(
                ObjectSet.id == object_set_id,
                ObjectSet.project_id == project.id,
            )
        )
        if record is None:
            raise ObjectSetNotFound(object_set_id)
        return record


def _normalize_definition(
    raw: dict[str, Any],
    issues: list[ActionValidationIssue],
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        issues.append(_issue("definition", "INVALID_DEFINITION", "definition must be an object"))
        return {"query": "", "filters": [], "sorts": [], "columns": []}

    unknown = sorted(set(raw) - _DEFINITION_KEYS)
    for key in unknown:
        issues.append(
            _issue(
                f"definition.{key}",
                "UNKNOWN_FIELD",
                f"unknown definition field: {key}",
            )
        )

    query = raw.get("query", "")
    if not isinstance(query, str):
        issues.append(_issue("definition.query", "INVALID_QUERY", "query must be a string"))
        query = ""
    elif len(query.strip()) > _MAX_QUERY:
        issues.append(
            _issue(
                "definition.query",
                "QUERY_TOO_LONG",
                f"query must be at most {_MAX_QUERY} characters",
            )
        )
        query = query.strip()[:_MAX_QUERY]
    else:
        query = query.strip()

    raw_filters = raw.get("filters", [])
    filters: list[dict[str, str]] = []
    if not isinstance(raw_filters, list):
        issues.append(
            _issue("definition.filters", "INVALID_FILTERS", "filters must be a list")
        )
        raw_filters = []
    if len(raw_filters) > _MAX_FILTERS:
        issues.append(
            _issue(
                "definition.filters",
                "TOO_MANY_FILTERS",
                f"at most {_MAX_FILTERS} filters are allowed",
            )
        )
    for index, item in enumerate(raw_filters[:_MAX_FILTERS]):
        path = f"definition.filters[{index}]"
        if not isinstance(item, dict):
            issues.append(_issue(path, "INVALID_FILTER", "filter must be an object"))
            continue
        if set(item) != _FILTER_KEYS:
            issues.append(
                _issue(
                    path,
                    "INVALID_FILTER",
                    "filter must contain property, operator, and value",
                )
            )
            continue
        prop = item.get("property")
        operator = item.get("operator")
        value = item.get("value")
        if not isinstance(prop, str) or not prop:
            issues.append(_issue(f"{path}.property", "INVALID_FILTER", "property is required"))
            continue
        if operator not in _FILTER_OPERATORS:
            issues.append(
                _issue(
                    f"{path}.operator",
                    "INVALID_FILTER",
                    "operator must be eq, neq, in, contains, gt, or lt",
                )
            )
            continue
        if not isinstance(value, str):
            issues.append(_issue(f"{path}.value", "INVALID_FILTER", "value must be a string"))
            continue
        filters.append({"property": prop, "operator": operator, "value": value})

    raw_sorts = raw.get("sorts", [])
    sorts: list[dict[str, str]] = []
    if not isinstance(raw_sorts, list):
        issues.append(_issue("definition.sorts", "INVALID_SORTS", "sorts must be a list"))
        raw_sorts = []
    if len(raw_sorts) > _MAX_SORTS:
        issues.append(
            _issue(
                "definition.sorts",
                "TOO_MANY_SORTS",
                f"at most {_MAX_SORTS} sorts are allowed",
            )
        )
    for index, item in enumerate(raw_sorts[:_MAX_SORTS]):
        path = f"definition.sorts[{index}]"
        if not isinstance(item, dict):
            issues.append(_issue(path, "INVALID_SORT", "sort must be an object"))
            continue
        if set(item) != _SORT_KEYS:
            issues.append(
                _issue(path, "INVALID_SORT", "sort must contain property and direction")
            )
            continue
        prop = item.get("property")
        direction = item.get("direction")
        if not isinstance(prop, str) or not prop:
            issues.append(_issue(f"{path}.property", "INVALID_SORT", "property is required"))
            continue
        if direction not in _SORT_DIRECTIONS:
            issues.append(
                _issue(f"{path}.direction", "INVALID_SORT", "direction must be asc or desc")
            )
            continue
        sorts.append({"property": prop, "direction": direction})

    raw_columns = raw.get("columns", [])
    columns: list[str] = []
    if not isinstance(raw_columns, list):
        issues.append(
            _issue("definition.columns", "INVALID_COLUMNS", "columns must be a list")
        )
        raw_columns = []
    if len(raw_columns) > _MAX_COLUMNS:
        issues.append(
            _issue(
                "definition.columns",
                "TOO_MANY_COLUMNS",
                f"at most {_MAX_COLUMNS} columns are allowed",
            )
        )
    for index, item in enumerate(raw_columns[:_MAX_COLUMNS]):
        path = f"definition.columns[{index}]"
        if not isinstance(item, str) or not item:
            issues.append(_issue(path, "INVALID_COLUMNS", "column must be a property name"))
            continue
        if item in columns:
            issues.append(_issue(path, "DUPLICATE_COLUMN", f"duplicate column: {item}"))
            continue
        columns.append(item)

    return {
        "query": query,
        "filters": filters,
        "sorts": sorts,
        "columns": columns,
    }


def _definition_query(definition: dict[str, Any]) -> str | None:
    query = definition.get("query")
    return query if isinstance(query, str) and query else None


def _definition_filters(definition: dict[str, Any]) -> tuple[ObjectFilter, ...]:
    raw = definition.get("filters")
    if not isinstance(raw, list):
        return ()
    return tuple(
        ObjectFilter(str(item["property"]), str(item["operator"]), str(item["value"]))
        for item in raw
        if isinstance(item, dict)
        and isinstance(item.get("property"), str)
        and isinstance(item.get("operator"), str)
        and isinstance(item.get("value"), str)
    )


def _definition_sorts(definition: dict[str, Any]) -> tuple[ObjectSort, ...]:
    raw = definition.get("sorts")
    if not isinstance(raw, list):
        return ()
    return tuple(
        ObjectSort(str(item["property"]), str(item["direction"]))
        for item in raw
        if isinstance(item, dict)
        and isinstance(item.get("property"), str)
        and isinstance(item.get("direction"), str)
    )


def _resolve_api_name(value: str | None) -> str:
    if value is None or not value.strip():
        return f"view_{uuid7().hex[:12]}"
    candidate = value.strip()
    if not _API_NAME.fullmatch(candidate):
        raise ObjectSetValidationFailed(
            [
                _issue(
                    "apiName",
                    "INVALID_API_NAME",
                    "apiName must start with a letter and use only letters, digits, or underscores",
                )
            ]
        )
    return candidate


def _display_name(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        raise ObjectSetValidationFailed(
            [_issue("displayName", "INVALID_DISPLAY_NAME", "displayName is required")]
        )
    if len(candidate) > 255:
        raise ObjectSetValidationFailed(
            [
                _issue(
                    "displayName",
                    "DISPLAY_NAME_TOO_LONG",
                    "displayName must be at most 255 characters",
                )
            ]
        )
    return candidate


def _description(value: str | None) -> str | None:
    if value is None:
        return None
    candidate = value.strip()
    if not candidate:
        return None
    if len(candidate) > _MAX_DESCRIPTION:
        raise ObjectSetValidationFailed(
            [
                _issue(
                    "description",
                    "DESCRIPTION_TOO_LONG",
                    f"description must be at most {_MAX_DESCRIPTION} characters",
                )
            ]
        )
    return candidate


def _issue(path: str, code: str, message: str) -> ActionValidationIssue:
    return ActionValidationIssue(path=path, code=code, message=message)


def _to_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
