from __future__ import annotations

from odp_db.object_service import _title_for, build_object_data

SHARED_TYPES = {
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

OBJECT_TYPE = {
    "apiName": "Order",
    "primaryKey": "orderId",
    "titleKey": "orderNumber",
    "properties": [
        {
            "apiName": "orderId",
            "displayName": "Order ID",
            "dataType": {"type": "string"},
            "required": True,
            "unique": True,
        },
        {
            "apiName": "orderNumber",
            "displayName": "Order number",
            "dataType": {"type": "string"},
            "required": True,
        },
        {
            "apiName": "status",
            "displayName": "Status",
            "dataType": {"type": "enum", "values": ["draft", "submitted"]},
            "required": True,
            "default": "draft",
        },
        {
            "apiName": "amount",
            "displayName": "Amount",
            "dataType": {"type": "shared", "sharedPropertyType": "Money"},
        },
        {
            "apiName": "supplier",
            "displayName": "Supplier",
            "dataType": {"type": "objectRef", "objectType": "Supplier"},
        },
        {
            "apiName": "internalNote",
            "displayName": "Internal note",
            "dataType": {"type": "string"},
            "projections": {"form": False},
        },
    ],
}


def _codes(issues: list) -> set[str]:
    return {issue.code for issue in issues}


def test_create_applies_defaults_and_recomputes_title() -> None:
    data, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {
            "orderId": "O-1",
            "orderNumber": "ORD-1001",
            "amount": {"amount": "12.50", "currency": "CNY"},
            "supplier": {"objectType": "Supplier", "primaryKey": "S-1"},
        },
    )

    assert issues == []
    assert data["status"] == "draft"
    assert _title_for(OBJECT_TYPE, data, "O-1") == "ORD-1001"


def test_missing_required_and_primary_key_are_field_errors() -> None:
    _, issues = build_object_data(OBJECT_TYPE, SHARED_TYPES, {"status": "submitted"})

    required_paths = {issue.path for issue in issues if issue.code == "REQUIRED"}
    assert required_paths == {"data.orderId", "data.orderNumber"}


def test_unknown_and_form_read_only_properties_are_rejected() -> None:
    _, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {
            "orderId": "O-1",
            "orderNumber": "ORD-1001",
            "unknown": "x",
            "internalNote": "secret",
        },
    )

    by_path = {issue.path: issue.code for issue in issues}
    assert by_path["data.unknown"] == "UNKNOWN_PROPERTY"
    assert by_path["data.internalNote"] == "FORM_READ_ONLY"


def test_type_enum_shared_and_reference_errors() -> None:
    _, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {
            "orderId": 1,
            "orderNumber": "ORD-1001",
            "status": "approved",
            "amount": {"amount": "not-a-number", "currency": "CNY"},
            "supplier": {"primaryKey": None},
        },
    )

    paths = {issue.path for issue in issues}
    assert "data.status" in paths
    assert "data.amount.amount" in paths
    assert "data.supplier" in paths


def test_primary_key_must_be_string_or_integer() -> None:
    _, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {"orderId": True, "orderNumber": "ORD-1001"},
    )

    assert any(issue.path == "data.orderId" and issue.code == "INVALID_TYPE" for issue in issues)


def test_update_merges_partial_data_and_rejects_primary_key_change() -> None:
    existing = {
        "orderId": "O-1",
        "orderNumber": "ORD-1001",
        "status": "draft",
    }

    data, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {"status": "submitted"},
        existing=existing,
    )

    assert issues == []
    assert data == {
        "orderId": "O-1",
        "orderNumber": "ORD-1001",
        "status": "submitted",
    }

    _, issues = build_object_data(
        OBJECT_TYPE,
        SHARED_TYPES,
        {"orderId": "O-2"},
        existing=existing,
    )

    assert _codes(issues) == {"PRIMARY_KEY_IMMUTABLE"}


def test_timeseries_points_are_validated() -> None:
    config = {
        "primaryKey": "seriesId",
        "properties": [
            {"apiName": "seriesId", "dataType": {"type": "string"}, "required": True},
            {
                "apiName": "reading",
                "dataType": {"type": "timeseries", "itemType": {"type": "double"}},
            },
        ],
    }
    good = [
        {"at": "2026-01-01T00:00:00Z", "value": 1.5},
        {"at": "2026-01-02T00:00:00Z", "value": 2},
    ]
    _, issues = build_object_data(config, {}, {"seriesId": "S-1", "reading": good})
    assert _codes(issues) == set()

    bad = [{"at": "not-a-time", "value": "high"}]
    _, issues = build_object_data(config, {}, {"seriesId": "S-1", "reading": bad})
    assert "INVALID_TIMESTAMP" in _codes(issues)
    assert "INVALID_TYPE" in _codes(issues)


def test_title_falls_back_to_primary_key() -> None:
    assert _title_for(OBJECT_TYPE, {"orderId": "O-1"}, "O-1") == "O-1"


def _with_metadata() -> dict:
    import copy

    config = copy.deepcopy(OBJECT_TYPE)
    for prop in config["properties"]:
        if prop["apiName"] == "status":
            prop["editOnly"] = True
            prop["default"] = "draft"
        if prop["apiName"] == "orderNumber":
            prop["dataType"] = {"type": "double"}
            prop["_valueTypeConfig"] = {
                "apiName": "ratio",
                "baseType": "double",
                "minimum": 0,
                "maximum": 1,
                "scale": 2,
            }
    return config


def test_edit_only_property_is_rejected_on_create_but_allowed_on_update() -> None:
    config = _with_metadata()
    data, issues = build_object_data(
        config,
        SHARED_TYPES,
        {"orderId": "O-1", "status": "submitted"},
    )
    assert "EDIT_ONLY_ON_CREATE" in _codes(issues)
    assert data["status"] == "draft"  # the declared default still applies

    existing = {"orderId": "O-1", "orderNumber": "ORD-1", "status": "draft"}
    data, issues = build_object_data(
        config,
        SHARED_TYPES,
        {"status": "submitted"},
        existing=existing,
    )
    assert "EDIT_ONLY_ON_CREATE" not in _codes(issues)
    assert data["status"] == "submitted"


def test_value_type_constraints_are_enforced() -> None:
    config = _with_metadata()
    _, issues = build_object_data(
        config,
        SHARED_TYPES,
        {"orderId": "O-1", "orderNumber": 0.5},
        allow_form_hidden=True,
    )
    assert _codes(issues) == set()

    _, issues = build_object_data(
        config,
        SHARED_TYPES,
        {"orderId": "O-1", "orderNumber": 1.234},
        allow_form_hidden=True,
    )
    assert "VALUE_TYPE_SCALE" in _codes(issues)

    _, issues = build_object_data(
        config,
        SHARED_TYPES,
        {"orderId": "O-1", "orderNumber": 2},
        allow_form_hidden=True,
    )
    assert "VALUE_TYPE_MAX" in _codes(issues)


def test_value_type_precision_and_date_semantics_are_enforced() -> None:
    config = {
        "apiName": "Invoice",
        "primaryKey": "invoiceId",
        "titleKey": "invoiceId",
        "properties": [
            {"apiName": "invoiceId", "dataType": {"type": "string"}, "required": True},
            {
                "apiName": "total",
                "dataType": {"type": "decimal"},
                "_valueTypeConfig": {
                    "apiName": "money",
                    "baseType": "decimal",
                    "precision": 5,
                    "scale": 2,
                    "unit": "CNY",
                },
            },
            {
                "apiName": "issuedOn",
                "dataType": {"type": "date"},
                "_valueTypeConfig": {"apiName": "businessDate", "baseType": "date"},
            },
        ],
    }
    _, issues = build_object_data(
        config,
        {},
        {"invoiceId": "I-1", "total": 12345.67, "issuedOn": "not-a-date"},
        allow_form_hidden=True,
    )
    codes = _codes(issues)
    assert "VALUE_TYPE_PRECISION" in codes
    assert "VALUE_TYPE_DATE_INVALID" in codes
