#!/usr/bin/env python3
"""Migration upgrade/rollback drill into a scratch database.

Requires ODP_DRILL_DATABASE_URL pointing to a disposable database; the source
database is never modified. The report is written to var/drills/upgrade-<ts>.json.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from ops.upgrade_drill import run_upgrade_drill  # noqa: E402


def main() -> int:
    source_url = (
        os.environ.get("DATABASE_URL")
        or "postgresql+psycopg://odp:odp@localhost:5432/odp"
    )
    drill_url = os.environ.get("ODP_DRILL_DATABASE_URL")
    report = run_upgrade_drill(drill_url, source_url=source_url)
    report["createdAt"] = datetime.now(UTC).isoformat()

    drill_dir = ROOT / "var" / "drills"
    drill_dir.mkdir(parents=True, exist_ok=True)
    report_path = drill_dir / f"upgrade-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**report, "report": str(report_path)}, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
