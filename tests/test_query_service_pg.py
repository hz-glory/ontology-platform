"""D5 Query Type runtime acceptance tests (PostgreSQL)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyInvalid, OntologyService
from odp_db.query_service import (
    QueryImplementationUnavailable,
    QueryLimitInvalid,
    QueryService,
    QueryTimeout,
    QueryTypeNotFound,
    QueryValidationFailed,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL query service tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    other_project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        inspector = inspect(connection)
        for table in ("objects", "ontology_versions", "query_objects"):
            if not inspector.has_table(table):
                pytest.skip("D5 migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    with _engine_or_skip().begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _refund(primary_key: str, amount: str, status: str = "pending") -> dict[str, Any]:
    return {
        "refundId": primary_key,
        "refundNumber": f"REF-{primary_key}",
        "amount": {"amount": amount, "currency": "CNY"},
        "status": status,
        "reason": "damaged item",
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }


def _custom_queries() -> list[dict[str, Any]]:
    return [
        {
            "apiName": "ListRefunds",
            "displayName": "List refunds",
            "description": "Read every refund in the project.",
            "inputs": [],
            "output": {"type": "objectSet", "objectType": "Refund"},
            "implementation": {
                "language": "sql",
                "sql": (
                    "SELECT primary_key AS \"primaryKey\" FROM query_objects "
                    "WHERE object_type = 'Refund' ORDER BY primary_key"
                ),
            },
        },
        {
            "apiName": "RefundByReference",
            "displayName": "Refund by reference",
            "inputs": [
                {
                    "name": "refundId",
                    "displayName": "Refund ID",
                    "dataType": {"type": "string"},
                    "required": True,
                }
            ],
            "output": {
                "type": "struct",
                "fields": {"refundId": {"type": "string"}},
            },
            "implementation": {
                "language": "sql",
                "ref": "queries/refund_by_reference.sql",
            },
        },
        {
            "apiName": "SlowRefundQuery",
            "displayName": "Slow refund query",
            "inputs": [],
            "output": {
                "type": "struct",
                "fields": {"value": {"type": "string"}},
            },
            "implementation": {
                "language": "sql",
                "sql": (
                    "SELECT pg_sleep(1) AS \"value\" FROM query_objects LIMIT 1"
                ),
            },
        },
    ]


def _publish_queries(
    project_id: uuid.UUID,
    principal: Principal,
    queries: list[dict[str, Any]],
) -> None:
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack.get("spec")
        assert isinstance(spec, dict)
        spec.setdefault("queryTypes", []).extend(copy.deepcopy(queries))
        updated = service.put_draft(project_id, pack, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)


@pytest.fixture()
def project_context() -> Iterator[ProjectContext]:
    _require_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    other_project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"d5-{tenant_id.hex[:12]}",
                name="D5 Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"d5-{project_id.hex[:12]}",
                name="D5 Test Project",
            )
        )
        session.add(
            Project(
                id=other_project_id,
                tenant_id=tenant_id,
                slug=f"d5-{other_project_id.hex[:12]}",
                name="D5 Other Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="d5-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        install = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, install.draft.revision, principal)

    with _session() as session:
        objects = ObjectService(session)
        for primary_key, amount in (("RF-1", "50.00"), ("RF-2", "75.00"), ("RF-3", "10.00")):
            objects.create_object(
                project_id,
                "Refund",
                _refund(primary_key, amount),
                principal,
                idempotency_key=f"d5-{primary_key}",
            )
        objects.create_object(
            project_id,
            "RefundDecision",
            {
                "decisionId": "DEC-1",
                "decisionNumber": "DECISION-1",
                "decision": "approved",
                "decidedAt": "2026-11-01T12:00:00Z",
                "notes": "approved by finance",
                "refundId": "RF-1",
            },
            principal,
            idempotency_key="d5-DEC-1",
        )

    # A conflicting object in another project proves that the runtime view is
    # scoped to the requested project even though the SQL has no project filter.
    with _session() as session:
        session.add(
            ObjectRecord(
                tenant_id=tenant_id,
                project_id=other_project_id,
                object_type="Refund",
                primary_key="RF-1",
                title="REF-RF-1-other",
                data=_refund("RF-1", "999.00", status="approved"),
                revision=1,
            )
        )
        session.commit()

    _publish_queries(project_id, principal, _custom_queries())

    try:
        yield ProjectContext(
            tenant_id=tenant_id,
            project_id=project_id,
            other_project_id=other_project_id,
            principal=principal,
        )
    finally:
        _cleanup_tenant(tenant_id)


def test_list_queries_and_contract(project_context: ProjectContext) -> None:
    with _session() as session:
        service = QueryService(session)
        contracts = service.list_queries(project_context.project_id, project_context.principal)
        names = [contract.query_type for contract in contracts]
        contract = service.get_contract(
            project_context.project_id,
            "GetRefundSummary",
            project_context.principal,
        )

    assert names == [
        "GetRefundSummary",
        "ListRefunds",
        "RefundByReference",
        "SlowRefundQuery",
    ]
    assert contract.display_name == "Get refund summary"
    assert contract.input_schema["required"] == ["refundId"]
    assert contract.inputs[0].name == "refundId"
    assert contract.output["type"] == "struct"
    assert contract.has_inline_sql is True
    payload = contract.to_dict()
    assert payload["implementation"] == {"language": "sql", "ref": None}
    assert payload["sqlAvailable"] is True
    assert payload["inputs"][0]["schema"]["type"] == "string"


def test_run_struct_query_projects_declared_fields(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        result = QueryService(session).run(
            project_context.project_id,
            "GetRefundSummary",
            {"refundId": "RF-1"},
            project_context.principal,
        )

    assert result.query_type == "GetRefundSummary"
    assert result.result["refundId"] == "RF-1"
    assert result.result["status"] == "pending"
    assert result.result["amount"] == {"amount": "50.00", "currency": "CNY"}
    assert result.result["decision"] == "approved"
    assert str(result.result["decidedAt"]).startswith("2026-11-01T12:00:00")
    assert result.row_count == 1
    assert result.truncated is False
    assert result.duration_ms >= 0
    assert result.to_dict()["outputType"] == "struct"


def test_run_returns_none_when_struct_query_has_no_rows(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        result = QueryService(session).run(
            project_context.project_id,
            "GetRefundSummary",
            {"refundId": "RF-MISSING"},
            project_context.principal,
        )

    assert result.result is None
    assert result.row_count == 0


def test_missing_required_input_is_reported(
    project_context: ProjectContext,
) -> None:
    with _session() as session, pytest.raises(QueryValidationFailed) as excinfo:
        QueryService(session).run(
            project_context.project_id,
            "GetRefundSummary",
            {},
            project_context.principal,
        )

    assert excinfo.value.issues[0].code == "MISSING_REQUIRED"
    assert excinfo.value.issues[0].path == "parameters.refundId"


def test_unknown_query_type_is_reported(project_context: ProjectContext) -> None:
    with _session() as session, pytest.raises(QueryTypeNotFound):
        QueryService(session).run(
            project_context.project_id,
            "MissingQuery",
            {},
            project_context.principal,
        )


def test_object_set_limit_truncates_and_reports_count(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        limited = QueryService(session).run(
            project_context.project_id,
            "ListRefunds",
            {},
            project_context.principal,
            limit=2,
        )
        complete = QueryService(session).run(
            project_context.project_id,
            "ListRefunds",
            {},
            project_context.principal,
            limit=10,
        )

    assert limited.result == [
        {"objectType": "Refund", "primaryKey": "RF-1"},
        {"objectType": "Refund", "primaryKey": "RF-2"},
    ]
    assert limited.row_count == 2
    assert limited.truncated is True
    assert [item["primaryKey"] for item in complete.result] == ["RF-1", "RF-2", "RF-3"]
    assert complete.truncated is False


def test_limit_outside_runtime_bounds_is_rejected(
    project_context: ProjectContext,
) -> None:
    with _session() as session, pytest.raises(QueryLimitInvalid):
        QueryService(session).run(
            project_context.project_id,
            "ListRefunds",
            {},
            project_context.principal,
            limit=0,
        )


def test_query_views_scope_rows_to_the_requested_project(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        result = QueryService(session).run(
            project_context.project_id,
            "GetRefundSummary",
            {"refundId": "RF-1"},
            project_context.principal,
        )

    assert result.result is not None
    assert result.result["amount"] == {"amount": "50.00", "currency": "CNY"}


def test_ref_only_implementation_is_not_executable(
    project_context: ProjectContext,
) -> None:
    with _session() as session, pytest.raises(QueryImplementationUnavailable):
        QueryService(session).run(
            project_context.project_id,
            "RefundByReference",
            {"refundId": "RF-1"},
            project_context.principal,
        )


def test_statement_timeout_is_enforced(project_context: ProjectContext) -> None:
    with _session() as session, pytest.raises(QueryTimeout):
        QueryService(session, timeout_ms=10).run(
            project_context.project_id,
            "SlowRefundQuery",
            {},
            project_context.principal,
        )


def test_publish_rejects_write_sql(project_context: ProjectContext) -> None:
    bad_query = {
        "apiName": "DeleteRefund",
        "displayName": "Delete refund",
        "inputs": [
            {
                "name": "refundId",
                "displayName": "Refund ID",
                "dataType": {"type": "string"},
                "required": True,
            }
        ],
        "output": {
            "type": "struct",
            "fields": {"refundId": {"type": "string"}},
        },
        "implementation": {
            "language": "sql",
            "sql": "DELETE FROM query_objects WHERE primary_key = :refundId",
        },
    }
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_context.project_id, project_context.principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack.get("spec")
        assert isinstance(spec, dict)
        spec.setdefault("queryTypes", []).append(bad_query)
        updated = service.put_draft(
            project_context.project_id,
            pack,
            draft.revision,
            project_context.principal,
        )
        with pytest.raises(OntologyInvalid) as excinfo:
            service.publish(
                project_context.project_id,
                updated.revision,
                project_context.principal,
            )

    codes = {issue.code for issue in excinfo.value.validation.errors}
    assert "QUERY_SQL_NOT_READ_ONLY" in codes
