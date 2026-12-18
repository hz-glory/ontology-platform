"""Run the schema-only vs ontology-grounded evaluation on a demo project.

Project is resolved by slug (acme / manufacturing-demo), never by UUID. The
report is written under artifacts/ and the exit code is non-zero when the
grounded setup regresses against the baseline.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from odp_core.auth import Principal  # noqa: E402
from odp_core.enums import ActorType, Role  # noqa: E402
from odp_core.settings import get_settings  # noqa: E402
from odp_db.models import Project, Tenant  # noqa: E402
from odp_db.ontology_eval_service import (  # noqa: E402
    OntologyEvalService,
    load_suite,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None, help="default: $DATABASE_URL")
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--project", default="manufacturing-demo")
    parser.add_argument("--suite", type=Path, default=None)
    parser.add_argument("--json", type=Path, default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cases = load_suite(args.suite) if args.suite else load_suite()
    engine = create_engine(args.database_url or get_settings().database_url, pool_pre_ping=True)
    try:
        with Session(engine, expire_on_commit=False) as session:
            tenant = session.scalar(select(Tenant).where(Tenant.slug == args.tenant))
            if tenant is None:
                raise SystemExit(f"tenant not found: {args.tenant}")
            project = session.scalar(
                select(Project).where(Project.tenant_id == tenant.id, Project.slug == args.project)
            )
            if project is None:
                raise SystemExit(f"project not found: {args.tenant}/{args.project}")
            principal = Principal(
                subject="ontology-eval",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.OWNER}),
                tenant_id=tenant.id,
                is_development=True,
            )
            report = OntologyEvalService(session).run(project.id, principal, cases=cases)
            target = args.json or ROOT / "artifacts" / f"ontology-eval-{datetime.now(UTC):%Y%m%dT%H%M%SZ}.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"report: {target.relative_to(ROOT) if target.is_relative_to(ROOT) else target}")
            print(
                f"baseline={report['baselineScore']} grounded={report['groundedScore']} "
                f"delta={report['delta']:+}  improved={len(report['improved'])} "
                f"regressed={len(report['regressed'])}"
            )
            print("result:", "PASS" if report["passed"] else "REGRESSION")
            return 0 if report["passed"] else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
