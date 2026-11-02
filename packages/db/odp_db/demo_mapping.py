"""Load and validate the declarative mapping used by the manufacturing demo."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from odp_core.ontology import schema_root

DEFAULT_MAPPING_FILE = schema_root() / "examples" / "discrete-manufacturing.demo-mapping.yaml"


class DemoMappingError(ValueError):
    """The demo mapping file is missing or inconsistent."""


@dataclass(frozen=True, slots=True)
class PropertySpec:
    property_name: str
    column_name: str
    transform: dict[str, Any]

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "propertyName": self.property_name,
            "columnName": self.column_name,
        }
        if self.transform:
            payload["transform"] = dict(self.transform)
        return payload


@dataclass(frozen=True, slots=True)
class LinkSpec:
    link_type: str
    from_property: str
    to_property: str | None = None

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "linkType": self.link_type,
            "fromProperty": self.from_property,
        }
        if self.to_property:
            payload["toProperty"] = self.to_property
        return payload


@dataclass(frozen=True, slots=True)
class TableSpec:
    table: str
    file: str
    dataset_name: str
    object_type: str
    key_column: str
    properties: tuple[PropertySpec, ...]
    links: tuple[LinkSpec, ...]


@dataclass(frozen=True, slots=True)
class SourceSpec:
    key: str
    name: str
    connection_name: str
    base_path: str
    tables: tuple[TableSpec, ...]


@dataclass(frozen=True, slots=True)
class DemoMappingConfig:
    api_version: str
    kind: str
    name: str
    template: str
    sync_order: tuple[str, ...]
    sources: tuple[SourceSpec, ...]
    path: Path

    def ordered_tables(self) -> tuple[tuple[SourceSpec, TableSpec], ...]:
        return tuple(
            (source, table) for source in self.sources for table in source.tables
        )

    def tables_in_sync_order(self) -> tuple[tuple[SourceSpec, TableSpec], ...]:
        by_object_type = {
            table.object_type: (source, table)
            for source in self.sources
            for table in source.tables
        }
        return tuple(by_object_type[name] for name in self.sync_order)


def _text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DemoMappingError(f"{path} must be a non-empty string")
    return value.strip()


def _relative_path(value: Any, path: str) -> str:
    text = _text(value, path)
    if text.startswith(("/", "\\")) or "\\" in text:
        raise DemoMappingError(f"{path} must be a relative path")
    if any(part in {"", ".", ".."} for part in text.split("/")):
        raise DemoMappingError(f"{path} must not contain empty, '.' or '..' segments")
    return text


def _dict(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DemoMappingError(f"{path} must be an object")
    return value


def _list(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise DemoMappingError(f"{path} must be a list")
    return value


def _property_spec(raw: Any, path: str) -> PropertySpec:
    item = _dict(raw, path)
    transform = item.get("transform") or {}
    if not isinstance(transform, dict):
        raise DemoMappingError(f"{path}.transform must be an object")
    return PropertySpec(
        property_name=_text(item.get("propertyName"), f"{path}.propertyName"),
        column_name=_text(item.get("columnName"), f"{path}.columnName"),
        transform=dict(transform),
    )


def _link_spec(raw: Any, path: str) -> LinkSpec:
    item = _dict(raw, path)
    to_property = item.get("toProperty")
    return LinkSpec(
        link_type=_text(item.get("linkType"), f"{path}.linkType"),
        from_property=_text(item.get("fromProperty"), f"{path}.fromProperty"),
        to_property=(
            _text(to_property, f"{path}.toProperty")
            if to_property not in (None, "")
            else None
        ),
    )


def _table_spec(raw: Any, path: str) -> TableSpec:
    item = _dict(raw, path)
    properties = tuple(
        _property_spec(entry, f"{path}.properties[{index}]")
        for index, entry in enumerate(_list(item.get("properties"), f"{path}.properties"))
    )
    if not properties:
        raise DemoMappingError(f"{path}.properties must not be empty")
    property_names = [entry.property_name for entry in properties]
    if len(set(property_names)) != len(property_names):
        raise DemoMappingError(f"{path}.properties contains duplicate property names")
    links = tuple(
        _link_spec(entry, f"{path}.links[{index}]")
        for index, entry in enumerate(_list(item.get("links") or [], f"{path}.links"))
    )
    link_types = [entry.link_type for entry in links]
    if len(set(link_types)) != len(link_types):
        raise DemoMappingError(f"{path}.links contains duplicate link types")
    key_column = _text(item.get("keyColumn"), f"{path}.keyColumn")
    if key_column not in {entry.column_name for entry in properties}:
        raise DemoMappingError(f"{path}.keyColumn must be one of the mapped columns")
    return TableSpec(
        table=_text(item.get("table"), f"{path}.table"),
        file=_relative_path(item.get("file"), f"{path}.file"),
        dataset_name=_text(item.get("datasetName"), f"{path}.datasetName"),
        object_type=_text(item.get("objectType"), f"{path}.objectType"),
        key_column=key_column,
        properties=properties,
        links=links,
    )


def _source_spec(raw: Any, path: str) -> SourceSpec:
    item = _dict(raw, path)
    tables = tuple(
        _table_spec(entry, f"{path}.tables[{index}]")
        for index, entry in enumerate(_list(item.get("tables"), f"{path}.tables"))
    )
    if not tables:
        raise DemoMappingError(f"{path}.tables must not be empty")
    return SourceSpec(
        key=_text(item.get("key"), f"{path}.key"),
        name=_text(item.get("name"), f"{path}.name"),
        connection_name=_text(item.get("connectionName"), f"{path}.connectionName"),
        base_path=_relative_path(item.get("basePath"), f"{path}.basePath"),
        tables=tables,
    )


def load_demo_mapping(path: Path | str = DEFAULT_MAPPING_FILE) -> DemoMappingConfig:
    mapping_path = Path(path)
    try:
        raw = yaml.safe_load(mapping_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DemoMappingError(f"mapping file not found: {mapping_path}") from exc
    except yaml.YAMLError as exc:
        raise DemoMappingError(f"mapping file is not valid YAML: {mapping_path}") from exc
    data = _dict(raw, "mapping")
    if data.get("apiVersion") != "odp.demo/v1alpha1":
        raise DemoMappingError("mapping.apiVersion must be odp.demo/v1alpha1")
    if data.get("kind") != "DemoMapping":
        raise DemoMappingError("mapping.kind must be DemoMapping")
    metadata = _dict(data.get("metadata"), "mapping.metadata")
    sources = tuple(
        _source_spec(entry, f"mapping.sources[{index}]")
        for index, entry in enumerate(_list(data.get("sources"), "mapping.sources"))
    )
    if not sources:
        raise DemoMappingError("mapping.sources must not be empty")
    source_keys = [source.key for source in sources]
    if len(set(source_keys)) != len(source_keys):
        raise DemoMappingError("mapping.sources contains duplicate source keys")

    tables = [table for source in sources for table in source.tables]
    object_types = [table.object_type for table in tables]
    if len(set(object_types)) != len(object_types):
        raise DemoMappingError("each object type may have only one source table")
    dataset_names = [table.dataset_name for table in tables]
    if len(set(dataset_names)) != len(dataset_names):
        raise DemoMappingError("dataset names must be unique within the project")

    sync_order = tuple(
        _text(entry, f"mapping.syncOrder[{index}]")
        for index, entry in enumerate(_list(data.get("syncOrder"), "mapping.syncOrder"))
    )
    if len(set(sync_order)) != len(sync_order):
        raise DemoMappingError("mapping.syncOrder contains duplicates")
    if set(sync_order) != set(object_types):
        missing = sorted(set(object_types) - set(sync_order))
        unknown = sorted(set(sync_order) - set(object_types))
        raise DemoMappingError(
            f"mapping.syncOrder must list every mapped object type exactly once "
            f"(missing={missing}, unknown={unknown})"
        )

    return DemoMappingConfig(
        api_version=str(data["apiVersion"]),
        kind=str(data["kind"]),
        name=_text(metadata.get("name"), "mapping.metadata.name"),
        template=_text(metadata.get("template"), "mapping.metadata.template"),
        sync_order=sync_order,
        sources=sources,
        path=mapping_path,
    )
