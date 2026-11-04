"""Read-only Query Type execution.

Query Types are declared in the ontology pack. This service validates their
inputs, enforces the SQL guardrails, executes the statement in a read-only
transaction with a statement timeout and row limit, and projects the result to
the declared output type.
"""

from __future__ import annotations

import copy
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from datetime import time as time_value
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_core.ontology.query_sql import QuerySqlError, validate_query_sql
from odp_core.settings import get_settings
from odp_db.action_service import (
    ActionParameterView,
    ActionValidationIssue,
    build_parameter_schema,
    parameter_views,
    validate_parameters,
)
from odp_db.models import OntologyVersion, Project
from odp_db.object_service import shared_types_for
from odp_db.ontology_service import OntologyNotPublished, OntologyServiceError, ProjectNotFound

_JSON_SCALARS = (str, int, float, bool)


class QueryServiceError(OntologyServiceError):
    """Base error raised by the query execution service."""

    code = "QUERY_ERROR"
    status_code = 400


class QueryTypeNotFound(QueryServiceError):
    code = "QUERY_TYPE_NOT_FOUND"
    status_code = 404

    def __init__(self, query_type: str) -> None:
        super().__init__(
            "query type not found",
            details=[{"apiName": query_type}],
        )


class QueryValidationFailed(QueryServiceError):
    code = "QUERY_VALIDATION_FAILED"
    status_code = 422

    def __init__(self, issues: Sequence[ActionValidationIssue]) -> None:
        super().__init__(
            "query inputs failed validation",
            details=[issue.to_dict() for issue in issues],
        )
        self.issues = tuple(issues)


class QuerySqlRejected(QueryServiceError):
    code = "QUERY_SQL_REJECTED"
    status_code = 400

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class QueryImplementationUnavailable(QueryServiceError):
    code = "QUERY_IMPLEMENTATION_UNAVAILABLE"
    status_code = 400


class QueryExecutionFailed(QueryServiceError):
    code = "QUERY_EXECUTION_FAILED"
    status_code = 400


class QueryTimeout(QueryExecutionFailed):
    code = "QUERY_TIMEOUT"
    status_code = 504


class QueryResultInvalid(QueryServiceError):
    code = "QUERY_RESULT_INVALID"
    status_code = 500


class QueryLimitInvalid(QueryServiceError):
    code = "QUERY_LIMIT_INVALID"
    status_code = 400


@dataclass(frozen=True, slots=True)
class QueryContract:
    query_type: str
    display_name: str
    description: str | None
    version: int
    input_schema: dict[str, Any]
    inputs: tuple[ActionParameterView, ...]
    output: dict[str, Any]
    projections: dict[str, Any]
    language: str
    ref: str | None
    has_inline_sql: bool
    query_config: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "queryType": self.query_type,
            "displayName": self.display_name,
            "description": self.description,
            "version": self.version,
            "inputSchema": copy.deepcopy(self.input_schema),
            "inputs": [item.to_dict() for item in self.inputs],
            "output": copy.deepcopy(self.output),
            "projections": copy.deepcopy(self.projections),
            "implementation": {
                "language": self.language,
                "ref": self.ref,
            },
            "sqlAvailable": self.has_inline_sql,
        }


@dataclass(frozen=True, slots=True)
class QueryResult:
    query_type: str
    display_name: str
    version: int
    output: dict[str, Any]
    result: Any
    row_count: int
    truncated: bool
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "queryType": self.query_type,
            "displayName": self.display_name,
            "version": self.version,
            "output": copy.deepcopy(self.output),
            "outputType": self.output.get("type"),
            "result": self.result,
            "rowCount": self.row_count,
            "truncated": self.truncated,
            "durationMs": self.duration_ms,
        }


class QueryService:
    """Execute declarative Query Types from the published ontology."""

    def __init__(
        self,
        session: Session,
        *,
        default_limit: int | None = None,
        max_limit: int | None = None,
        timeout_ms: int | None = None,
    ) -> None:
        settings = get_settings()
        self.session = session
        self.default_limit = default_limit or settings.query_default_limit
        self.max_limit = max_limit or settings.query_max_limit
        self.timeout_ms = timeout_ms or settings.query_timeout_ms

    # ------------------------------------------------------------------
    # Contracts
    # ------------------------------------------------------------------
    def list_queries(
        self,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[QueryContract, ...]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        contracts = [
            self._contract(version, config)
            for _, config in sorted(self._query_configs(version).items())
        ]
        return tuple(contracts)

    def get_contract(
        self,
        project_id: uuid.UUID,
        query_type: str,
        principal: Principal,
    ) -> QueryContract:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        config = self._query_configs(version).get(query_type)
        if config is None:
            raise QueryTypeNotFound(query_type)
        return self._contract(version, config)

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------
    def run(
        self,
        project_id: uuid.UUID,
        query_type: str,
        parameters: Mapping[str, Any] | None,
        principal: Principal,
        *,
        limit: int | None = None,
    ) -> QueryResult:
        contract = self.get_contract(project_id, query_type, principal)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        limit = self._limit(limit)

        raw_parameters = dict(parameters or {})
        with_defaults = _apply_defaults(raw_parameters, contract.input_schema)
        validated, issues = validate_parameters(contract.input_schema, with_defaults)
        if issues:
            raise QueryValidationFailed(issues)

        sql = _query_sql(contract.query_config)
        input_names = frozenset(
            item["name"]
            for item in _dict_items(contract.query_config.get("inputs"))
            if isinstance(item.get("name"), str)
        )
        try:
            validate_query_sql(sql, allowed_parameters=input_names)
        except QuerySqlError as exc:
            raise QuerySqlRejected(exc.message, code=exc.code) from exc

        bind_values = {
            name: _bind_value(_input_type(contract.query_config, name), value)
            for name, value in validated.items()
        }
        started = time.monotonic()
        rows, truncated = self._execute(
            project_id,
            sql,
            bind_values,
            limit,
        )
        duration_ms = max(0, int(round((time.monotonic() - started) * 1000)))
        result = _project_result(
            rows,
            contract.output,
            shared_types_for(version),
        )
        return QueryResult(
            query_type=contract.query_type,
            display_name=contract.display_name,
            version=contract.version,
            output=contract.output,
            result=result,
            row_count=len(rows),
            truncated=truncated,
            duration_ms=duration_ms,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _execute(
        self,
        project_id: uuid.UUID,
        sql: str,
        parameters: Mapping[str, Any],
        limit: int,
    ) -> tuple[list[Any], bool]:
        bind = self.session.get_bind()
        engine = bind if isinstance(bind, Engine) else bind.engine
        if engine is None:
            raise QueryExecutionFailed("query runtime requires a database engine")

        wrapped = (
            "SELECT * FROM (\n"
            f"{sql.strip()}\n"
            ") AS odp_query_result\n"
            "LIMIT :odp_row_limit"
        )
        params = dict(parameters)
        params["odp_row_limit"] = limit + 1
        try:
            with engine.connect() as connection, connection.begin():
                connection.exec_driver_sql("SET TRANSACTION READ ONLY")
                connection.exec_driver_sql(
                    f"SET LOCAL statement_timeout = {int(self.timeout_ms)}"
                )
                connection.execute(
                    text("SELECT set_config('odp.project_id', :project_id, true)"),
                    {"project_id": str(project_id)},
                )
                rows = connection.execute(text(wrapped), params).fetchall()
        except DBAPIError as exc:
            state = _sqlstate(exc)
            if state == "57014":
                raise QueryTimeout(
                    f"query exceeded the {self.timeout_ms} ms timeout"
                ) from exc
            if state == "25006":
                raise QuerySqlRejected(
                    "query attempted a write in a read-only transaction"
                ) from exc
            raise QueryExecutionFailed(
                "query execution failed",
                details=[{"sqlState": state}] if state else None,
            ) from exc
        except SQLAlchemyError as exc:
            raise QueryExecutionFailed("query execution failed") from exc

        truncated = len(rows) > limit
        return list(rows[:limit]), truncated

    def _limit(self, limit: int | None) -> int:
        resolved = self.default_limit if limit is None else limit
        if resolved < 1 or resolved > self.max_limit:
            raise QueryLimitInvalid(
                f"limit must be between 1 and {self.max_limit}",
                details=[{"limit": resolved, "maxLimit": self.max_limit}],
            )
        return resolved

    def _contract(
        self,
        version: OntologyVersion,
        config: Mapping[str, Any],
    ) -> QueryContract:
        query_type = config.get("apiName")
        if not isinstance(query_type, str):
            raise QueryResultInvalid("query type is missing apiName")
        shared_types = shared_types_for(version)
        input_schema = build_parameter_schema(
            config,
            shared_types,
            parameters_key="inputs",
        )
        inputs = parameter_views(config, input_schema, parameters_key="inputs")
        output = config.get("output")
        if not isinstance(output, dict):
            raise QueryResultInvalid(f"{query_type}: query output is missing")
        implementation = config.get("implementation")
        implementation = implementation if isinstance(implementation, dict) else {}
        projections = config.get("projections")
        return QueryContract(
            query_type=query_type,
            display_name=str(config.get("displayName") or query_type),
            description=(
                str(config["description"])
                if isinstance(config.get("description"), str)
                else None
            ),
            version=version.version,
            input_schema=input_schema,
            inputs=inputs,
            output=copy.deepcopy(output),
            projections=copy.deepcopy(projections)
            if isinstance(projections, dict)
            else {},
            language=str(implementation.get("language") or ""),
            ref=(
                str(implementation["ref"])
                if isinstance(implementation.get("ref"), str)
                else None
            ),
            has_inline_sql=isinstance(implementation.get("sql"), str)
            and bool(str(implementation["sql"]).strip()),
            query_config=copy.deepcopy(dict(config)),
        )

    def _query_configs(self, version: OntologyVersion) -> dict[str, dict[str, Any]]:
        spec = version.schema_json.get("spec")
        spec = spec if isinstance(spec, dict) else {}
        items = spec.get("queryTypes")
        if not isinstance(items, list):
            return {}
        return {
            item["apiName"]: item
            for item in items
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        }

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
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


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
def _dict_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _input_type(config: Mapping[str, Any], name: str) -> dict[str, Any] | None:
    for item in _dict_items(config.get("inputs")):
        if item.get("name") == name:
            data_type = item.get("dataType")
            return data_type if isinstance(data_type, dict) else None
    return None


def _apply_defaults(
    parameters: dict[str, Any],
    schema: Mapping[str, Any],
) -> dict[str, Any]:
    resolved = copy.deepcopy(parameters)
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        return resolved
    for name, definition in properties.items():
        if name in resolved or not isinstance(definition, Mapping):
            continue
        if "default" in definition:
            resolved[str(name)] = copy.deepcopy(definition["default"])
    return resolved


def _bind_value(data_type: Mapping[str, Any] | None, value: Any) -> Any:
    if data_type is None or value is None:
        return value
    type_name = data_type.get("type")
    if type_name == "objectRef" and isinstance(value, Mapping):
        return value.get("primaryKey")
    if type_name == "array" and isinstance(value, list):
        item_type = data_type.get("itemType")
        if isinstance(item_type, Mapping):
            return [_bind_value(item_type, item) for item in value]
    return value


def _query_sql(config: Mapping[str, Any]) -> str:
    implementation = config.get("implementation")
    implementation = implementation if isinstance(implementation, dict) else {}
    language = implementation.get("language")
    if language != "sql":
        raise QueryImplementationUnavailable(
            f"query implementation language {language!r} is not executable"
        )
    sql = implementation.get("sql")
    if isinstance(sql, str) and sql.strip():
        return sql
    ref = implementation.get("ref")
    if isinstance(ref, str) and ref:
        raise QueryImplementationUnavailable(
            "query SQL is referenced by file but the runtime only executes inline "
            f"sql (ref: {ref})"
        )
    raise QueryImplementationUnavailable("query implementation has no SQL")


def _sqlstate(exc: DBAPIError) -> str | None:
    original = exc.orig
    state = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
    return str(state) if state else None


def _project_result(
    rows: Sequence[Any],
    output: Mapping[str, Any],
    shared_types: Mapping[str, Mapping[str, Any]],
) -> Any:
    output_type = output.get("type")
    if output_type == "struct":
        if not rows:
            return None
        fields = output.get("fields")
        fields = fields if isinstance(fields, Mapping) else {}
        row = rows[0]
        return {
            str(name): _json_value(_lookup(row, str(name)), field_type, shared_types)
            for name, field_type in fields.items()
            if isinstance(field_type, Mapping)
        }
    if output_type == "objectSet":
        object_type = output.get("objectType")
        if not isinstance(object_type, str):
            raise QueryResultInvalid("objectSet output is missing objectType")
        result: list[dict[str, Any]] = []
        for row in rows:
            key = _lookup_any(row, ("primaryKey", "primary_key", "key", "id"))
            if key is None:
                raise QueryResultInvalid(
                    "objectSet query result is missing a primary key column"
                )
            result.append({"objectType": object_type, "primaryKey": str(key)})
        return result
    if output_type == "array":
        item_type = output.get("itemType")
        if not isinstance(item_type, Mapping):
            raise QueryResultInvalid("array output is missing itemType")
        return [_json_value(_first_value(row), item_type, shared_types) for row in rows]
    if not rows:
        return None
    return _json_value(_first_value(rows[0]), output, shared_types)


def _lookup(row: Any, name: str) -> Any:
    return _lookup_any(row, (name,))


def _lookup_any(row: Any, names: Sequence[str]) -> Any:
    mapping = row._mapping
    for name in names:
        if name in mapping:
            return mapping[name]
    lowered = {str(key).lower(): value for key, value in mapping.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None or name.lower() in lowered:
            return value
    return None


def _first_value(row: Any) -> Any:
    values = list(row._mapping.values())
    return values[0] if values else None


def _json_value(
    value: Any,
    data_type: Mapping[str, Any] | None,
    shared_types: Mapping[str, Mapping[str, Any]],
    *,
    depth: int = 0,
) -> Any:
    if value is None:
        return None
    if depth > 20:
        raise QueryResultInvalid("query result data type is nested too deeply")
    if not isinstance(data_type, Mapping):
        return _json_safe(value)
    type_name = data_type.get("type")
    if type_name == "shared":
        shared_name = data_type.get("sharedPropertyType")
        shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
        shared_type = shared.get("dataType") if isinstance(shared, Mapping) else None
        return _json_value(value, shared_type, shared_types, depth=depth + 1)
    if type_name == "struct" and isinstance(value, Mapping):
        fields = data_type.get("fields")
        fields = fields if isinstance(fields, Mapping) else {}
        return {
            str(name): _json_value(
                value.get(name),
                field_type,
                shared_types,
                depth=depth + 1,
            )
            for name, field_type in fields.items()
            if isinstance(field_type, Mapping)
        }
    if type_name == "array":
        item_type = data_type.get("itemType")
        if isinstance(value, (list, tuple)) and isinstance(item_type, Mapping):
            return [
                _json_value(item, item_type, shared_types, depth=depth + 1)
                for item in value
            ]
        return _json_safe(value)
    if type_name in {"integer", "long"}:
        try:
            return int(value)
        except (TypeError, ValueError):
            return _json_safe(value)
    if type_name == "double":
        try:
            return float(value)
        except (TypeError, ValueError):
            return _json_safe(value)
    if type_name == "decimal":
        return str(value) if isinstance(value, Decimal) else _json_safe(value)
    if type_name == "boolean":
        return bool(value)
    if type_name in {"date", "timestamp", "time"}:
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    if type_name == "string":
        return value if isinstance(value, str) else str(value)
    return _json_safe(value)


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, _JSON_SCALARS):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date, time_value)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value
