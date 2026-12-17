"""PostgreSQL acceptance for sandboxed named functions (R2-1)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.restricted_python import source_version
from odp_db.function_service import FunctionCallFailed, FunctionService
from odp_db.models import AuditEvent, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL function tests",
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


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="function-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"fn-{tenant_id.hex[:10]}", name="Function Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"fn-{project_id.hex[:10]}",
                name="Function Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        pack = copy.deepcopy(installed.draft.schema_json)
        pack["spec"]["functions"] = [
            {
                "apiName": "doubleValue",
                "displayName": "翻倍",
                "language": "cel",
                "parameters": [
                    {
                        "name": "amount",
                        "displayName": "金额",
                        "dataType": {"type": "double"},
                    }
                ],
                "expression": "amount * 2",
            },
            {
                "apiName": "restrictedScore",
                "displayName": "Restricted score",
                "language": "python-restricted",
                "parameters": [
                    {"name": "weight", "displayName": "Weight", "dataType": {"type": "integer"}},
                    {"name": "count", "displayName": "Count", "dataType": {"type": "integer"}},
                ],
                "expression": "min(weight * 20 + count, 100)",
            },
        ]
        draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
        service.publish(project_id, draft.revision, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_restricted_python_function_is_published_and_audited(context: Context) -> None:
    with _session() as session:
        service = FunctionService(session)
        contract = service.get_function(context.project_id, "restrictedScore", context.principal)
        assert contract.language == "python-restricted"
        result = service.call(
            context.project_id,
            "restrictedScore",
            {"weight": 4, "count": 30},
            context.principal,
        )
        assert result["value"] == 100
        event = session.execute(
            text(
                "SELECT metadata FROM audit_events "
                "WHERE event_type = 'function.called' AND resource_id = 'restrictedScore' "
                "ORDER BY created_at DESC LIMIT 1"
            )
        ).scalar_one()
        assert event["language"] == "python-restricted"
        assert event["runtimeVersion"] == source_version(contract.expression)


def test_list_and_call_function(context: Context) -> None:
    with _session() as session:
        service = FunctionService(session)
        contracts = service.list_functions(context.project_id, context.principal)
        assert [item.api_name for item in contracts] == ["doubleValue", "restrictedScore"]

        result = service.call(
            context.project_id,
            "doubleValue",
            {"amount": 21},
            context.principal,
        )
        assert result["value"] == 42
        assert result["version"] == 1

        with pytest.raises(FunctionCallFailed):
            service.call(context.project_id, "doubleValue", {}, context.principal)

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type == "function.called",
            )
        )
        assert audit is not None


def test_function_aggregate_reduces_per_object_values(context: Context) -> None:
    with _session() as session:
        service = ObjectService(session)
        for primary_key, days in (("S-1", 14), ("S-2", 28)):
            service.create_object(
                context.project_id,
                "Supplier",
                {
                    "supplierId": primary_key,
                    "name": f"Supplier {primary_key}",
                    "status": "active",
                    "riskTier": "low",
                    "leadTimeDays": days,
                },
                context.principal,
                idempotency_key=f"fn-agg-{primary_key}",
            )

    with _session() as session:
        result = FunctionService(session).aggregate(
            context.project_id,
            "doubleValue",
            {"amount": "leadTimeDays"},
            context.principal,
            object_type="Supplier",
            reducer="sum",
        )
        assert result["samples"] == 2
        assert result["value"] == 84
