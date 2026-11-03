"""Create the manufacturing demo project and import all generated sources."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from odp_db.demo_mapping import DEFAULT_MAPPING_FILE
from odp_db.demo_seed import (
    DEFAULT_DATA_DIR,
    DEFAULT_PROJECT_NAME,
    DEFAULT_PROJECT_SLUG,
    DEFAULT_TENANT_NAME,
    DEFAULT_TENANT_SLUG,
    DemoSeedError,
    seed_manufacturing_demo,
)
from odp_db.session import SessionLocal


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING_FILE)
    parser.add_argument("--tenant", default=DEFAULT_TENANT_SLUG)
    parser.add_argument("--tenant-name", default=DEFAULT_TENANT_NAME)
    parser.add_argument("--project", default=DEFAULT_PROJECT_SLUG)
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument(
        "--max-rows",
        type=int,
        default=None,
        help="limit rows per mapping (default: sync the complete generated sources)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="re-profile datasets and re-sync mappings whose last run succeeded",
    )
    parser.add_argument(
        "--refresh-ontology",
        action="store_true",
        help="replace the draft with the current built-in template and publish it",
    )
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    try:
        with SessionLocal() as session:
            result = seed_manufacturing_demo(
                session,
                data_dir=args.data_dir,
                mapping_file=args.mapping,
                tenant_slug=args.tenant,
                tenant_name=args.tenant_name,
                project_slug=args.project,
                project_name=args.project_name,
                max_rows=args.max_rows,
                refresh=args.refresh,
                refresh_ontology=args.refresh_ontology,
            )
    except DemoSeedError as exc:
        raise SystemExit(f"demo seed failed: {exc}") from exc

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return
    status = "created" if result.created_ontology else "already published"
    print(
        f"tenant={result.tenant_slug} project={result.project_slug} "
        f"ontology=v{result.ontology_version} ({status})"
    )
    print(
        f"connections={result.connections} datasets={result.datasets} "
        f"mappings={result.mappings} objects={result.objects} links={result.links} "
        f"synced={result.synced} skipped={result.skipped_syncs}"
    )
    print("trace: " + " -> ".join(result.trace.values()))


if __name__ == "__main__":
    main()
