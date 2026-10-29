from __future__ import annotations

from typing import Any

import pytest

from odp_core.csv_import import (
    CsvImportError,
    map_row,
    parse_csv,
    suggest_mapping,
    validate_mapping,
)

CONFIG: dict[str, Any] = {
    "primaryKey": "orderId",
    "titleKey": "orderNumber",
    "properties": [
        {"apiName": "orderId", "displayName": "Order ID", "dataType": {"type": "string"}},
        {"apiName": "orderNumber", "displayName": "Order Number", "dataType": {"type": "string"}},
        {
            "apiName": "status",
            "displayName": "Status",
            "dataType": {"type": "enum", "values": ["draft", "submitted"]},
            "required": True,
        },
        {"apiName": "quantity", "displayName": "Quantity", "dataType": {"type": "integer"}},
        {"apiName": "active", "displayName": "Active", "dataType": {"type": "boolean"}},
        {"apiName": "total", "displayName": "Total", "dataType": {"type": "decimal"}},
        {"apiName": "note", "displayName": "Note", "dataType": {"type": "string"}},
        {"apiName": "extra", "displayName": "Extra", "dataType": {"type": "json"}},
    ],
}
SHARED: dict[str, dict[str, Any]] = {}


def test_parse_csv_tracks_original_line_numbers_and_quoted_newlines() -> None:
    content = (
        "\ufefforderId,orderNumber,status\n"
        "O-1,ORD-1,draft\n"
        'O-2,"ORD\n-2",draft\n'
        "O-3,ORD-3,submitted\n"
    ).encode()

    document = parse_csv(content, max_rows=10)

    assert document.columns == ("orderId", "orderNumber", "status")
    assert [row.row_number for row in document.rows] == [1, 2, 3]
    assert [row.line_number for row in document.rows] == [2, 3, 5]
    assert document.rows[1].values["orderNumber"] == "ORD\n-2"


def test_parse_csv_rejects_duplicate_or_empty_headers() -> None:
    with pytest.raises(CsvImportError) as duplicate:
        parse_csv(b"a,b,a\n1,2,3\n", max_rows=10)
    assert duplicate.value.code == "DUPLICATE_COLUMN"

    with pytest.raises(CsvImportError) as empty:
        parse_csv(b"a,,c\n1,2,3\n", max_rows=10)
    assert empty.value.code == "INVALID_HEADER"


def test_parse_csv_rejects_too_many_rows() -> None:
    with pytest.raises(CsvImportError) as exc_info:
        parse_csv(b"a\n1\n2\n", max_rows=1)
    assert exc_info.value.code == "TOO_MANY_ROWS"
    assert exc_info.value.row_number == 2


def test_suggest_mapping_uses_api_names_display_names_and_case() -> None:
    mapping = suggest_mapping(
        ("order_id", "Order Number", "STATUS", "unknown"),
        CONFIG,
    )

    assert mapping == {
        "order_id": "orderId",
        "Order Number": "orderNumber",
        "STATUS": "status",
    }


def test_validate_mapping_reports_unknown_duplicate_and_unmapped_required() -> None:
    issues = validate_mapping(
        {
            "id": "orderId",
            "title": "orderNumber",
            "secondTitle": "orderNumber",
            "missing": "notAProperty",
        },
        ("id", "title", "secondTitle", "missing"),
        CONFIG,
    )
    codes = {issue.code for issue in issues}

    assert {"DUPLICATE_MAPPING", "UNKNOWN_PROPERTY", "REQUIRED_PROPERTY_UNMAPPED"} <= codes

    primary = validate_mapping(
        {"title": "orderNumber", "status": "status"},
        ("title", "status"),
        CONFIG,
    )
    assert any(issue.code == "PRIMARY_KEY_UNMAPPED" for issue in primary)


def test_map_row_coerces_scalars_and_reports_bad_cells() -> None:
    document = parse_csv(
        b"orderId,orderNumber,status,quantity,active,total,extra\n"
        b'O-1,ORD-1,draft,7,yes,12.50,"{""a"": 1}"\n'
        b"O-2,ORD-2,draft,not-a-number,maybe,abc,[1,2]\n",
        max_rows=10,
    )
    mapping = {
        "orderId": "orderId",
        "orderNumber": "orderNumber",
        "status": "status",
        "quantity": "quantity",
        "active": "active",
        "total": "total",
        "extra": "extra",
    }

    data, issues = map_row(document.rows[0], mapping, CONFIG, SHARED)
    assert data == {
        "orderId": "O-1",
        "orderNumber": "ORD-1",
        "status": "draft",
        "quantity": 7,
        "active": True,
        "total": "12.50",
        "extra": {"a": 1},
    }
    assert issues == []

    _, bad_issues = map_row(document.rows[1], mapping, CONFIG, SHARED)
    assert {issue.column for issue in bad_issues} == {
        "quantity",
        "active",
        "total",
        "extra",
    }
    assert {issue.code for issue in bad_issues} == {"INVALID_TYPE"}
