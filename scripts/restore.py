"""Restore a backup and run smoke verification via ``make restore``."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ops.backup import restore_backup  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("usage: python scripts/restore.py <backup.dump>")
    database_url = (
        os.environ.get("DATABASE_URL")
        or "postgresql+psycopg://odp:odp@localhost:5432/odp"
    ).replace("postgresql+psycopg://", "postgresql://")
    stats = restore_backup(Path(sys.argv[1]), database_url)
    print(json.dumps({"status": "ok", "stats": stats}, ensure_ascii=False))


if __name__ == "__main__":
    main()
