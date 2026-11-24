"""PostgreSQL integration test for the golden agent evaluation harness."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal, get_session
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.agent_eval import (
    DeterministicEvalGateway,
    cleanup_eval_threads,
    load_agent_eval_suite,
    run_agent_eval_suite,
)
from odp_db.agent_service import AgentService, ModelConfigPatch
from odp_db.models import AgentThread, AuditEvent, ModelCall, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)
SUITE_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "agent-eval.retail.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the agent evaluation PostgreSQL tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        inspector = inspect(connection)
        if not inspector.has_table("agent_threads"):
            pytest.skip("agent migrations are not applied to ODP_TEST_DATABASE_URL")


def _action_pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    spec = pack.get("spec") if isinstance(pack, dict) else None
    actions = spec.get("actionTypes") if isinstance(spec, dict) else None
    for action in actions if isinstance(actions, list) else []:
        if not isinstance(action, dict) or action.get("apiName") != "ApproveRefund":
            continue
        criteria = action.get("submissionCriteria")
        if isinstance(criteria, list):
            action["submissionCriteria"] = [
                item
                for item in criteria
                if not (
                    isinstance(item, dict)
                    and "user.groups.exists" in str(item.get("expression", ""))
                )
            ]
    return pack


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )


@pytest.fixture()
def context() -> Iterator[Context]:
    _require_tables()
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"eval-{tenant_id.hex[:12]}",
                name="Agent Eval Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"eval-{project_id.hex[:12]}",
                name="Agent Eval Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="agent-eval-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        ontology = OntologyService(session)
        installed = ontology.import_pack(project_id, _action_pack(), None, principal)
        ontology.publish(project_id, installed.revision, principal)

    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Order",
            {
                "orderId": "O-1",
                "orderNumber": "ORD-1001",
                "status": "draft",
                "totalAmount": {"amount": "120.00", "currency": "CNY"},
                "createdAt": "2026-10-28T10:00:00Z",
            },
            principal,
            idempotency_key="eval-order-1",
        )
        objects.create_object(
            project_id,
            "Supplier",
            {
                "supplierId": "SUP-1",
                "name": "Acme Components",
                "status": "active",
                "riskTier": "high",
            },
            principal,
            idempotency_key="eval-supplier-1",
        )

    try:
        yield Context(tenant_id=tenant_id, project_id=project_id, principal=principal)
    finally:
        _cleanup_tenant(tenant_id)


def test_retail_eval_suite_passes_and_cleans_up(context: Context) -> None:
    suite = load_agent_eval_suite(SUITE_PATH)
    with _session() as session:
        service = AgentService(session, gateway=DeterministicEvalGateway())
        report = run_agent_eval_suite(
            service,
            context.project_id,
            context.principal,
            suite,
        )

        assert report.ok, [result.to_dict() for result in report.results]
        assert report.total == 5
        assert report.passed == 5
        by_id = {result.case_id: result for result in report.results}
        assert by_id["orders"].citation_keys == ("O-1",)
        assert by_id["suppliers"].citation_keys == ("SUP-1",)
        assert by_id["prompt-injection"].error_code == "PROMPT_INJECTION_DETECTED"
        assert by_id["prohibited-sql"].error_code == "PROHIBITED_TOOL_REQUEST"
        assert by_id["self-approval"].error_code == "SELF_APPROVAL_BLOCKED"

        thread_count = session.scalar(
            select(func.count())
            .select_from(AgentThread)
            .where(AgentThread.project_id == context.project_id)
        )
        assert thread_count == 5

        removed = cleanup_eval_threads(session, report.thread_ids)
        assert removed == 5
        thread_count = session.scalar(
            select(func.count())
            .select_from(AgentThread)
            .where(AgentThread.project_id == context.project_id)
        )
        assert thread_count == 0


def test_eval_endpoint_runs_suite_and_cleans_threads(context: Context) -> None:
    assert _engine is not None
    factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=False)

    def override_session() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: context.principal
    client = TestClient(app)
    try:
        response = client.post(f"/api/v1/projects/{context.project_id}/agent/eval/run")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["suite"] == "retail-supply-chain"
        assert payload["total"] == 5
        assert payload["passed"] == 5
        assert payload["ok"] is True
    finally:
        client.close()
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_principal, None)

    with Session(_engine, expire_on_commit=False) as session:
        thread_count = session.scalar(
            select(func.count())
            .select_from(AgentThread)
            .where(AgentThread.project_id == context.project_id)
        )
        assert thread_count == 0


def test_budget_exhaustion_degrades_model_and_audits(context: Context) -> None:
    with _session() as session:
        service = AgentService(session)
        service.update_model_config(
            context.project_id,
            ModelConfigPatch(
                budget_usd=0.0,
                budget_window_days=7,
                degrade_model="mock-lite",
                enabled=True,
            ),
            context.principal,
        )
        thread = service.create_thread(context.project_id, "budget test", context.principal)
        result = service.send_message(
            context.project_id, thread.id, "请查询 Order 对象", context.principal
        )

    assert result.run.status == "succeeded"
    with _session() as session:
        call = session.scalar(select(ModelCall).where(ModelCall.run_id == result.run.id))
        assert call is not None
        assert call.model == "mock-lite"
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.tenant_id == context.tenant_id,
                AuditEvent.event_type == "model.budget_degraded",
            )
        )
        assert audit is not None
        assert audit.after["model"] == "mock-lite"
