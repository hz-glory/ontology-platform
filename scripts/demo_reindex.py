"""Rebuild the demo semantic indexes only (no truncate, no reseeding).

Used by the Docker Compose ``demo`` profile: the one-shot ``demo-seed``
service runs the retail and manufacturing seeds and then calls this script to
restore the per-type vector indexes the live demo and ``make agent-eval``
rely on. It also works standalone after changing embedding settings.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

# Import the demo reset helpers from scripts/ (not a package on sys.path).
_SPEC = importlib.util.spec_from_file_location(
    "demo_reset", Path(__file__).resolve().parent / "demo_reset.py"
)
assert _SPEC is not None and _SPEC.loader is not None
_reset = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _reset
_SPEC.loader.exec_module(_reset)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=None,
        help="override DATABASE_URL (default: settings.database_url)",
    )
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args(argv)

    from odp_core.settings import get_settings

    database_url = args.database_url or get_settings().database_url
    reports = _reset.rebuild_semantic_indexes(database_url)
    if args.json:
        print(json.dumps(reports, ensure_ascii=False, indent=2))
        return
    for object_type, report in reports.items():
        print(f"{object_type}: indexed {report['indexed']} in {report['seconds']}s")


if __name__ == "__main__":
    main()
