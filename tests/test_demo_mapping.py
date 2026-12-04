"""Validate the declarative mapping against the manufacturing pack and CSV sources."""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
import yaml

from odp_db.demo_manufacturing import generate_manufacturing_demo
from odp_db.demo_mapping import (
    DEFAULT_MAPPING_FILE,
    DemoMappingConfig,
    load_demo_mapping,
)

PACK_PATH = (
    Path(__file__).resolve().parents[1]
    / "schema"
    / "examples"
    / "discrete-manufacturing.pack.yaml"
)

SHARED_STRUCT_TYPES = {"Address", "ContactInfo", "DateRange", "Money", "Quantity"}


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


@pytest.fixture(scope="module")
def mapping() -> DemoMappingConfig:
    return load_demo_mapping(DEFAULT_MAPPING_FILE)


@pytest.fixture(scope="module")
def pack() -> dict[str, Any]:
    document = yaml.safe_load(PACK_PATH.read_text(encoding="utf-8"))
    return document["spec"]


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("demo-mapping")
    manifest = generate_manufacturing_demo(output)
    return manifest.output_dir


def _headers(root: Path, source: str, table: str) -> list[str]:
    with (root / source / f"{table}.csv").open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _is_struct(data_type: dict[str, Any], shared: dict[str, Any]) -> bool:
    if data_type.get("type") == "shared":
        data_type = shared.get(str(data_type.get("sharedPropertyType")), {})
    return data_type.get("type") in {"array", "json", "struct"}


def test_mapping_shape(mapping: DemoMappingConfig, pack: dict[str, Any]) -> None:
    tables = [table for source in mapping.sources for table in source.tables]

    assert mapping.api_version == "odp.demo/v1alpha1"
    assert mapping.kind == "DemoMapping"
    assert mapping.name == "discrete-manufacturing-demo"
    assert mapping.template == "discrete-manufacturing"
    assert [source.key for source in mapping.sources] == ["erp", "mes", "crm", "hrm"]
    assert len(tables) == 31
    assert len({table.object_type for table in tables}) == 31
    assert sum(len(table.properties) for table in tables) == 269
    assert sum(len(table.links) for table in tables) == 48
    assert [table.object_type for _, table in mapping.tables_in_sync_order()] == list(
        mapping.sync_order
    )
    assert {table.object_type for table in tables} == set(mapping.sync_order)

    pack_objects = {item["apiName"] for item in pack["objectTypes"]}
    # QualityIncident is created at runtime by governed actions, not synced
    # from a source CSV.
    action_created_types = {"QualityIncident", "SupplyRiskIncident", "EquipmentRisk", "FulfillmentRisk"}
    assert {table.object_type for table in tables} == pack_objects - action_created_types


def test_mapping_matches_generated_csv(
    mapping: DemoMappingConfig,
    pack: dict[str, Any],
    generated: Path,
) -> None:
    objects = {item["apiName"]: item for item in pack["objectTypes"]}
    shared = {item["apiName"]: item["dataType"] for item in pack["sharedPropertyTypes"]}
    links = {item["apiName"]: item for item in pack["linkTypes"]}
    seen_links: Counter[str] = Counter()
    json_properties: set[str] = set()

    for source in mapping.sources:
        for table in source.tables:
            object_type = objects[table.object_type]
            headers = _headers(generated, source.base_path, table.table)
            columns = [item.column_name for item in table.properties]
            assert len(set(columns)) == len(columns)
            assert set(columns) <= set(headers), table.object_type
            assert table.key_column == _snake(object_type["primaryKey"])
            assert table.key_column in columns

            properties = {item["apiName"]: item for item in object_type["properties"]}
            assert set(columns) <= {_snake(name) for name in properties}
            for item in table.properties:
                assert item.property_name in properties
                assert item.column_name == _snake(item.property_name)
                property_type = properties[item.property_name]["dataType"]
                transform = item.transform.get("kind")
                if _is_struct(property_type, shared):
                    assert transform == "json", (table.object_type, item.property_name)
                    json_properties.add(item.property_name)
                else:
                    assert transform is None, (table.object_type, item.property_name)

            for required in (
                item["apiName"] for item in object_type["properties"] if item.get("required")
            ):
                assert required in {item.property_name for item in table.properties}, (
                    table.object_type,
                    required,
                )
            title_key = object_type.get("titleKey")
            if title_key is not None:
                assert title_key in {item.property_name for item in table.properties}

            for link_spec in table.links:
                assert link_spec.link_type in links
                link = links[link_spec.link_type]
                assert link["from"] == table.object_type
                assert link["foreignKey"]["fromProperty"] == link_spec.from_property
                assert link_spec.to_property == link["foreignKey"]["toProperty"]
                assert link_spec.from_property in {
                    prop.property_name for prop in table.properties
                }
                assert link["to"] in mapping.sync_order
                seen_links[link_spec.link_type] += 1

    assert set(seen_links) == set(links)
    assert all(count == 1 for count in seen_links.values())
    mapped_types = {
        table.object_type for source in mapping.sources for table in source.tables
    }
    expected_json = {
        prop["apiName"]
        for object_type in mapped_types
        for prop in objects[object_type]["properties"]
        if _is_struct(prop["dataType"], shared)
    }
    assert json_properties == expected_json
