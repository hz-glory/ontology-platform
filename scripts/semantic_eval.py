"""Run the golden retrieval suite (pure vector vs hybrid + concepts).

The project is resolved by tenant/project slug, never by a hardcoded UUID.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.settings import get_settings
from odp_db.models import Project, Tenant
from odp_db.semantic_eval import (
    DEFAULT_SUITE_PATH,
    load_semantic_eval_suite,
    run_semantic_eval,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE_PATH)
    parser.add_argument("--database-url", default=None, help="default: $DATABASE_URL")
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--project", default="manufacturing-demo")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    return parser


def _resolve_project(
    session: Session,
    tenant_slug: str,
    project_slug: str,
) -> tuple[Tenant, Project]:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        raise SystemExit(f"tenant not found: {tenant_slug}")
    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.slug == project_slug,
        )
    )
    if project is None:
        raise SystemExit(f"project not found: {tenant_slug}/{project_slug}")
    return tenant, project


def _print_report(report: object, tenant: Tenant, project: Project) -> None:
    payload = report.to_dict()  # type: ignore[attr-defined]
    print(f"suite: {payload['suite']} ({tenant.slug}/{project.slug}) limit={payload['limit']}")
    header = f"{'case':20} {'query':18} {'vector':8} {'hybrid':8} concepts"
    print(header)
    print("-" * len(header))
    vector_cases = {item["id"]: item for item in payload["modes"]["vector"]["cases"]}
    for item in payload["modes"]["hybrid"]["cases"]:
        baseline = vector_cases.get(item["id"], {})
        print(
            f"{item['id']:20} {item['query'][:18]:18} "
            f"{baseline.get('recall', 0.0):<8} {item['recall']:<8} "
            f"{','.join(item['matchedConcepts']) or '-'}"
        )
    print()
    for name, mode in payload["modes"].items():
        print(
            f"{name:7} recall@{payload['limit']}={mode['recallAtK']:.3f} "
            f"hitRate={mode['hitRate']:.3f} mrr={mode['mrr']:.3f}"
        )
    print(f"recall delta (hybrid - vector)={payload['recallDelta']:+.3f}")
    print("result:", "PASS" if payload["passed"] else "REGRESSION")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        suite = load_semantic_eval_suite(args.suite)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot load suite: {exc}") from exc
    if args.limit < 1 or args.limit > 100:
        raise SystemExit("--limit must be between 1 and 100")

    database_url = args.database_url or get_settings().database_url
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with Session(engine, expire_on_commit=False) as session:
            tenant, project = _resolve_project(session, args.tenant, args.project)
            principal = Principal(
                subject="semantic-eval",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.OWNER}),
                tenant_id=tenant.id,
                is_development=True,
            )
            report = run_semantic_eval(
                session, project.id, suite, principal, limit=args.limit
            )
            if args.json:
                payload = report.to_dict()
                payload["tenant"] = tenant.slug
                payload["project"] = project.slug
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                _print_report(report, tenant, project)
            return 0 if report.passed else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
