"""PostgreSQL acceptance for project overlay apply (R4-6)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.overlay_service import OverlayService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL overlay tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None
OVERLAY = Path(__file__).resolve().parents[1] / "schema/examples/acme-retail.overlay.yaml"


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="overlay-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"overlay-{tenant_id.hex[:10]}", name="Overlay Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"overlay-{project_id.hex[:10]}",
                name="Overlay Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_overlay_plan_and_apply_to_draft(context: Context) -> None:
    overlay = load_document(OVERLAY)
    assert isinstance(overlay, dict)
    with _session() as session:
        service = OverlayService(session)
        plan = service.plan(context.project_id, overlay, context.principal)
        assert plan["count"] >= 1
        result = service.apply(context.project_id, overlay, context.principal)
        assert result["status"] == "draft_updated"

        draft = OntologyService(session).get_draft(context.project_id, context.principal)
        order = next(
            item for item in draft.schema_json["spec"]["objectTypes"] if item["apiName"] == "Order"
        )
        assert any(item["apiName"] == "riskScore" for item in order["properties"])
