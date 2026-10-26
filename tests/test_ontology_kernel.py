from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odp_core.ontology import (
    Severity,
    ValidationResult,
    ValidationStage,
    load_document,
    load_json_schema,
    validate_overlay_semantics,
    validate_pack_semantics,
    validate_schema,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "schema"
PACK_SCHEMA = SCHEMA_DIR / "odp-ontology-pack.schema.json"
OVERLAY_SCHEMA = SCHEMA_DIR / "odp-ontology-overlay.schema.json"
PACK_FILE = SCHEMA_DIR / "examples" / "retail-supply-chain.pack.yaml"
OVERLAY_FILE = SCHEMA_DIR / "examples" / "acme-retail.overlay.yaml"


def load_pack() -> dict:
    return load_document(PACK_FILE)


def load_overlay() -> dict:
    return load_document(OVERLAY_FILE)


def validate_pack_document(pack: dict) -> ValidationResult:
    return validate_schema(
        load_json_schema(PACK_SCHEMA), pack, stage=ValidationStage.PACK_SCHEMA
    ).merge(validate_pack_semantics(pack))


def issue_codes(result: ValidationResult) -> set[str]:
    return {issue.code for issue in result.issues}


def test_retail_pack_and_overlay_are_valid() -> None:
    pack = load_pack()
    overlay = load_overlay()

    result = validate_pack_document(pack)
    result = result.merge(
        validate_schema(
            load_json_schema(OVERLAY_SCHEMA),
            overlay,
            stage=ValidationStage.OVERLAY_SCHEMA,
        )
    )
    result = result.merge(validate_overlay_semantics(pack, overlay))

    assert result.ok, [issue.message for issue in result.errors]
    assert result.issues == ()


def test_loader_supports_json(tmp_path: Path) -> None:
    pack = load_pack()
    json_path = tmp_path / "pack.json"
    json_path.write_text(json.dumps(pack), encoding="utf-8")

    assert load_document(json_path) == pack


def test_loader_rejects_unknown_extension(tmp_path: Path) -> None:
    path = tmp_path / "pack.txt"
    path.write_text("not an ontology document", encoding="utf-8")

    with pytest.raises(ValueError, match="unsupported ontology document type"):
        load_document(path)


def test_schema_reports_missing_required_fields() -> None:
    result = validate_schema(
        load_json_schema(PACK_SCHEMA),
        {"apiVersion": "odp/v1alpha1", "kind": "OntologyPack"},
        stage=ValidationStage.PACK_SCHEMA,
    )

    assert not result.ok
    assert issue_codes(result) == {"SCHEMA_INVALID"}
    assert all(issue.stage is ValidationStage.PACK_SCHEMA for issue in result.errors)


def test_semantic_validation_finds_duplicate_object_type() -> None:
    pack = load_pack()
    pack["spec"]["objectTypes"].append(copy.deepcopy(pack["spec"]["objectTypes"][0]))

    result = validate_pack_semantics(pack)

    assert "DUPLICATE_API_NAME" in issue_codes(result)
    assert any(issue.severity is Severity.ERROR for issue in result.errors)


def test_hidden_required_property_requires_default() -> None:
    pack = load_pack()
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order_number = next(item for item in order["properties"] if item["apiName"] == "orderNumber")
    order_number["projections"] = {"form": False}

    result = validate_pack_semantics(pack)

    assert "HIDDEN_REQUIRED_WITHOUT_DEFAULT" in issue_codes(result)


def test_unknown_object_reference_is_rejected() -> None:
    pack = load_pack()
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"].append(
        {
            "apiName": "customer",
            "displayName": "Customer",
            "dataType": {"type": "objectRef", "objectType": "MissingCustomer"},
        }
    )

    result = validate_pack_semantics(pack)

    assert "UNKNOWN_OBJECT_REF" in issue_codes(result)


def test_duplicate_action_parameter_is_rejected() -> None:
    pack = load_pack()
    action = next(
        item for item in pack["spec"]["actionTypes"] if item["apiName"] == "ApproveRefund"
    )
    action["parameters"].append(copy.deepcopy(action["parameters"][0]))

    result = validate_pack_semantics(pack)

    assert "DUPLICATE_PARAMETER" in issue_codes(result)


def test_duplicate_rest_path_is_rejected() -> None:
    pack = load_pack()
    for action in pack["spec"]["actionTypes"][:2]:
        action.setdefault("projections", {})["rest"] = {"path": "/same-path"}

    result = validate_pack_semantics(pack)

    assert "DUPLICATE_REST_PATH" in issue_codes(result)


def test_overlay_unknown_target_is_rejected() -> None:
    pack = load_pack()
    overlay = load_overlay()
    overlay["spec"]["patches"].append(
        {
            "op": "replace",
            "target": {
                "kind": "ObjectType",
                "apiName": "MissingObject",
                "path": "description",
            },
            "value": "missing",
        }
    )

    result = validate_overlay_semantics(pack, overlay)

    assert "OVERLAY_TARGET_NOT_FOUND" in issue_codes(result)


def test_validation_result_serializes_errors_and_warnings() -> None:
    result = ValidationResult(issues=())
    payload = result.to_dict()

    assert payload == {"ok": True, "errors": [], "warnings": []}
