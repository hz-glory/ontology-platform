"""Run the D6-T4 golden agent evaluation suite against a demo project."""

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
from odp_db.agent_eval import (
    AgentEvalReport,
    DeterministicEvalGateway,
    cleanup_eval_threads,
    load_agent_eval_suite,
    run_agent_eval_suite,
)
from odp_db.agent_service import AgentService
from odp_db.models import Project, Tenant

DEFAULT_SUITE = Path("schema/examples/agent-eval.discrete-manufacturing.yaml")
DEFAULT_TENANT = "acme"
DEFAULT_PROJECT = "manufacturing-demo"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=DEFAULT_SUITE)
    parser.add_argument(
        "--database-url",
        default=None,
        help="default: $DATABASE_URL from application settings",
    )
    parser.add_argument("--tenant", default=DEFAULT_TENANT)
    parser.add_argument("--project", default=DEFAULT_PROJECT)
    parser.add_argument(
        "--keep",
        action="store_true",
        help="keep evaluation threads instead of deleting them",
    )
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


def _print_report(
    report: AgentEvalReport,
    tenant: Tenant,
    project: Project,
) -> None:
    print(f"suite: {report.suite} ({tenant.slug}/{project.slug})")
    header = f"{'case':24} {'result':7} {'status':10} {'tools':18} citations"
    print(header)
    print("-" * len(header))
    for result in report.results:
        outcome = "pass" if result.passed else "FAIL"
        tools = ",".join(result.tool_names) or "-"
        print(
            f"{result.case_id:24} {outcome:7} {result.status or '-':10} "
            f"{tools:18} {len(result.citation_keys)}"
        )
        for failure in result.failures:
            print(f"  - {failure}")
    print()
    print(f"{report.passed}/{report.total} passed, {report.failed} failed")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        suite = load_agent_eval_suite(args.suite)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"cannot load suite: {exc}") from exc

    database_url = args.database_url or get_settings().database_url
    engine = create_engine(database_url, pool_pre_ping=True)
    exit_code = 0
    try:
        with Session(engine, expire_on_commit=False) as session:
            tenant, project = _resolve_project(session, args.tenant, args.project)
            principal = Principal(
                subject="agent-eval",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.OWNER}),
                tenant_id=tenant.id,
                is_development=True,
            )
            service = AgentService(session, gateway=DeterministicEvalGateway())
            report = run_agent_eval_suite(service, project.id, principal, suite)
            try:
                if not args.keep:
                    cleanup_eval_threads(session, report.thread_ids)
                if args.json:
                    payload = report.to_dict()
                    payload["tenant"] = tenant.slug
                    payload["project"] = project.slug
                    payload["cleanedThreads"] = 0 if args.keep else len(report.thread_ids)
                    print(json.dumps(payload, ensure_ascii=False, indent=2))
                else:
                    _print_report(report, tenant, project)
            finally:
                if not report.ok:
                    exit_code = 1
    finally:
        engine.dispose()
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
