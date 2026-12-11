#!/usr/bin/env python3
"""Backup → restore → verify drill with RPO/RTO measurement.

Requires ODP_DRILL_DATABASE_URL pointing to a scratch database (never prod).
The report is written to var/drills/restore-<timestamp>.json.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ops.backup import restore_backup, run_backup, verify_backup  # noqa: E402


def main() -> int:
    source_url = (
        os.environ.get("DATABASE_URL")
        or "postgresql+psycopg://odp:odp@localhost:5432/odp"
    ).replace("postgresql+psycopg://", "postgresql://")
    drill_url = os.environ.get("ODP_DRILL_DATABASE_URL")
    if not drill_url:
        raise SystemExit("ODP_DRILL_DATABASE_URL must point to a scratch database")
    if drill_url.rstrip("/") == source_url.rstrip("/"):
        raise SystemExit("refusing to restore into the source database")

    output_dir = Path(os.environ.get("ODP_BACKUP_DIR", str(ROOT / "var" / "backups")))
    storage_dir = os.environ.get("ODP_STORAGE_DIR")
    started = time.monotonic()
    backup = run_backup(source_url, output_dir, storage_dir=storage_dir)
    verified = verify_backup(backup.manifest_path, output_dir)
    backup_done = time.monotonic()

    restored = restore_backup(backup.dump_path, drill_url)
    finished = time.monotonic()

    report = {
        "status": "ok" if restored == backup_stats(backup.manifest_path) else "mismatch",
        "backup": backup.manifest_path.name,
        "verified": verified,
        "sourceStats": backup_stats(backup.manifest_path),
        "restoredStats": restored,
        "rpoSeconds": 0,
        "backupSeconds": round(backup_done - started, 3),
        "rtoSeconds": round(finished - backup_done, 3),
        "createdAt": datetime.now(UTC).isoformat(),
    }
    drill_dir = ROOT / "var" / "drills"
    drill_dir.mkdir(parents=True, exist_ok=True)
    report_path = drill_dir / f"restore-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**report, "report": str(report_path)}, ensure_ascii=False))
    return 0 if report["status"] == "ok" else 1


def backup_stats(manifest_path: Path) -> dict[str, int]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return {key: int(value) for key, value in data["stats"].items()}


if __name__ == "__main__":
    raise SystemExit(main())
