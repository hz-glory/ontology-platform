"""Pure CSV parsing, column mapping, and value coercion for object imports.

This module deliberately has no database or HTTP dependencies so the same
rules can be used by preview, the worker, and unit tests.
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from typing import Any

_NUMERIC_PATTERN = re.compile(r"-?\d+(?:\.\d+)?")
_BOOLEAN_TRUE = {"true", "t", "yes", "y", "1"}
_BOOLEAN_FALSE = {"false", "f", "no", "n", "0"}


class CsvImportError(Exception):
    """A file-level CSV problem that prevents any row from being imported."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        column: str | None = None,
        row_number: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.column = column
        self.row_number = row_number


@dataclass(frozen=True, slots=True)
class CsvRow:
    row_number: int
    line_number: int
    values: dict[str, str]
    column_count: int
    extra_values: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CsvDocument:
    columns: tuple[str, ...]
    rows: tuple[CsvRow, ...]


@dataclass(frozen=True, slots=True)
class MappingIssue:
    code: str
    message: str
    column: str | None = None
    property_name: str | None = None


@dataclass(frozen=True, slots=True)
class CellIssue:
    code: str
    message: str
    column: str
    property_name: str
    raw_value: str | None


def parse_csv(content: bytes, *, max_rows: int) -> CsvDocument:
    """Parse a UTF-8 comma-separated file and keep original line numbers."""

    if not content:
        raise CsvImportError("EMPTY_FILE", "CSV file is empty")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CsvImportError(
            "INVALID_ENCODING",
            "CSV file must be UTF-8 encoded",
        ) from exc

    if not text.strip():
        raise CsvImportError("EMPTY_FILE", "CSV file is empty")

    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise CsvImportError("EMPTY_FILE", "CSV file has no header row") from exc

    columns = tuple(cell.strip() for cell in header)
    if not columns or all(not cell for cell in columns):
        raise CsvImportError("INVALID_HEADER", "CSV header row is empty")

    seen: set[str] = set()
    for column in columns:
        if not column:
            raise CsvImportError("INVALID_HEADER", "CSV header contains an empty column")
        if column in seen:
            raise CsvImportError(
                "DUPLICATE_COLUMN",
                f"CSV header contains duplicate column: {column}",
                column=column,
            )
        seen.add(column)

    rows: list[CsvRow] = []
    previous_line = reader.line_num
    for raw in reader:
        start_line = previous_line + 1
        previous_line = reader.line_num
        if not raw or all(cell.strip() == "" for cell in raw):
            continue

        row_number = len(rows) + 1
        if row_number > max_rows:
            raise CsvImportError(
                "TOO_MANY_ROWS",
                f"CSV contains more than {max_rows} data rows",
                row_number=row_number,
            )

        values = {
            columns[index]: raw[index].strip()
            for index in range(min(len(raw), len(columns)))
        }
        rows.append(
            CsvRow(
                row_number=row_number,
                line_number=start_line,
                values=values,
                column_count=len(raw),
                extra_values=tuple(raw[len(columns) :]),
            )
        )

    return CsvDocument(columns=columns, rows=tuple(rows))


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def property_lookup(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    properties = config.get("properties")
    if not isinstance(properties, list):
        return {}
    return {
        item["apiName"]: item
        for item in properties
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def suggest_mapping(columns: tuple[str, ...] | list[str], config: dict[str, Any]) -> dict[str, str]:
    """Infer a column-to-property mapping from API and display names."""

    properties = property_lookup(config)
    exact: dict[str, str] = {}
    normalized: dict[str, str] = {}
    for name, property_config in properties.items():
        exact.setdefault(name.casefold(), name)
        normalized.setdefault(_normalize_name(name), name)
        display_name = property_config.get("displayName")
        if isinstance(display_name, str) and display_name:
            exact.setdefault(display_name.casefold(), name)
            normalized.setdefault(_normalize_name(display_name), name)

    mapping: dict[str, str] = {}
    used: set[str] = set()
    for column in columns:
        candidate = exact.get(column.casefold()) or normalized.get(_normalize_name(column))
        if candidate is None or candidate in used:
            continue
        mapping[column] = candidate
        used.add(candidate)
    return mapping


def validate_mapping(
    mapping: dict[str, str],
    columns: tuple[str, ...] | list[str],
    config: dict[str, Any],
) -> list[MappingIssue]:
    """Check that a mapping only targets known properties and covers required ones."""

    properties = property_lookup(config)
    available_columns = set(columns)
    issues: list[MappingIssue] = []
    targets: set[str] = set()

    if not mapping:
        issues.append(MappingIssue("MAPPING_REQUIRED", "at least one column must be mapped"))

    for column, property_name in mapping.items():
        if column not in available_columns:
            issues.append(
                MappingIssue(
                    "COLUMN_NOT_FOUND",
                    f"mapped column does not exist in the CSV: {column}",
                    column=column,
                    property_name=property_name,
                )
            )
        if property_name not in properties:
            issues.append(
                MappingIssue(
                    "UNKNOWN_PROPERTY",
                    f"mapped property does not exist on the object type: {property_name}",
                    column=column,
                    property_name=property_name,
                )
            )
            continue
        if property_name in targets:
            issues.append(
                MappingIssue(
                    "DUPLICATE_MAPPING",
                    f"more than one column maps to property: {property_name}",
                    column=column,
                    property_name=property_name,
                )
            )
        targets.add(property_name)

    primary_key = config.get("primaryKey")
    if isinstance(primary_key, str) and primary_key not in targets:
        issues.append(
            MappingIssue(
                "PRIMARY_KEY_UNMAPPED",
                f"primary key property must be mapped: {primary_key}",
                property_name=primary_key,
            )
        )

    for name, property_config in properties.items():
        if not property_config.get("required"):
            continue
        if name in targets:
            continue
        if "default" in property_config:
            continue
        issues.append(
            MappingIssue(
                "REQUIRED_PROPERTY_UNMAPPED",
                f"required property must be mapped or have a default: {name}",
                property_name=name,
            )
        )

    return issues


def _resolve_data_type(
    data_type: Any,
    shared_types: dict[str, dict[str, Any]],
    *,
    depth: int = 0,
) -> dict[str, Any] | None:
    if not isinstance(data_type, dict) or depth > 20:
        return None
    if data_type.get("type") != "shared":
        return data_type
    shared_name = data_type.get("sharedPropertyType")
    shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
    if not isinstance(shared, dict):
        return None
    return _resolve_data_type(shared.get("dataType"), shared_types, depth=depth + 1)


def coerce_value(
    property_config: dict[str, Any],
    raw: str,
    shared_types: dict[str, dict[str, Any]],
) -> tuple[Any, CellIssue | None]:
    """Convert a CSV cell to the JSON shape expected by object validation."""

    column = str(property_config.get("apiName", ""))
    if raw == "":
        return None, None

    data_type = _resolve_data_type(property_config.get("dataType"), shared_types)
    type_name = data_type.get("type") if isinstance(data_type, dict) else None

    try:
        if type_name in {"integer", "long"}:
            return int(raw), None
        if type_name == "double":
            return float(raw), None
        if type_name == "decimal":
            if not _NUMERIC_PATTERN.fullmatch(raw):
                raise ValueError("not a decimal number")
            return raw, None
        if type_name == "boolean":
            lowered = raw.casefold()
            if lowered in _BOOLEAN_TRUE:
                return True, None
            if lowered in _BOOLEAN_FALSE:
                return False, None
            raise ValueError("not a boolean")
        if type_name in {"json", "array", "struct"}:
            return json.loads(raw), None
    except (ValueError, json.JSONDecodeError):
        return None, CellIssue(
            code="INVALID_TYPE",
            message=f"value cannot be converted to {type_name}",
            column=column,
            property_name=column,
            raw_value=raw,
        )

    return raw, None


def map_row(
    row: CsvRow,
    mapping: dict[str, str],
    config: dict[str, Any],
    shared_types: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[CellIssue]]:
    properties = property_lookup(config)
    data: dict[str, Any] = {}
    issues: list[CellIssue] = []
    for column, property_name in mapping.items():
        if column not in row.values:
            continue
        property_config = properties.get(property_name)
        if property_config is None:
            continue
        value, issue = coerce_value(property_config, row.values[column], shared_types)
        if issue is not None:
            issues.append(
                CellIssue(
                    code=issue.code,
                    message=issue.message,
                    column=column,
                    property_name=property_name,
                    raw_value=issue.raw_value,
                )
            )
            continue
        data[property_name] = value
    return data, issues


def reverse_mapping(mapping: dict[str, str]) -> dict[str, str]:
    return {property_name: column for column, property_name in mapping.items()}
