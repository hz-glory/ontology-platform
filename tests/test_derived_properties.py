"""Derived property validation and read-time evaluation tests."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from odp_core.cel import cel_identifiers
from odp_core.ontology import (
    ValidationStage,
    load_document,
    load_json_schema,
    validate_pack_semantics,
    validate_schema,
)
from odp_db.object_service import apply_derived_properties, apply_materialized_derived_properties

PACK_PATH = (
    Path(__file__).resolve().parents[1]
    / "schema"
    / "examples"
    / "retail-supply-chain.pack.yaml"
)


PACK_SCHEMA = Path(__file__).resolve().parents[1] / "schema" / "odp-ontology-pack.schema.json"


def validate_pack_document(pack: dict[str, Any]) -> object:
    return validate_schema(
        load_json_schema(PACK_SCHEMA), pack, stage=ValidationStage.PACK_SCHEMA
    ).merge(validate_pack_semantics(pack))


def issue_codes(result: object) -> set[str]:
    return {
        issue.code
        for issue in result.errors  # type: ignore[attr-defined]
    }


def _pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    assert isinstance(pack, dict)
    return copy.deepcopy(pack)


def _supplier(pack: dict[str, Any]) -> dict[str, Any]:
    for object_type in pack["spec"]["objectTypes"]:
        if object_type["apiName"] == "Supplier":
            return object_type
    raise AssertionError("Supplier object type missing")


def _derived(
    api_name: str,
    expression: str,
    *,
    data_type: dict[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "apiName": api_name,
        "displayName": api_name,
        "dataType": data_type or {"type": "double"},
        "derived": {"language": "cel", "expression": expression},
        **extra,
    }


def _codes(pack: dict[str, Any]) -> set[str]:
    result = validate_pack_semantics(pack)
    return {issue.code for issue in result.errors}


def _append(pack: dict[str, Any], *properties: dict[str, Any]) -> None:
    _supplier(pack)["properties"].extend(properties)


def test_cel_identifiers_ignore_functions_literals_and_member_fields() -> None:
    assert cel_identifiers("quantity * 2 + other") == frozenset({"quantity", "other"})
    assert cel_identifiers("size(items) > 0") == frozenset({"items"})
    assert cel_identifiers("order.total + tax") == frozenset({"order", "tax"})
    assert cel_identifiers("true ? 1 : 0") == frozenset()


def test_valid_derived_property_passes_semantic_validation() -> None:
    pack = _pack()
    _append(pack, _derived("leadTimeWeeks", "leadTimeDays / 7.0"))

    result = validate_pack_semantics(pack)

    assert result.ok, [issue.to_dict() for issue in result.errors]


def test_derived_chain_in_declaration_order_is_allowed() -> None:
    pack = _pack()
    _append(
        pack,
        _derived("leadTimeWeeks", "leadTimeDays / 7.0"),
        _derived("leadTimeMonths", "leadTimeWeeks / 4.0"),
    )

    result = validate_pack_semantics(pack)

    assert result.ok, [issue.to_dict() for issue in result.errors]


def test_unknown_derived_reference_is_reported() -> None:
    pack = _pack()
    _append(pack, _derived("leadTimeWeeks", "missingDays / 7.0"))

    assert "DERIVED_UNKNOWN_PROPERTY" in _codes(pack)


def test_self_and_forward_references_are_reported() -> None:
    pack = _pack()
    _append(
        pack,
        _derived("firstDerived", "secondDerived + 1"),
        _derived("secondDerived", "leadTimeDays / 7.0"),
    )
    _append(pack, _derived("selfDerived", "selfDerived + 1"))

    codes = _codes(pack)

    assert "DERIVED_REFERENCE_ORDER" in codes


def _aggregate_property() -> dict[str, Any]:
    return {
        "apiName": "supplierLeadTime",
        "displayName": "Supplier lead time",
        "dataType": {"type": "double"},
        "derived": {
            "language": "cel",
            "aggregate": {
                "linkType": "OrderSupplier",
                "direction": "outgoing",
                "function": "avg",
                "property": "leadTimeDays",
            },
        },
    }


def test_cross_link_aggregate_validation() -> None:
    pack = _pack()
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"].append(_aggregate_property())
    assert validate_pack_semantics(pack).ok

    invalid = copy.deepcopy(pack)
    aggregate = invalid["spec"]["objectTypes"][0]["properties"][-1]["derived"]["aggregate"]
    aggregate["linkType"] = "MissingLink"
    assert "DERIVED_AGGREGATE_UNKNOWN_LINK" in _codes(invalid)

    invalid = copy.deepcopy(pack)
    aggregate = invalid["spec"]["objectTypes"][0]["properties"][-1]["derived"]["aggregate"]
    aggregate["property"] = "missingProperty"
    assert "DERIVED_AGGREGATE_UNKNOWN_PROPERTY" in _codes(invalid)


def test_cross_link_aggregate_computation() -> None:
    config = {
        "primaryKey": "orderId",
        "titleKey": "orderNumber",
        "properties": [
            {"apiName": "orderId", "dataType": {"type": "string"}},
            _aggregate_property(),
        ],
    }
    link_values = {
        ("OrderSupplier", "outgoing"): [
            {"leadTimeDays": 10},
            {"leadTimeDays": 20},
        ]
    }
    result = apply_derived_properties(config, {"orderId": "O-1"}, link_values=link_values)
    assert result["supplierLeadTime"] == 15.0

    empty = apply_derived_properties(config, {"orderId": "O-1"})
    assert empty["supplierLeadTime"] is None


def test_materialized_derived_properties_are_computed_on_write() -> None:
    config = {
        "primaryKey": "orderId",
        "properties": [
            {"apiName": "orderId", "dataType": {"type": "string"}},
            {"apiName": "leadTimeDays", "dataType": {"type": "double"}},
            {
                "apiName": "leadTimeMonths",
                "dataType": {"type": "double"},
                "derived": {"language": "cel", "expression": "leadTimeDays / 30.0", "materialized": True},
            },
            {
                "apiName": "leadTimeWeeks",
                "dataType": {"type": "double"},
                "derived": {"language": "cel", "expression": "leadTimeDays / 7.0"},
            },
        ],
    }
    data = apply_materialized_derived_properties(config, {"orderId": "O-1", "leadTimeDays": 60})
    assert data["leadTimeMonths"] == 2.0
    assert "leadTimeWeeks" not in data


def test_link_reference_derived_property_validation() -> None:
    pack = _pack()
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"].append(
        {
            "apiName": "supplierLeadTimeDouble",
            "displayName": "Supplier lead time doubled",
            "dataType": {"type": "double"},
            "derived": {
                "language": "cel",
                "expression": "supplier.leadTimeDays * 2",
                "linkRefs": {
                    "supplier": {
                        "linkType": "OrderSupplier",
                        "direction": "outgoing",
                        "property": "leadTimeDays",
                    }
                },
            },
        }
    )
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["objectTypes"][0]["properties"][-1]["derived"]["linkRefs"]["supplier"]["property"] = "missing"
    assert "DERIVED_LINK_REF_UNKNOWN_PROPERTY" in issue_codes(validate_pack_document(invalid))


def test_overly_complex_derived_expression_is_reported() -> None:
    pack = _pack()
    expression = " + ".join(["leadTimeDays"] * 60)
    _append(pack, _derived("tooComplex", expression))

    assert "DERIVED_EXPRESSION_TOO_COMPLEX" in _codes(pack)


def test_derived_properties_cannot_be_required_unique_or_defaulted() -> None:
    pack = _pack()
    _append(
        pack,
        _derived("requiredDerived", "leadTimeDays / 7.0", required=True),
        _derived("uniqueDerived", "leadTimeDays / 7.0", unique=True),
        _derived("defaultDerived", "leadTimeDays / 7.0", default=1.0),
    )

    assert "DERIVED_PROPERTY_WRITABLE" in _codes(pack)


def test_primary_and_title_keys_cannot_be_derived() -> None:
    pack = _pack()
    supplier = _supplier(pack)
    supplier["properties"] = [
        item for item in supplier["properties"] if item["apiName"] != "name"
    ]
    supplier["properties"].append(
        _derived("name", "supplierId", data_type={"type": "string"})
    )

    assert "DERIVED_KEY_PROPERTY" in _codes(pack)


def test_unsupported_derived_language_is_reported() -> None:
    pack = _pack()
    sql_property = _derived("leadTimeWeeks", "leadTimeDays / 7.0")
    sql_property["derived"]["language"] = "sql"
    _append(pack, sql_property)
    assert "DERIVED_LANGUAGE_UNSUPPORTED" in _codes(pack)


def test_materialized_derived_property_is_supported() -> None:
    pack = _pack()
    materialized = _derived("leadTimeMonths", "leadTimeDays / 30.0")
    materialized["derived"]["materialized"] = True
    _append(pack, materialized)
    assert validate_pack_semantics(pack).ok


def test_complex_derived_output_types_are_rejected() -> None:
    pack = _pack()
    _append(
        pack,
        _derived(
            "leadTimeStruct",
            "leadTimeDays",
            data_type={"type": "struct", "fields": {"value": {"type": "double"}}},
        ),
    )

    assert "DERIVED_TYPE_UNSUPPORTED" in _codes(pack)


def test_invalid_expression_is_reported() -> None:
    pack = _pack()
    _append(pack, _derived("leadTimeWeeks", "leadTimeDays +"))

    assert "DERIVED_EXPRESSION_INVALID" in _codes(pack)


def test_read_time_derived_values_are_computed_in_order() -> None:
    config = {
        "properties": [
            {"apiName": "quantity", "dataType": {"type": "integer"}},
            {"apiName": "scrap", "dataType": {"type": "integer"}},
            {
                "apiName": "good",
                "dataType": {"type": "integer"},
                "derived": {"language": "cel", "expression": "quantity - scrap"},
            },
            {
                "apiName": "yieldRate",
                "dataType": {"type": "double"},
                "derived": {
                    "language": "cel",
                    "expression": (
                        "quantity > 0 ? double(good) / double(quantity) : 0.0"
                    ),
                },
            },
        ]
    }

    result = apply_derived_properties(config, {"quantity": 10, "scrap": 2})

    assert result == {"quantity": 10, "scrap": 2, "good": 8, "yieldRate": 0.8}


def test_derived_evaluation_failure_becomes_null() -> None:
    config = {
        "properties": [
            {"apiName": "leadTimeDays", "dataType": {"type": "integer"}},
            {
                "apiName": "leadTimeWeeks",
                "dataType": {"type": "double"},
                "derived": {"language": "cel", "expression": "leadTimeDays / 7.0"},
            },
        ]
    }

    assert apply_derived_properties(config, {})["leadTimeWeeks"] is None


def test_derived_values_are_coerced_to_the_declared_type() -> None:
    config = {
        "properties": [
            {"apiName": "value", "dataType": {"type": "double"}},
            {
                "apiName": "rounded",
                "dataType": {"type": "integer"},
                "derived": {"language": "cel", "expression": "value"},
            },
            {
                "apiName": "label",
                "dataType": {"type": "string"},
                "derived": {"language": "cel", "expression": "value"},
            },
        ]
    }

    result = apply_derived_properties(config, {"value": 3.9})

    assert result["rounded"] == 3
    assert result["label"] == "3.9"
