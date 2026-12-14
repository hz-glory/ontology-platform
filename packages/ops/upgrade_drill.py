"""Repeatable upgrade/rollback drill for private deployments.

The drill runs only against an explicitly provided scratch database. It seeds a
small deterministic project, then walks the last Alembic revision down and up
twice: ``down → up`` simulates an upgrade from the previous schema, the second
``down`` simulates a rollback, and the final ``up`` returns the scratch DB to
head. Row counts are compared after every step so schema moves must not lose
data. Application-image rollback is documented separately in the runbook; this
drill covers the database half safely and without touching the source DB.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.seed import seed_demo

ROOT = Path(__file__).resolve().parents[2]
ALEMBIC_INI = ROOT / "packages" / "db" / "alembic.ini"
DRILL_TENANT_SLUG = "acme"
DRILL_PROJECT_SLUG = "retail-supply-chain"


class DrillUnsafe(ValueError):
    """Raised when the drill target is the source database or missing."""


@dataclass(frozen=True, slots=True)
class Counts:
    tenants: int
    projects: int
    objects: int
    ontology_versions: int

    def to_dict(self) -> dict[str, int]:
        return {
            "tenants": self.tenants,
            "projects": self.projects,
            "objects": self.objects,
            "ontologyVersions": self.ontology_versions,
        }


def assert_drill_url_safe(source_url: str | None, drill_url: str | None) -> str:
    """Require an explicit scratch URL that differs from the source URL."""

    if not drill_url:
        raise DrillUnsafe("ODP_DRILL_DATABASE_URL must point to a scratch database")
    if source_url and drill_url.rstrip("/") == source_url.rstrip("/"):
        raise DrillUnsafe("refusing to run the drill against the source database")
    return drill_url


def counts_equal(before: Mapping[str, int], after: Mapping[str, int]) -> bool:
    return all(after.get(key) == value for key, value in before.items())


def revision_of(url: str) -> str:
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            return str(connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one())
    finally:
        engine.dispose()


def snapshot_counts(url: str) -> Counts:
    engine = create_engine(url)
    try:
        with Session(engine) as session:
            objects = session.scalar(select(func.count()).select_from(ObjectRecord)) or 0
            projects = session.scalar(select(func.count()).select_from(Project)) or 0
            tenants = session.scalar(select(func.count()).select_from(Tenant)) or 0
            versions = session.scalar(
                text("SELECT count(*) FROM ontology_versions")
            ) or 0
            return Counts(
                tenants=int(tenants),
                projects=int(projects),
                objects=int(objects),
                ontology_versions=int(versions),
            )
    finally:
        engine.dispose()


def migrate(url: str, direction: str, target: str) -> float:
    """Run one Alembic step and return elapsed seconds."""

    env = {**os.environ, "DATABASE_URL": url}
    command = ["uv", "run", "alembic", "-c", str(ALEMBIC_INI), direction, target]
    started = time.monotonic()
    result = subprocess.run(  # noqa: S603 - fixed local command, no shell
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    elapsed = time.monotonic() - started
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic {direction} {target} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return elapsed


def seed_scratch(url: str) -> None:
    """Seed one deterministic demo project if the scratch DB has no tenants."""

    engine = create_engine(url)
    try:
        with Session(engine, expire_on_commit=False) as session:
            if session.scalar(select(func.count()).select_from(Tenant)):
                return
            seed_demo(session)
            row = session.execute(
                select(Project.id, Tenant.id)
                .join(Tenant, Tenant.id == Project.tenant_id)
                .where(
                    Tenant.slug == DRILL_TENANT_SLUG,
                    Project.slug == DRILL_PROJECT_SLUG,
                )
            ).one_or_none()
            if row is None:
                raise RuntimeError("upgrade drill seed did not create the demo project")
            project_id, tenant_id = row
            principal = Principal(
                subject="upgrade-drill",
                actor_type=ActorType.DEVELOPMENT,
                roles=frozenset({Role.OWNER}),
                tenant_id=tenant_id,
                is_development=True,
            )
            ObjectService(session).create_object(
                project_id,
                "Refund",
                {
                    "refundId": "RF-DRILL-1",
                    "refundNumber": "REF-DRILL-1",
                    "amount": {"amount": "1.00", "currency": "CNY"},
                    "status": "pending",
                    "reason": "upgrade drill",
                    "requestedAt": "2026-12-14T10:00:00Z",
                    "orderId": "O-DRILL-1",
                },
                principal,
                idempotency_key="upgrade-drill-seed",
            )
            session.commit()
    finally:
        engine.dispose()


def build_report(
    *,
    drill_url: str,
    revision: str,
    previous: str,
    baseline: Counts,
    after_upgrade: Counts,
    after_rollback: Counts,
    after_second_rollback: Counts,
    after_reapply: Counts,
    upgrade_seconds: float,
    rollback_seconds: float,
    reapply_seconds: float,
) -> dict[str, Any]:
    checks = {
        "upgradePreservesData": counts_equal(baseline.to_dict(), after_upgrade.to_dict()),
        "rollbackPreservesData": counts_equal(baseline.to_dict(), after_rollback.to_dict()),
        "reapplyPreservesData": counts_equal(after_upgrade.to_dict(), after_second_rollback.to_dict()),
        "finalPreservesData": counts_equal(after_second_rollback.to_dict(), after_reapply.to_dict()),
        "revisionRestored": revision_of(drill_url) == revision,
        "stepsCompleted": upgrade_seconds >= 0 and rollback_seconds >= 0 and reapply_seconds >= 0,
    }
    return {
        "status": "ok" if all(checks.values()) else "failed",
        "database": drill_url.rsplit("/", 1)[-1],
        "revision": revision,
        "previousRevision": previous,
        "baseline": baseline.to_dict(),
        "afterUpgrade": after_upgrade.to_dict(),
        "afterRollback": after_rollback.to_dict(),
        "afterSecondRollback": after_second_rollback.to_dict(),
        "afterReapply": after_reapply.to_dict(),
        "upgradeSeconds": round(upgrade_seconds, 3),
        "rollbackSeconds": round(rollback_seconds, 3),
        "reapplySeconds": round(reapply_seconds, 3),
        "checks": checks,
        "createdAt": time.time(),
    }


def run_upgrade_drill(
    drill_url: str,
    *,
    source_url: str | None = None,
    seed: bool = True,
) -> dict[str, Any]:
    """Run the down/up/rollback/reapply cycle and return a JSON-ready report."""

    assert_drill_url_safe(source_url, drill_url)
    migrate(drill_url, "upgrade", "head")
    revision = revision_of(drill_url)
    if seed:
        seed_scratch(drill_url)
    baseline = snapshot_counts(drill_url)

    rollback_seconds = migrate(drill_url, "downgrade", "-1")
    previous = revision_of(drill_url)
    after_rollback = snapshot_counts(drill_url)

    upgrade_seconds = migrate(drill_url, "upgrade", "head")
    after_upgrade = snapshot_counts(drill_url)

    # Exercise the rollback path once more, then return the scratch DB to head.
    rollback_seconds += migrate(drill_url, "downgrade", "-1")
    after_second_rollback = snapshot_counts(drill_url)
    reapply_seconds = migrate(drill_url, "upgrade", "head")
    after_reapply = snapshot_counts(drill_url)

    return build_report(
        drill_url=drill_url,
        revision=revision,
        previous=previous,
        baseline=baseline,
        after_upgrade=after_upgrade,
        after_rollback=after_rollback,
        after_second_rollback=after_second_rollback,
        after_reapply=after_reapply,
        upgrade_seconds=upgrade_seconds,
        rollback_seconds=rollback_seconds,
        reapply_seconds=reapply_seconds,
    )
