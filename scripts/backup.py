"""Create a verified PostgreSQL backup via ``make backup``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ops.backup import run_backup  # noqa: E402


def main() -> None:
    database_url = (
        os.environ.get("DATABASE_URL")
        or "postgresql+psycopg://odp:odp@localhost:5432/odp"
    )
    # psycopg accepts both URL forms with driver prefix; pg_dump does not.
    pg_url = database_url.replace("postgresql+psycopg://", "postgresql://")
    output_dir = Path(os.environ.get("ODP_BACKUP_DIR", str(ROOT / "var" / "backups")))
    storage_dir = os.environ.get("ODP_STORAGE_DIR")
    result = run_backup(pg_url, output_dir, storage_dir=storage_dir)
    print(
        json.dumps(
            {
                "dump": str(result.dump_path),
                "manifest": str(result.manifest_path),
                "objects": result.objects,
                "tenants": result.tenants,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
