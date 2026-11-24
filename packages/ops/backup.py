"""Backup, restore, and restore verification helpers for ODP Core."""

from __future__ import annotations

import json
import os
import subprocess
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


def run_backup(
    database_url: str,
    output_dir: Path | str = DEFAULT_BACKUP_DIR,
    *,
    now: datetime | None = None,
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
