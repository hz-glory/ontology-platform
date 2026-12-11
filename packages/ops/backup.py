"""Backup, restore, and restore verification helpers for ODP Core."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tarfile
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from psycopg import connect

DEFAULT_BACKUP_DIR = Path("var/backups")


@dataclass(frozen=True, slots=True)
class BackupResult:
    dump_path: Path
    manifest_path: Path
    objects: int
    tenants: int


def backup_name(now: datetime | None = None) -> str:
    moment = now or datetime.now(UTC)
    return f"odp-{moment.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"


def _pg_bin(name: str) -> str:
    configured = os.environ.get("ODP_PG_BIN")
    if configured:
        candidate = Path(configured) / name
        if candidate.exists():
            return str(candidate)
    from shutil import which

    found = which(name)
    if found:
        return found
    raise RuntimeError(f"PostgreSQL tool {name} not found; set ODP_PG_BIN")


def _pg_env(database_url: str) -> dict[str, str]:
    env = os.environ.copy()
    # psycopg connection strings may carry passwords via env; pass through.
    env.setdefault("PGCONNECT_TIMEOUT", "10")
    return env


def _run_command(command: list[str], database_url: str):
    return subprocess.run(
        command,
        env=_pg_env(database_url),
        capture_output=True,
        text=True,
    )


def verify_database(database_url: str) -> dict[str, int]:
    """Run read-only smoke checks; raises when the database is unusable."""

    with connect(database_url, autocommit=True) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM tenants")
        row = cursor.fetchone()
        assert row is not None
        tenants = int(row[0])
        cursor.execute("SELECT count(*) FROM objects")
        row = cursor.fetchone()
        assert row is not None
        objects = int(row[0])
        cursor.execute("SELECT count(*) FROM ontology_versions WHERE status = 'published'")
        row = cursor.fetchone()
        assert row is not None
        published = int(row[0])
    return {"tenants": tenants, "objects": objects, "published": published}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def backup_storage(
    storage_dir: Path | str | None,
    output_dir: Path | str,
    name: str,
) -> dict[str, Any] | None:
    """Archive the import/object-storage directory alongside the DB dump."""

    if storage_dir is None:
        return None
    source = Path(storage_dir)
    target_dir = Path(output_dir)
    if not source.exists():
        return {"path": None, "files": 0, "bytes": 0, "reason": "storage directory absent"}
    archive = target_dir / f"{name}-storage.tar.gz"
    files = [path for path in source.rglob("*") if path.is_file()]
    with tarfile.open(archive, "w:gz") as bundle:
        for path in files:
            bundle.add(path, arcname=str(path.relative_to(source)))
    return {
        "path": archive.name,
        "files": len(files),
        "bytes": archive.stat().st_size,
        "sha256": _sha256(archive),
    }


def verify_backup(
    manifest_path: Path | str, output_dir: Path | str = DEFAULT_BACKUP_DIR
) -> dict[str, Any]:
    """Verify that a backup manifest's artifacts still exist and match hashes."""

    manifest_file = Path(manifest_path)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    target_dir = Path(output_dir)
    dump = target_dir / str(manifest["dump"])
    if not dump.is_file():
        raise FileNotFoundError(dump)
    result: dict[str, Any] = {
        "name": manifest.get("name"),
        "dump": dump.name,
        "bytes": dump.stat().st_size,
        "dumpIntegrity": "unverified",
        "storageIntegrity": "not-applicable",
    }
    expected = manifest.get("dumpSha256")
    if expected:
        actual = _sha256(dump)
        result["dumpIntegrity"] = "ok" if actual == expected else "mismatch"
        if actual != expected:
            raise RuntimeError("backup dump checksum mismatch")
    storage = manifest.get("storage")
    if isinstance(storage, dict) and storage.get("path"):
        archive = target_dir / str(storage["path"])
        if not archive.is_file() or _sha256(archive) != storage.get("sha256"):
            result["storageIntegrity"] = "mismatch"
            raise RuntimeError("storage backup checksum mismatch")
        result["storageIntegrity"] = "ok"
    return result


def run_backup(
    database_url: str,
    output_dir: Path | str = DEFAULT_BACKUP_DIR,
    *,
    now: datetime | None = None,
    storage_dir: Path | str | None = None,
) -> BackupResult:
    """Create a custom-format pg_dump plus a small JSON manifest."""

    target_dir = Path(output_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    name = backup_name(now)
    dump_path = target_dir / f"{name}.dump"
    manifest_path = target_dir / f"{name}.json"
    stats = verify_database(database_url)

    completed = _run_command(
        [_pg_bin("pg_dump"), "-Fc", "--file", str(dump_path), database_url],
        database_url,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"pg_dump failed: {completed.stderr.strip()}")

    manifest = {
        "name": name,
        "createdAt": (now or datetime.now(UTC)).isoformat(),
        "dump": dump_path.name,
        "bytes": dump_path.stat().st_size,
        "dumpSha256": _sha256(dump_path),
        "storage": backup_storage(storage_dir, target_dir, name),
        "database": "redacted",
        "stats": stats,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return BackupResult(
        dump_path=dump_path,
        manifest_path=manifest_path,
        objects=stats["objects"],
        tenants=stats["tenants"],
    )


def list_backups(output_dir: Path | str = DEFAULT_BACKUP_DIR) -> list[dict[str, Any]]:
    target_dir = Path(output_dir)
    if not target_dir.exists():
        return []
    items = []
    for path in sorted(target_dir.glob("*.json")):
        try:
            items.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return items


def restore_backup(dump_path: Path | str, database_url: str) -> dict[str, int]:
    """Restore a custom-format dump and verify it with smoke queries."""

    source = Path(dump_path)
    if not source.is_file():
        raise FileNotFoundError(source)
    completed = _run_command(
        [
            _pg_bin("pg_restore"),
            "--clean",
            "--if-exists",
            "--no-owner",
            "--dbname",
            database_url,
            str(source),
        ],
        database_url,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"pg_restore failed: {completed.stderr.strip()}")
    return verify_database(database_url)
