from __future__ import annotations

from typing import Any

import pytest
from jsonschema import Draft202012Validator

from odp_db.action_service import (
    ActionContractInvalid,
    ActionTargetAmbiguous,
    _approval_config,
    build_parameter_schema,
    target_parameter,
    validate_parameters,
)

SHARED_TYPES: dict[str, dict[str, Any]] = {
    "Money": {
        "apiName": "Money",
        "dataType": {
            "type": "struct",
            "fields": {
                "amount": {"type": "decimal", "precision": 18, "scale": 2},
                "currency": {"type": "string"},
            },
        },
    }
}

ACTION: dict[str, Any] = {
    "apiName": "TestAction",
    "displayName": "Test action",
    "parameters": [
        {
            "name": "target",
            "displayName": "Target",
            "dataType": {"type": "objectRef", "objectType": "Order"},
            "required": True,
        },
        {
            "name": "amount",
            "displayName": "Amount",
            "dataType": {"type": "shared", "sharedPropertyType": "Money"},
            "required": True,
        },
        {
            "name": "reason",
            "displayName": "Reason",
            "dataType": {"type": "string"},
            "required": True,
        },
        {
            "name": "priority",
            "displayName": "Priority",
            "dataType": {"type": "integer"},
        },
        {
            "name": "tags",
            "displayName": "Tags",
            "dataType": {"type": "array", "itemType": {"type": "string"}},
        },
        {
            "name": "mode",
            "displayName": "Mode",
            "dataType": {"type": "enum", "values": ["fast", "slow"]},
        },
    ],
}


def _valid_parameters() -> dict[str, Any]:
    return {
        "target": {"objectType": "Order", "primaryKey": "O-1"},
        "amount": {"amount": "12.50", "currency": "CNY"},
        "reason": "customer request",
        "priority": 2,
        "tags": ["a", "b"],
        "mode": "fast",
    }


def test_parameter_schema_is_valid_and_declares_required_fields() -> None:
    schema = build_parameter_schema(ACTION, SHARED_TYPES)

    Draft202012Validator.check_schema(schema)
    assert schema["required"] == ["target", "amount", "reason"]
    assert schema["additionalProperties"] is False
    assert schema["properties"]["target"] == {
        "type": "object",
        "properties": {
            "primaryKey": {"type": "string", "minLength": 1},
            "objectType": {"type": "string", "const": "Order"},
        },
        "required": ["primaryKey"],
        "additionalProperties": False,
    }
    assert schema["properties"]["amount"]["type"] == "object"
    assert schema["properties"]["amount"]["additionalProperties"] is False
    assert schema["properties"]["amount"]["properties"]["amount"]["oneOf"][0]["type"] == "string"
    assert schema["properties"]["mode"]["enum"] == ["fast", "slow"]
    assert schema["properties"]["tags"]["items"] == {"type": "string"}


def test_validate_parameters_accepts_valid_input_and_copies_it() -> None:
    parameters = _valid_parameters()
    validated, issues = validate_parameters(
        build_parameter_schema(ACTION, SHARED_TYPES), parameters
    )

    assert issues == []
    assert validated == parameters
    assert validated is not parameters


def test_validate_parameters_reports_field_paths_and_codes() -> None:
    schema = build_parameter_schema(ACTION, SHARED_TYPES)

    _, missing = validate_parameters(
        schema,
        {**_valid_parameters(), "reason": None},
    )
    assert [(issue.path, issue.code) for issue in missing] == [
        ("parameters.reason", "INVALID_TYPE")
    ]

    invalid_enum = {**_valid_parameters(), "mode": "unknown"}
    _, enum_issues = validate_parameters(schema, invalid_enum)
    assert [(issue.path, issue.code) for issue in enum_issues] == [
        ("parameters.mode", "INVALID_ENUM")
    ]

    missing_required = _valid_parameters()
    del missing_required["reason"]
    _, required_issues = validate_parameters(schema, missing_required)
    assert [(issue.path, issue.code) for issue in required_issues] == [
        ("parameters.reason", "MISSING_REQUIRED")
    ]

    unknown = {**_valid_parameters(), "extra": True}
    _, unknown_issues = validate_parameters(schema, unknown)
    assert [(issue.path, issue.code) for issue in unknown_issues] == [
        ("parameters", "UNKNOWN_PARAMETER")
    ]

    wrong_type = {
        **_valid_parameters(),
        "target": {"objectType": "Supplier", "primaryKey": "S-1"},
    }
    _, type_issues = validate_parameters(schema, wrong_type)
    assert [(issue.path, issue.code) for issue in type_issues] == [
        ("parameters.target.objectType", "INVALID_VALUE")
    ]


def test_target_parameter_detects_none_single_multiple_and_ambiguous() -> None:
    assert target_parameter({"parameters": []}) == (None, None)
    assert target_parameter(ACTION) == ("target", "Order")

    multiple = {
        "parameters": [
            {
                "name": "targets",
                "dataType": {"type": "objectRef", "objectType": "Order"},
                "multiple": True,
            }
        ]
    }
    assert target_parameter(multiple) == (None, None)

    ambiguous = {
        "parameters": [
            {"name": "from", "dataType": {"type": "objectRef", "objectType": "Order"}},
            {"name": "to", "dataType": {"type": "objectRef", "objectType": "Supplier"}},
        ]
    }
    with pytest.raises(ActionTargetAmbiguous) as error:
        target_parameter(ambiguous)
    assert error.value.details == [{"objectRefParameters": ["from", "to"]}]


def test_shared_property_cycle_is_rejected() -> None:
    shared = {
        "A": {"dataType": {"type": "shared", "sharedPropertyType": "B"}},
        "B": {"dataType": {"type": "shared", "sharedPropertyType": "A"}},
    }
    action = {
        "parameters": [
            {
                "name": "value",
                "dataType": {"type": "shared", "sharedPropertyType": "A"},
            }
        ]
    }
    with pytest.raises(ActionContractInvalid):
        build_parameter_schema(action, shared)


def test_approval_config_keeps_simple_approval_as_one_stage() -> None:
    config = {
        "governance": {
            "autonomy": {
                "requiresHumanApproval": True,
                "approval": {
                    "roles": ["finance-approver"],
                    "users": ["lead@example.com"],
                    "quorum": 2,
                    "timeout": "PT24H",
                },
            }
        }
    }

    resolved = _approval_config(config)

    assert resolved is not None
    assert resolved["quorum"] == 2
    assert resolved["stageCount"] == 1
    assert resolved["stages"] == [
        {
            "name": "审批",
            "requiredRoles": ["finance-approver"],
            "requiredGroups": [],
            "requiredUsers": ["lead@example.com"],
            "quorum": 2,
            "timeout": "PT24H",
        }
    ]


def test_approval_config_normalizes_serial_stages_and_inherits_defaults() -> None:
    config = {
        "governance": {
            "autonomy": {
                "requiresHumanApproval": True,
                "approval": {
                    "roles": ["finance-approver"],
                    "quorum": 2,
                    "timeout": "PT24H",
                    "stages": [
                        {"name": "财务复核", "quorum": 1},
                        {
                            "name": "总监审批",
                            "roles": ["finance-director"],
                            "groups": ["finance"],
                            "timeout": "PT12H",
                        },
                    ],
                },
            }
        }
    }

    resolved = _approval_config(config)

    assert resolved is not None
    assert resolved["stageCount"] == 2
    # Top-level fields describe the first current stage for the existing UI.
    assert resolved["requiredRoles"] == ["finance-approver"]
    assert resolved["quorum"] == 1
    assert resolved["stages"] == [
        {
            "name": "财务复核",
            "requiredRoles": ["finance-approver"],
            "requiredGroups": [],
            "requiredUsers": [],
            "quorum": 1,
            "timeout": "PT24H",
        },
        {
            "name": "总监审批",
            "requiredRoles": ["finance-director"],
            "requiredGroups": ["finance"],
            "requiredUsers": [],
            "quorum": 2,
            "timeout": "PT12H",
        },
    ]


def test_approval_config_absent_without_human_approval() -> None:
    assert _approval_config({"governance": {"autonomy": {"requiresHumanApproval": False}}}) is None
