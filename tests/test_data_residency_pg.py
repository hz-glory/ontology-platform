"""PostgreSQL tests for data residency configuration and export guardrails."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.data_residency_service import (
    DataResidencyError,
    DataResidencyService,
    DataResidencyViolation,
)
from odp_db.export_service import ExportService
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL to run data residency PG tests"
)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="residency-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"residency-{tenant_id.hex[:12]}", name="Residency Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug="demo",
                name="Demo",
            )
        )
        session.commit()
    with _session() as session:
        service = OntologyService(session)
        install = service.import_pack(project_id, load_document(PACK_PATH), None, principal)
        service.publish(project_id, install.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("DELETE FROM export_jobs WHERE tenant_id = :tid"), {"tid": tenant_id})
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tid"), {"tid": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :tid"), {"tid": tenant_id})


def test_residency_config_and_export_guard(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "odp_db.data_residency_service.get_settings",
        lambda: SimpleNamespace(data_region="eu-central"),
    )
    with _session() as session:
        service = DataResidencyService(session)
        assert service.report(context.tenant_id, context.principal)["compliant"] is True
        with pytest.raises(DataResidencyError):
            service.configure(
                context.tenant_id,
                data_region="Bad Region!",
                override=False,
                principal=context.principal,
            )
        report = service.configure(
            context.tenant_id,
            data_region="CN-Hangzhou",
            override=False,
            principal=context.principal,
        )
        assert report["tenantRegion"] == "cn-hangzhou"
        assert report["compliant"] is False

        with pytest.raises(DataResidencyViolation):
            ExportService(session).create_project_export(context.project_id, context.principal)

        report = service.configure(
            context.tenant_id,
            data_region="cn-hangzhou",
            override=True,
            principal=context.principal,
        )
        assert report["compliant"] is True
        ExportService(session).create_project_export(context.project_id, context.principal)
