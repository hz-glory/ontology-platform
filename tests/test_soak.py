"""Unit and PostgreSQL tests for the soak / capacity baseline helper."""

from __future__ import annotations

import math
import os
import sys
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

import pytest  # noqa: E402
from ops.soak import (
    SoakCase,
    default_cases,
    drift_ratio,
    percentile,
    rss_mb,
    run_soak,
    window,
)
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.object_service import AggregateMetric
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    if DATABASE_URL is None:
        pytest.skip("set ODP_TEST_DATABASE_URL to run soak PostgreSQL tests")
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="soak-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    from odp_db.models import Project, Tenant

    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"soak-{tenant_id.hex[:12]}", name="Soak Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"soak-{project_id.hex[:12]}",
                name="Soak Project",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(
                text("DELETE FROM job_queue WHERE payload->>'projectId' = :pid"),
                {"pid": str(project_id)},
            )
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


def test_soak_helpers() -> None:
    assert percentile(list(range(1, 21)), 0.95) == 19
    assert window(list(range(100)), 0.0, 0.1) == list(range(10))
    assert window(list(range(100)), 0.9, 1.0) == list(range(90, 100))
    assert drift_ratio(10.0, 12.0) == pytest.approx(1.2)
    assert drift_ratio(0.0, 0.0) == 1.0
    assert drift_ratio(0.0, 5.0) == math.inf
    assert rss_mb() > 0
    with pytest.raises(ValueError):
        percentile([], 0.5)
    with pytest.raises(ValueError):
        window([1.0], 0.5, 0.5)


def test_default_cases_cover_read_mix(context: Context) -> None:
    cases = default_cases(context.project_id, "Refund", context.principal)
    assert [case.name for case in cases] == [
        "list-first-page",
        "keyword-search",
        "count-aggregate",
    ]


def test_run_soak_returns_report_without_degradation(context: Context) -> None:
    cases = (
        SoakCase("list", "list 10 rows", lambda service: len(
            service.list_objects(context.project_id, "Refund", context.principal, limit=10).items
        )),
        SoakCase("count", "count", lambda service: len(
            service.aggregate_objects(
                context.project_id,
                "Refund",
                context.principal,
                metrics=(AggregateMetric("count"),),
            ).rows
        )),
    )
    with _session() as session:
        report = run_soak(
            session,
            context.project_id,
            "Refund",
            context.principal,
            iterations=12,
            warmup=2,
            cases=cases,
        )
    payload = report.to_dict()
    assert report.iterations == 12 and report.warmup == 2
    assert [case.name for case in report.cases] == ["list", "count"]
    assert all(case.runs == 6 for case in report.cases)
    assert report.errors == 0 and report.error_rate == 0.0
    assert payload["passed"] is True
    assert report.rss_growth_mb >= 0
    assert report.drift_ratio >= 1.0 or math.isfinite(report.drift_ratio)
