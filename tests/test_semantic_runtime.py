"""Core semantics: interface contracts and metadata-driven display formatting."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from odp_core.ontology import format_display_values, load_document, validate_pack_semantics

ROOT = Path(__file__).resolve().parents[1]
PACK_FILE = ROOT / "schema" / "examples" / "retail-supply-chain.pack.yaml"


def load_pack() -> dict[str, Any]:
    return load_document(PACK_FILE)


def issue_codes(result: Any) -> set[str]:
    return {issue.code for issue in result.errors}


def test_valid_interfaces_pass_contract_validation() -> None:
    result = validate_pack_semantics(load_pack())
    assert result.ok, [issue.to_dict() for issue in result.errors]


def test_interface_contract_rejects_missing_property() -> None:
    pack = load_pack()
    refund = next(
        item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Refund"
    )
    refund["properties"] = [
        prop for prop in refund["properties"] if prop["apiName"] != "decidedAt"
    ]

    result = validate_pack_semantics(pack)

    assert "INTERFACE_PROPERTY_MISSING" in issue_codes(result)
    assert any(
        issue.path == "ObjectType.Refund.properties.decidedAt" for issue in result.errors
    )


def test_interface_contract_rejects_type_and_required_mismatch() -> None:
    pack = load_pack()
    refund = next(
        item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Refund"
    )
    status = next(prop for prop in refund["properties"] if prop["apiName"] == "status")
    status["dataType"] = {"type": "integer"}
    status["required"] = False

    result = validate_pack_semantics(pack)

    codes = issue_codes(result)
    assert "INTERFACE_PROPERTY_TYPE_MISMATCH" in codes
    assert "INTERFACE_PROPERTY_REQUIRED_MISMATCH" in codes


def test_enum_satisfies_string_contract() -> None:
    pack = load_pack()
    interface = next(
        item for item in pack["spec"]["interfaces"] if item["apiName"] == "Approvable"
    )
    status_contract = next(
        prop for prop in interface["properties"] if prop["apiName"] == "status"
    )
    status_contract["dataType"] = {"type": "string"}

    assert validate_pack_semantics(pack).ok


def test_display_formatting_for_unit_percent_and_money() -> None:
    config = {
        "properties": [
            {
                "apiName": "ratio",
                "dataType": {"type": "double"},
                "_valueTypeConfig": {"displayFormat": "percent", "scale": 1},
            },
            {
                "apiName": "quantity",
                "dataType": {"type": "integer"},
                "_valueTypeConfig": {"unit": "件"},
            },
            {
                "apiName": "amount",
                "dataType": {"type": "struct"},
                "valueFormatting": "decimal:2",
            },
        ]
    }
    data = {
        "ratio": 0.256,
        "quantity": 12,
        "amount": {"amount": "19.5", "currency": "CNY"},
    }

    formatted = format_display_values(config, data)

    assert formatted["ratio"]["text"] == "25.6%"
    assert formatted["quantity"]["text"] == "12 件"
    assert formatted["amount"]["text"] == "19.50 CNY"


def test_conditional_formatting_uses_restricted_cel() -> None:
    config = {
        "properties": [
            {
                "apiName": "risk",
                "dataType": {"type": "integer"},
                "conditionalFormatting": [
                    {"when": "value >= 80", "tone": "danger"},
                    {"when": "value >= 50", "tone": "warning"},
                ],
            }
        ]
    }

    assert format_display_values(config, {"risk": 90})["risk"]["tone"] == "danger"
    assert format_display_values(config, {"risk": 60})["risk"]["tone"] == "warning"
    assert format_display_values(config, {"risk": 10}).get("risk", {}).get("tone") is None


def test_malformed_condition_does_not_break_read() -> None:
    config = {
        "properties": [
            {
                "apiName": "risk",
                "dataType": {"type": "integer"},
                "conditionalFormatting": [{"when": "@@@", "tone": "warning"}],
            }
        ]
    }
    assert format_display_values(config, {"risk": 5}) == {}
