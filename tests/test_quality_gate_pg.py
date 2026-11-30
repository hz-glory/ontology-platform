"""PostgreSQL acceptance for quality write gates and quarantine."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import Project, QualityQuarantine, Tenant
from odp_db.object_service import ObjectService, QualityQuarantined
from odp_db.ontology_service import OntologyService
from odp_db.quality_gate_service import QualityGateService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL quality gate tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _payload(status: str, key: str = "RF-1") -> dict[str, Any]:
    return {
        "refundId": key,
        "refundNumber": f"REF-{key}",
        "amount": {"amount": "10.00", "currency": "CNY"},
        "status": status,
        "reason": "damaged",
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


@pytest.fixture()
def context(request: pytest.FixtureRequest) -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("quality_quarantine"):
            pytest.skip("quality quarantine migration is not applied")

    enforcement = getattr(request, "param", "block")
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="quality-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )
    pack = load_document(PACK_PATH)
    pack["spec"]["qualityRules"] = [
        {
            "apiName": "validRefundStatus",
            "displayName": "Valid refund status",
            "objectType": "Refund",
            "property": "status",
            "kind": "enum",
            "value": "approved,rejected",
            "severity": "error",
            "enforcement": enforcement,
        }
    ]
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"qg-{tenant_id.hex[:10]}", name="Gate Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"qg-{project_id.hex[:10]}",
                name="Gate Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, 1, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )


def test_block_rule_rejects_write(context: Context) -> None:
    with _session() as session:
        from odp_db.object_service import ObjectValidationFailed

        with pytest.raises(ObjectValidationFailed) as exc:
            ObjectService(session).create_object(
                context.project_id,
                "Refund",
                _payload("pending"),
                context.principal,
                idempotency_key="qg-block",
            )
        assert any(
            issue.code == "QUALITY_RULE_FAILED" for issue in exc.value.issues
        )


@pytest.mark.parametrize("context", ["quarantine"], indirect=True)
def test_quarantine_rule_diverts_write_and_can_retry(context: Context) -> None:
    with _session() as session:
        with pytest.raises(QualityQuarantined) as exc:
            ObjectService(session).create_object(
                context.project_id,
                "Refund",
                _payload("pending"),
                context.principal,
                idempotency_key="qg-quarantine",
            )
        quarantine_id = exc.value.quarantine_id

        service = QualityGateService(session)
        items = service.list_quarantine(context.project_id, context.principal)
        assert [item["id"] for item in items] == [str(quarantine_id)]
        assert items[0]["violations"][0]["rule"] == "validRefundStatus"

    # The retry writes the same payload, so the gate would fire again; update
    # the stored payload to a valid status first, then retry.
    with _session() as session:
        row = session.scalar(
            select(QualityQuarantine).where(QualityQuarantine.id == quarantine_id)
        )
        assert row is not None
        row.data = {**row.data, "status": "approved"}
        session.commit()

    with _session() as session:
        result = QualityGateService(session).retry(
            context.project_id, quarantine_id, context.principal
        )
        assert result["object"]["data"]["status"] == "approved"
        assert result["quarantine"]["status"] == "resolved"


@pytest.mark.parametrize("context", ["quarantine"], indirect=True)
def test_discard_quarantine(context: Context) -> None:
    with _session() as session:
        with pytest.raises(QualityQuarantined) as exc:
            ObjectService(session).create_object(
                context.project_id,
                "Refund",
                _payload("pending"),
                context.principal,
                idempotency_key="qg-discard",
            )
        result = QualityGateService(session).discard(
            context.project_id,
            exc.value.quarantine_id,
            context.principal,
        )
        assert result["status"] == "discarded"
