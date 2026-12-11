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


def _with_value_type(pack: dict, **overrides: object) -> dict:
    pack = copy.deepcopy(pack)
    pack["spec"]["valueTypes"] = [
        {
            "apiName": "percent",
            "displayName": "百分比",
            "baseType": "double",
            "unit": "percent",
            "minimum": 0,
            "maximum": 1,
            **overrides,
        }
    ]
    return pack


def test_timeseries_property_is_valid() -> None:
    pack = load_pack()
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"].append(
        {
            "apiName": "throughput",
            "displayName": "产量时序",
            "dataType": {"type": "timeseries", "itemType": {"type": "double"}},
        }
    )
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["objectTypes"][0]["properties"][-1]["derived"] = {
        "language": "cel",
        "expression": "1",
    }
    assert "DERIVED_TYPE_UNSUPPORTED" in issue_codes(validate_pack_document(invalid))


def test_entity_resolutions_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["entityResolutions"] = [
        {
            "apiName": "supplierDedupe",
            "displayName": "供应商去重",
            "objectType": "Supplier",
            "matchKeys": ["name"],
            "strategy": "manual",
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["entityResolutions"][0]["matchKeys"] = ["missing"]
    assert "ENTITY_RESOLUTION_KEY_NOT_FOUND" in issue_codes(validate_pack_document(invalid))

    survivorship = copy.deepcopy(pack)
    rule = survivorship["spec"]["entityResolutions"][0]
    rule.update(
        {
            "strategy": "sourcePriority",
            "sourceProperty": "name",
            "sourcePriority": ["ERP", "MES"],
            "confidenceFields": ["status"],
            "confidenceWeights": {"status": 1.0, "name": 0.0},
            "sourcePriorityBonus": 0.2,
            "goldenFields": ["riskTier"],
            "confidenceThreshold": 0.7,
            "autoMerge": True,
        }
    )
    assert validate_pack_document(survivorship).ok

    missing_priority = copy.deepcopy(survivorship)
    del missing_priority["spec"]["entityResolutions"][0]["sourcePriority"]
    assert "ENTITY_RESOLUTION_PRIORITY_REQUIRED" in issue_codes(
        validate_pack_document(missing_priority)
    )

    bad_field = copy.deepcopy(survivorship)
    bad_field["spec"]["entityResolutions"][0]["goldenFields"] = ["missing"]
    assert "ENTITY_RESOLUTION_FIELD_NOT_FOUND" in issue_codes(
        validate_pack_document(bad_field)
    )

    bad_weight = copy.deepcopy(survivorship)
    bad_weight["spec"]["entityResolutions"][0]["confidenceWeights"] = {"missing": 1.0}
    assert "ENTITY_RESOLUTION_FIELD_NOT_FOUND" in issue_codes(
        validate_pack_document(bad_weight)
    )


def test_protected_resources_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["protectedResources"] = [
        {
            "apiName": "ordersProtected",
            "displayName": "订单受保护资源",
            "resources": {"objectTypes": ["Order"]},
            "requiredRoles": ["owner"],
            "minApprovals": 1,
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["protectedResources"][0]["resources"]["objectTypes"] = ["Missing"]
    assert "PROTECTED_RESOURCE_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_multi_source_views_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["multiSourceViews"] = [
        {
            "apiName": "supplierGolden",
            "displayName": "供应商黄金记录",
            "objectType": "Supplier",
            "matchKeys": ["name"],
            "sources": [
                {"objectType": "Supplier", "priority": 0},
                {"objectType": "Refund", "priority": 1},
            ],
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["multiSourceViews"][0]["sources"][1]["objectType"] = "Missing"
    assert "MULTI_SOURCE_VIEW_SOURCE_NOT_FOUND" in issue_codes(validate_pack_document(invalid))

    duplicate = copy.deepcopy(pack)
    duplicate["spec"]["multiSourceViews"][0]["sources"][1]["priority"] = 0
    assert "MULTI_SOURCE_VIEW_PRIORITY_DUPLICATE" in issue_codes(
        validate_pack_document(duplicate)
    )


def test_explorer_panels_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["explorerCharts"] = [
        {
            "apiName": "ordersByStatus",
            "displayName": "订单状态分布",
            "objectType": "Order",
            "kind": "bar",
            "groupBy": "status",
            "metric": {"function": "count"},
        }
    ]
    pack["spec"]["explorerComparisons"] = [
        {
            "apiName": "orderSetDiff",
            "displayName": "订单集合比较",
            "objectType": "Order",
            "left": "status:eq:draft",
            "right": "status:eq:submitted",
            "fields": ["status"],
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["explorerCharts"][0]["groupBy"] = "missing"
    assert "EXPLORER_CHART_FIELD_NOT_FOUND" in issue_codes(validate_pack_document(invalid))

    invalid_comparison = copy.deepcopy(pack)
    invalid_comparison["spec"]["explorerComparisons"][0]["fields"] = ["missing"]
    assert "EXPLORER_COMPARISON_FIELD_NOT_FOUND" in issue_codes(
        validate_pack_document(invalid_comparison)
    )


def test_explorer_pivots_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["explorerPivots"] = [
        {
            "apiName": "orderStatusByTier",
            "displayName": "订单状态 × 等级",
            "objectType": "Order",
            "rows": "status",
            "columns": "supplierId",
            "metric": {"function": "count"},
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["explorerPivots"][0]["columns"] = "missing"
    assert "EXPLORER_PIVOT_FIELD_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_quality_rules_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["qualityRules"] = [
        {
            "apiName": "validStatus",
            "displayName": "合法状态",
            "objectType": "Order",
            "property": "status",
            "kind": "enum",
            "value": "draft,submitted",
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["qualityRules"][0]["property"] = "missing"
    assert "QUALITY_RULE_PROPERTY_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_object_policies_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["objectPolicies"] = [
        {
            "apiName": "ownOrders",
            "displayName": "只看自己的订单",
            "objectType": "Order",
            "roles": ["owner"],
            "condition": {"property": "status", "operator": "eq", "value": "draft"},
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["objectPolicies"][0]["condition"]["property"] = "missing"
    assert "OBJECT_POLICY_PROPERTY_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_automations_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["automations"] = [
        {
            "apiName": "highRiskSupplier",
            "displayName": "高风险供应商",
            "objectType": "Supplier",
            "condition": {
                "kind": "threshold",
                "property": "riskTier",
                "operator": "eq",
                "value": "high",
            },
            "effects": [{"type": "action", "action": "EscalateSupplierRisk", "parameters": {}}],
        }
    ]
    codes = issue_codes(validate_pack_document(pack))
    assert "AUTOMATION_ACTION_NOT_FOUND" in codes

    valid = copy.deepcopy(pack)
    valid["spec"]["automations"][0]["effects"][0]["action"] = next(
        item["apiName"] for item in valid["spec"]["actionTypes"]
    )
    assert validate_pack_document(valid).ok

    # R3+ conditions and effects: composite conditions, dataset/time windows,
    # function/notify effects, fallback and runtime silence windows.
    extended = copy.deepcopy(valid)
    extended["spec"]["functions"] = [
        {
            "apiName": "riskScore",
            "displayName": "风险评分",
            "language": "cel",
            "expression": "1 + 1",
        }
    ]
    automation = extended["spec"]["automations"][0]
    automation["condition"] = {
        "kind": "allOf",
        "conditions": [
            {"kind": "threshold", "property": "riskTier", "operator": "eq", "value": "high"},
            {"kind": "timeWindow", "notBefore": "08:00", "notAfter": "18:00"},
        ],
    }
    automation["effects"] = [
        {"type": "function", "function": next(item["apiName"] for item in extended["spec"]["functions"])},
        {"type": "notify", "title": "风险提醒", "message": "$primaryKey", "recipients": ["owner"]},
    ]
    automation["fallback"] = [
        {
            "type": "action",
            "action": next(item["apiName"] for item in extended["spec"]["actionTypes"]),
            "parameters": {},
        }
    ]
    automation["silenceUntil"] = "2026-12-31T00:00:00Z"
    assert validate_pack_document(extended).ok

    bad_function = copy.deepcopy(extended)
    bad_function["spec"]["automations"][0]["effects"][0]["function"] = "missingFunction"
    assert "AUTOMATION_FUNCTION_NOT_FOUND" in issue_codes(validate_pack_document(bad_function))


def test_object_views_validate_references() -> None:
    pack = load_pack()
    pack["spec"]["objectViews"] = [
        {
            "apiName": "supplierInbox",
            "displayName": "供应商收件箱",
            "objectType": "Supplier",
            "kind": "inbox",
            "columns": ["supplierId", "name", "status"],
            "filters": ["status:eq:active"],
            "sort": "name:asc",
            "actions": [],
            "linkTypes": ["OrderSupplier"],
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["objectViews"][0]["columns"] = ["missingColumn"]
    assert "OBJECT_VIEW_COLUMN_NOT_FOUND" in issue_codes(validate_pack_document(invalid))

    invalid = copy.deepcopy(pack)
    invalid["spec"]["objectViews"][0]["objectType"] = "MissingType"
    assert "OBJECT_VIEW_OBJECT_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_functions_validate_and_are_referenced_by_actions() -> None:
    pack = load_pack()
    pack["spec"]["functions"] = [
        {
            "apiName": "doubleValue",
            "displayName": "翻倍",
            "language": "cel",
            "parameters": [
                {"name": "amount", "displayName": "金额", "dataType": {"type": "double"}}
            ],
            "expression": "amount * 2",
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["functions"][0]["expression"] = "missing * 2"
    assert "FUNCTION_INVALID" in issue_codes(validate_pack_document(invalid))

    invalid = copy.deepcopy(pack)
    action = next(
        item for item in invalid["spec"]["actionTypes"] if item.get("rules")
    )
    action["rules"].append({"type": "function", "function": "missingFunction", "inputs": {}})
    assert "ACTION_RULE_FUNCTION_NOT_FOUND" in issue_codes(validate_pack_document(invalid))


def test_link_properties_validate() -> None:
    pack = load_pack()
    link = next(item for item in pack["spec"]["linkTypes"] if item["apiName"] == "OrderSupplier")
    link["properties"] = [
        {
            "apiName": "allocation",
            "displayName": "份额",
            "dataType": {"type": "double"},
            "required": True,
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid_link = next(
        item for item in invalid["spec"]["linkTypes"] if item["apiName"] == "OrderSupplier"
    )
    invalid_link["properties"].append(
        {
            "apiName": "allocation",
            "displayName": "份额",
            "dataType": {"type": "double"},
        }
    )
    assert "DUPLICATE_LINK_PROPERTY" in issue_codes(validate_pack_document(invalid))


def test_type_groups_validate_members() -> None:
    pack = load_pack()
    pack["spec"]["typeGroups"] = [
        {
            "apiName": "commerce",
            "displayName": "商贸",
            "objectTypes": ["Order", "Supplier"],
        }
    ]
    assert validate_pack_document(pack).ok

    invalid = copy.deepcopy(pack)
    invalid["spec"]["typeGroups"][0]["objectTypes"] = ["MissingType"]
    assert "TYPE_GROUP_UNKNOWN_OBJECT" in issue_codes(validate_pack_document(invalid))


def test_value_type_and_property_metadata_validate() -> None:
    pack = _with_value_type(load_pack())
    status = pack["spec"]["objectTypes"][0]["properties"][1]
    status["valueType"] = "percent"
    status["dataType"] = {"type": "double"}
    status.pop("required", None)
    status["editOnly"] = True
    status["default"] = 0.0
    status["valueFormatting"] = "percent"
    status["conditionalFormatting"] = [
        {"when": "value > 0.5", "tone": "warning"},
    ]

    assert validate_pack_document(pack).ok


@pytest.mark.parametrize(
    ("mutate", "code"),
    [
        (lambda p: p["spec"]["objectTypes"][0]["properties"][0].update(valueType="missing"), "UNKNOWN_VALUE_TYPE"),
        (
            lambda p: (
                p["spec"]["objectTypes"][0]["properties"][0].update(
                    valueType="percent", dataType={"type": "string"}
                )
            ),
            "VALUE_TYPE_BASE_MISMATCH",
        ),
        (
            lambda p: p["spec"]["valueTypes"][0].update(minimum=2, maximum=1),
            "VALUE_TYPE_RANGE_INVALID",
        ),
        (
            lambda p: p["spec"]["valueTypes"][0].update(precision=2, scale=4),
            "VALUE_TYPE_PRECISION_INVALID",
        ),
        (
            lambda p: p["spec"]["objectTypes"][0]["properties"][0].update(
                editOnly=True, derived={"language": "cel", "expression": "1"}
            ),
            "EDIT_ONLY_DERIVED_CONFLICT",
        ),
        (
            lambda p: p["spec"]["objectTypes"][0]["properties"][0].update(
                editOnly=True, required=True
            ),
            "EDIT_ONLY_REQUIRED_WITHOUT_DEFAULT",
        ),
    ],
)
def test_value_type_semantic_issues(mutate: object, code: str) -> None:
    pack = _with_value_type(load_pack())
    mutate(pack)  # type: ignore[operator]

    assert code in issue_codes(validate_pack_document(pack))
