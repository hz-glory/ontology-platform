"""Unit tests for generic JDBC/OData adapters."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from odp_db.protocol_connectors import (
    DriverUnavailable,
    JdbcAdapter,
    MockAdapter,
    ODataAdapter,
    ProtocolConfigInvalid,
    adapter_for_connection,
    validate_protocol_config,
)


def _jdbc_config(**overrides: object) -> dict[str, object]:
    config: dict[str, object] = {
        "driver": "mock",
        "url": "mock://oracle-erp",
        "tables": ["orders"],
        "fixture": {
            "orders": [
                {"order_id": "O-1", "status": "new", "updated_at": "2026-01-01"},
                {"order_id": "O-2", "status": "done", "updated_at": "2026-01-02"},
            ]
        },
    }
    config.update(overrides)
    return config


def test_validate_jdbc_config_and_mock_adapter() -> None:
    config = validate_protocol_config("jdbc", _jdbc_config())
    assert config.tables == ("orders",)
    adapter = adapter_for_connection(
        SimpleNamespace(
            type="jdbc", config_json=_jdbc_config(), secret_ref=None  # type: ignore[arg-type]
        )
    )
    assert isinstance(adapter, MockAdapter)
    adapter.test()
    columns = adapter.profile("orders")
    assert {column.name for column in columns} == {"order_id", "status", "updated_at"}
    rows = adapter.read_rows(
        "orders", ["order_id", "status"], watermark_column="updated_at", watermark="2026-01-01"
    )
    assert [row["order_id"] for row in rows] == ["O-2"]
    assert adapter.upsert(
        "orders", [{"order_id": "O-3", "status": "new"}], keys=["order_id"]
    ) == 1


def test_config_validation_rejects_unsafe_values() -> None:
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("jdbc", _jdbc_config(tables=[]))
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("jdbc", _jdbc_config(tables=["bad-table"]))
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("jdbc", _jdbc_config(driver="oracle", url="http://evil"))
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("jdbc", _jdbc_config(driverPath="../driver.jar", url="jdbc:x"))
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("jdbc", _jdbc_config(timeoutSeconds=0))
    with pytest.raises(ProtocolConfigInvalid):
        validate_protocol_config("odata", {"baseUrl": "https://evil.example", "tables": ["x"]})
    config = validate_protocol_config("jdbc", _jdbc_config(), "MISSING_SECRET")
    assert config.password is None  # secrets are resolved lazily from env


def test_odata_adapter_builds_allowlisted_urls_and_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    config = validate_protocol_config(
        "odata",
        {
            "baseUrl": "https://sap.example/odata/v4",
            "allowedHosts": ["sap.example"],
            "tables": ["Orders"],
        },
    )
    adapter = ODataAdapter(config)
    captured: list[tuple[str, dict[str, object] | None]] = []

    class _Response:
        status_code = 200
        text = (
            '<edmx:Edmx xmlns:edmx="http://docs.oasis-open.org/odata/ns/edmx">'
            '<Schema xmlns="http://docs.oasis-open.org/odata/ns/edm">'
            '<EntityType Name="Orders"><Property Name="order_id" Type="Edm.String" />'
            "</EntityType></Schema></edmx:Edmx>"
        )

        def json(self) -> dict[str, object]:
            return {"value": [{"order_id": "O-1"}]}

    class _Client:
        def __init__(self, timeout: float) -> None:
            assert timeout == 10.0

        def __enter__(self) -> _Client:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def get(self, url: str, params: dict[str, object] | None = None) -> _Response:
            captured.append((url, params))
            return _Response()

    monkeypatch.setattr("odp_db.protocol_connectors.httpx.Client", _Client)
    assert [column.name for column in adapter.profile("Orders")] == ["order_id"]
    rows = adapter.read_rows(
        "Orders",
        ["order_id", "updated_at"],
        watermark_column="updated_at",
        watermark="2026-01-01",
        limit=5,
    )
    assert rows == [{"order_id": "O-1"}]
    assert captured[-1][0] == "https://sap.example/odata/v4/Orders"
    assert captured[-1][1] is not None
    assert captured[-1][1]["$filter"] == "updated_at gt 2026-01-01"
    assert "%24" not in captured[-1][0]


def test_jdbc_adapter_reports_missing_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    config = validate_protocol_config(
        "jdbc",
        {
            "driver": "oracle.jdbc.OracleDriver",
            "url": "jdbc:oracle:thin:@//db:1521/erp",
            "tables": ["orders"],
        },
    )
    adapter = JdbcAdapter(config)
    monkeypatch.setitem(__import__("sys").modules, "jaydebeapi", None)
    with pytest.raises(DriverUnavailable):
        adapter.test()


def test_mock_adapter_upsert_rejects_unknown_table() -> None:
    config = validate_protocol_config("jdbc", _jdbc_config())
    adapter = MockAdapter(config)
    with pytest.raises(ProtocolConfigInvalid):
        adapter.upsert("not_allowlisted", [{"order_id": "O-9"}], keys=["order_id"])


def test_jdbc_generated_sql_has_no_caller_sql() -> None:
    statement, params = JdbcAdapter._metadata_query("jdbc:oracle:thin:@//db/erp", "orders")
    assert "ALL_TAB_COLUMNS" in statement
    assert params == ("ORDERS",)
    statement, params = JdbcAdapter._metadata_query("jdbc:sqlserver://db", "orders")
    assert "INFORMATION_SCHEMA.COLUMNS" in statement
    assert params == ("orders",)
