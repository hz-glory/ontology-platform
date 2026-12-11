"""Unit tests for backup naming, manifests, and restore command wiring."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from packages.ops.backup import (
    backup_name,
    backup_storage,
    list_backups,
    restore_backup,
    run_backup,
    verify_backup,
)


def test_backup_name_is_sorted_and_unique() -> None:
    first = backup_name(datetime(2026, 11, 24, 10, 0, tzinfo=UTC))
    second = backup_name(datetime(2026, 11, 24, 11, 0, tzinfo=UTC))
    assert first.startswith("odp-20261124T100000Z-")
    assert first < second
    assert backup_name() != backup_name()


def _fake_pg_dump(command, database_url, **kwargs):
    Path(command[3]).write_bytes(b"dump")
    return SimpleNamespace(returncode=0, stderr="")


def test_backup_writes_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("packages.ops.backup.verify_database", lambda _: {"tenants": 1, "objects": 7, "published": 1})
    monkeypatch.setattr("packages.ops.backup._pg_bin", lambda _: "pg_dump")
    monkeypatch.setattr("packages.ops.backup._run_command", _fake_pg_dump)

    result = run_backup(
        "postgresql://postgres@localhost/odp_test",
        tmp_path,
        now=datetime(2026, 11, 24, 12, 0, tzinfo=UTC),
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["stats"]["objects"] == 7
    assert manifest["database"] == "redacted"
    assert len(list_backups(tmp_path)) == 1


def _fake_pg_restore(command, database_url, **kwargs):
    return SimpleNamespace(returncode=0, stderr="")


def test_restore_verifies_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dump = tmp_path / "odp-test.dump"
    dump.write_bytes(b"dump")
    monkeypatch.setattr("packages.ops.backup._pg_bin", lambda _: "pg_restore")
    monkeypatch.setattr("packages.ops.backup._run_command", _fake_pg_restore)
    monkeypatch.setattr("packages.ops.backup.verify_database", lambda _: {"tenants": 2, "objects": 9, "published": 1})

    stats = restore_backup(dump, "postgresql://postgres@localhost/odp_test")
    assert stats["objects"] == 9


def test_backup_includes_storage_archive_and_checksum(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = tmp_path / "imports"
    storage.mkdir()
    (storage / "batch.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    monkeypatch.setattr(
        "packages.ops.backup.verify_database",
        lambda _: {"tenants": 1, "objects": 7, "published": 1},
    )
    monkeypatch.setattr("packages.ops.backup._pg_bin", lambda _: "pg_dump")
    monkeypatch.setattr("packages.ops.backup._run_command", _fake_pg_dump)

    result = run_backup(
        "postgresql://postgres@localhost/odp_test",
        tmp_path / "backups",
        now=datetime(2026, 11, 24, 13, 0, tzinfo=UTC),
        storage_dir=storage,
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["dumpSha256"]
    assert manifest["storage"]["files"] == 1
    verified = verify_backup(result.manifest_path, tmp_path / "backups")
    assert verified["dumpIntegrity"] == "ok"
    assert verified["storageIntegrity"] == "ok"


def test_backup_storage_absent_is_reported(tmp_path: Path) -> None:
    result = backup_storage(tmp_path / "missing", tmp_path, "odp-test")
    assert result is not None
    assert result["files"] == 0
    assert result["path"] is None
