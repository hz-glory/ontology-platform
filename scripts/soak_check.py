"""Run a read-only soak / capacity baseline against a demo project.

The project is resolved by tenant/project slug (never a hardcoded UUID). The
report is written under ``artifacts/`` and the exit code is non-zero when drift,
error rate or memory growth exceeds the configured gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "packages"))

from ops.soak import run_soak  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from odp_core.auth import Principal  # noqa: E402
from odp_core.enums import ActorType, Role  # noqa: E402
from odp_core.settings import get_settings  # noqa: E402
from odp_db.models import Project, Tenant  # noqa: E402

DEFAULT_ARTIFACT_DIR = REPO_ROOT / "artifacts"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None, help="default: $DATABASE_URL")
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--project", default="manufacturing-demo")
    parser.add_argument("--object-type", default="Defect")
    parser.add_argument("--iterations", type=int, default=600)
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="report path (default: artifacts/soak-<timestamp>.json)",
    )
    return parser


def _resolve_project(session: Session, tenant_slug: str, project_slug: str) -> tuple[Tenant, Project]:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        raise SystemExit(f"tenant not found: {tenant_slug}")
    project = session.scalar(
        select(Project).where(Project.tenant_id == tenant.id, Project.slug == project_slug)
    )
    if project is None:
        raise SystemExit(f"project not found: {tenant_slug}/{project_slug}")
    return tenant, project


def _print_report(payload: dict[str, Any], tenant: Tenant, project: Project) -> None:
    print(
        f"soak: {tenant.slug}/{project.slug} {payload['objectType']} "
        f"iterations={payload['iterations']} warmup={payload['warmup']}"
    )
    header = f"{'case':18} {'runs':>5} {'p50 ms':>9} {'p95 ms':>9} {'max ms':>9} {'errors':>7} rows"
    print(header)
    print("-" * len(header))
    for case in payload["cases"]:
        print(
            f"{case['name']:18} {case['runs']:5} {case['p50Ms']:9.1f} "
            f"{case['p95Ms']:9.1f} {case['maxMs']:9.1f} {case['errors']:7} {case['rows']}"
        )
    print()
    print(
        f"drift p95 early={payload['earlyP95Ms']} ms late={payload['lateP95Ms']} ms "
        f"ratio={payload['driftRatio']} (gate {payload['checks']['noDrift']})"
    )
    print(
        f"errors={payload['errors']} rate={payload['errorRate']} "
        f"(gate {payload['checks']['errorRate']})"
    )
    print(
        f"rss {payload['rssStartMb']} -> {payload['rssEndMb']} MiB "
        f"growth={payload['rssGrowthMb']} (gate {payload['checks']['memoryStable']})"
    )
    print("result:", "PASS" if payload["passed"] else "FAIL")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.iterations < 10 or args.warmup < 0:
        raise SystemExit("--iterations must be >= 10 and --warmup >= 0")

    database_url = args.database_url or get_settings().database_url
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with Session(engine, expire_on_commit=False) as session:
            tenant, project = _resolve_project(session, args.tenant, args.project)
            principal = Principal(
                subject="soak-check",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.OWNER}),
                tenant_id=tenant.id,
                is_development=True,
            )
            report = run_soak(
                session,
                project.id,
                args.object_type,
                principal,
                iterations=args.iterations,
                warmup=args.warmup,
            )
            payload = report.to_dict()
            payload["tenant"] = tenant.slug
            payload["project"] = project.slug
            target = args.json or (
                DEFAULT_ARTIFACT_DIR / f"soak-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(f"report: {target.relative_to(REPO_ROOT) if target.is_relative_to(REPO_ROOT) else target}")
            _print_report(payload, tenant, project)
            return 0 if report.passed else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
