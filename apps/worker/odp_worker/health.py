"""Worker container health probe."""

from __future__ import annotations

import sys

from odp_db.session import check_database


def main() -> int:
    try:
        check_database()
    except Exception as exc:
        print(f"worker unhealthy: {exc}", file=sys.stderr)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
