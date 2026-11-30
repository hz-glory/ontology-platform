"""CDC changelog collapse and file/object connector helpers."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from odp_db.integration_service import _apply_changelog, _csv_dataset_paths, _csv_rows
from odp_db.models import Connection, Dataset


def _mapping(
    *, key: str = "id", watermark: str | None = "seq", tombstone: str | None = "deleted"
) -> Any:
    return SimpleNamespace(
        key_column=key,
        watermark_column=watermark,
        tombstone_column=tombstone,
    )


def test_cdc_collapses_to_latest_row_per_key() -> None:
    rows = [
        {"id": "A", "seq": 1, "value": "old", "op": "I"},
        {"id": "B", "seq": 2, "value": "b", "op": "I"},
        {"id": "A", "seq": 3, "value": "new", "op": "U"},
    ]
    result = _apply_changelog(
        rows,
        {"primaryKey": "id", "orderColumn": "seq", "deleteColumn": "op"},
        _mapping(),
    )
    assert sorted((row["id"], row["value"]) for row in result) == [("A", "new"), ("B", "b")]


def test_cdc_delete_event_becomes_tombstone() -> None:
    rows = [
        {"id": "A", "seq": 1, "value": "old", "op": "I"},
        {"id": "A", "seq": 5, "op": "D"},
    ]
    result = _apply_changelog(
        rows,
        {"primaryKey": "id", "orderColumn": "seq", "deleteColumn": "op", "deleteValues": ["D"]},
        _mapping(),
    )
    assert len(result) == 1
    assert result[0]["deleted"] is True


def test_cdc_uses_mapping_defaults() -> None:
    rows = [{"id": "A", "seq": 1, "op": "DELETE"}, {"id": "A", "seq": 2, "op": "I"}]
    result = _apply_changelog(rows, {"deleteColumn": "op"}, _mapping())
    assert result[0]["op"] == "I"


def _connection(base: Path) -> Connection:
    return Connection(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        name="files",
        type="csv",
        config_json={"basePath": str(base)},
        status="active",
    )


def _dataset(ref: str) -> Dataset:
    return Dataset(
        id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        connection_id=uuid.uuid4(),
        name="rows",
        kind="file",
        physical_ref=ref,
        config_json={},
        status="active",
    )


def test_csv_glob_reads_multiple_files(tmp_path: Path) -> None:
    (tmp_path / "part-001.csv").write_text("id,name\n1,alpha\n", encoding="utf-8")
    (tmp_path / "part-002.csv").write_text("id,name\n2,beta\n", encoding="utf-8")
    connection = _connection(tmp_path)

    paths = _csv_dataset_paths(connection, "part-*.csv")
    assert [path.name for path in paths] == ["part-001.csv", "part-002.csv"]
    rows = _csv_rows(connection, _dataset("part-*.csv"))
    assert [row["name"] for row in rows] == ["alpha", "beta"]


def test_csv_glob_rejects_escaping_base(tmp_path: Path) -> None:
    from odp_db.integration_service import _ConnectorError

    connection = _connection(tmp_path)
    try:
        _csv_dataset_paths(connection, "../outside/*.csv")
    except _ConnectorError:
        return
    raise AssertionError("expected the CSV glob to be rejected")
