"""E3 acceptance: idempotency, failures, permissions, outbox, approvals, log."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import (
    AuditEvent,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
)
from odp_db.ontology_service import OntologyService
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run the E3 acceptance suite",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class AcceptanceContext:
    client: TestClient
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    owner: Principal
    approver: Principal
    session_factory: sessionmaker[Session]
    principal_holder: dict[str, Principal]


def _engine_or_skip() -> Engine:
    if _engine is None:  # pragma: no cover - guarded by pytestmark
        pytest.skip("set ODP_TEST_DATABASE_URL to run the E3 acceptance suite")
    return _engine


def _require_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        inspector = inspect(connection)
        for table in (
            "action_executions",
            "action_approvals",
            "action_approval_votes",
            "outbox_events",
            "objects",
        ):
            if not inspector.has_table(table):
                pytest.skip("E3 migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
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


def _principal(tenant_id: uuid.UUID, subject: str, roles: set[Role]) -> Principal:
    return Principal(
        subject=subject,
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset(roles),
        tenant_id=tenant_id,
        is_development=True,
    )


def _acceptance_actions() -> list[dict[str, Any]]:
    money_parameter = {
        "name": "approvedAmount",
        "displayName": "Approved amount",
        "dataType": {"type": "shared", "sharedPropertyType": "Money"},
        "required": True,
    }
    refund_parameter = {
        "name": "refund",
        "displayName": "Refund",
        "dataType": {"type": "objectRef", "objectType": "Refund"},
        "required": True,
    }
    return [
        {
            "apiName": "AcceptanceApprove",
            "displayName": "Acceptance approve",
            "description": "Approve a refund and emit two transactional side effects.",
            "status": "active",
            "parameters": [
                refund_parameter,
                money_parameter,
                {
                    "name": "reason",
                    "displayName": "Reason",
                    "dataType": {"type": "string"},
                    "required": True,
                    "validation": {
                        "engine": "cel",
                        "expression": "size(reason) >= 10",
                        "message": "Reason must be at least 10 characters.",
                    },
                },
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {
                        "status": "approved",
                        "approvedAmount": "$approvedAmount",
                        "decidedAt": "$now",
                        "decisionNotes": "$reason",
                    },
                },
                {
                    "type": "createObject",
                    "objectType": "RefundDecision",
                    "id": "$uuid",
                    "assignments": {
                        "decisionId": "$uuid",
                        "decisionNumber": "$uuid",
                        "decision": "approved",
                        "decidedAt": "$now",
                        "notes": "$reason",
                        "refundId": "$refund.refundId",
                    },
                },
            ],
            "submissionCriteria": [
                {
                    "engine": "cel",
                    "expression": "refund.status == 'pending'",
                    "message": "Refund must be pending.",
                    "severity": "error",
                },
                {
                    "engine": "cel",
                    "expression": "approvedAmount.amount <= refund.amount.amount",
                    "message": "Approved amount cannot exceed the requested amount.",
                    "severity": "error",
                },
            ],
            "sideEffects": [
                {
                    "type": "event",
                    "topic": "acceptance.refund.approved",
                    "payload": {
                        "refundId": "$refund.refundId",
                        "approvedAmount": "$approvedAmount",
                    },
                    "delivery": "outbox",
                    "idempotencyKey": "approved:$refund.refundId:$action.id",
                },
                {
                    "type": "notification",
                    "topic": "acceptance.refund.notification",
                    "template": "acceptance-refund-approved",
                    "payload": {"refundId": "$refund.refundId"},
                    "delivery": "outbox",
                    "idempotencyKey": "notification:$refund.refundId:$action.id",
                },
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
        {
            "apiName": "AcceptanceGated",
            "displayName": "Acceptance gated",
            "description": "Approve a refund only after a human approval.",
            "status": "active",
            "parameters": [
                refund_parameter,
                {
                    "name": "reason",
                    "displayName": "Reason",
                    "dataType": {"type": "string"},
                    "required": True,
                    "validation": {
                        "engine": "cel",
                        "expression": "size(reason) >= 10",
                        "message": "Reason must be at least 10 characters.",
                    },
                },
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {
                        "status": "approved",
                        "decidedAt": "$now",
                        "decisionNotes": "$reason",
                    },
                }
            ],
            "submissionCriteria": [
                {
                    "engine": "cel",
                    "expression": "refund.status == 'pending'",
                    "message": "Refund must be pending.",
                    "severity": "error",
                }
            ],
            "sideEffects": [
                {
                    "type": "event",
                    "topic": "acceptance.gated.approved",
                    "payload": {"refundId": "$refund.refundId"},
                    "delivery": "outbox",
                    "idempotencyKey": "gated:$refund.refundId:$action.id",
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "audit": {"enabled": True},
            "governance": {
                "riskTier": "high",
                "autonomy": {
                    "requiresHumanApproval": True,
                    "approval": {
                        "roles": ["finance-approver"],
                        "quorum": 1,
                        "timeout": "PT24H",
                    },
                },
            },
        },
        {
            "apiName": "AcceptanceBroken",
            "displayName": "Acceptance broken",
            "description": "Modify a refund, then fail while creating a decision.",
            "status": "active",
            "parameters": [refund_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"decisionNotes": "should roll back"},
                },
                {
                    "type": "createObject",
                    "objectType": "RefundDecision",
                    "id": "$uuid",
                    "assignments": {
                        "decisionId": "$uuid",
                        "decisionNumber": "$uuid",
                        "decision": "not-a-valid-enum",
                        "decidedAt": "$now",
                        "refundId": "$refund.refundId",
                    },
                },
            ],
            "sideEffects": [
                {
                    "type": "event",
                    "topic": "acceptance.broken",
                    "payload": {"refundId": "$refund.refundId"},
                    "delivery": "outbox",
                    "idempotencyKey": "broken:$refund.refundId:$action.id",
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
    ]


@pytest.fixture()
def acceptance() -> Iterator[AcceptanceContext]:
    _require_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine, expire_on_commit=False, autoflush=False, class_=Session
    )
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    owner = _principal(tenant_id, "e3-accept-owner", {Role.OWNER})
    approver = _principal(tenant_id, "e3-accept-approver", {Role.ADMIN})

    with session_factory() as session:
        session.add(
            Tenant(id=tenant_id, slug=f"e3-accept-{tenant_id.hex[:10]}", name="E3 Acceptance")
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug="retail-supply-chain",
                name="E3 Acceptance",
            )
        )
        session.commit()

    with session_factory() as session:
        ontology = OntologyService(session)
        install = ontology.install_template(project_id, "retail-supply-chain", owner)
        ontology.publish(project_id, install.draft.revision, owner)
        draft = ontology.get_draft(project_id, owner)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack.get("spec")
        assert isinstance(spec, dict)
        spec.setdefault("actionTypes", []).extend(copy.deepcopy(_acceptance_actions()))
        updated = ontology.put_draft(project_id, pack, draft.revision, owner)
        ontology.publish(project_id, updated.revision, owner)

    principal_holder: dict[str, Principal] = {"current": owner}

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides.clear()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: principal_holder["current"]
    client = TestClient(app)
    context = AcceptanceContext(
        client=client,
        tenant_id=tenant_id,
        project_id=project_id,
        owner=owner,
        approver=approver,
        session_factory=session_factory,
        principal_holder=principal_holder,
    )
    try:
        _create_refund(context, "RF-A1", "50.00", "pending")
        _create_refund(context, "RF-A2", "40.00", "pending")
        _create_refund(context, "RF-A3", "30.00", "pending")
        _create_refund(context, "RF-A4", "20.00", "pending")
        _create_refund(context, "RF-A5", "10.00", "pending")
        yield context
    finally:
        client.close()
        app.dependency_overrides.clear()
        _cleanup_tenant(tenant_id)


def _create_refund(
    context: AcceptanceContext,
    primary_key: str,
    amount: str,
    status: str,
) -> dict[str, Any]:
    response = context.client.post(
        _objects_url(context, "Refund"),
        headers={"Idempotency-Key": f"create-{primary_key}"},
        json={
            "data": {
                "refundId": primary_key,
                "refundNumber": f"REF-{primary_key}",
                "amount": {"amount": amount, "currency": "CNY"},
                "status": status,
                "reason": "acceptance fixture",
                "requestedAt": "2026-10-31T08:00:00Z",
                "orderId": "ORD-A1",
            }
        },
    )
    assert response.status_code == 201, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _objects_url(context: AcceptanceContext, object_type: str) -> str:
    return f"/api/v1/projects/{context.project_id}/objects/{object_type}"


def _object(context: AcceptanceContext, object_type: str, primary_key: str) -> dict[str, Any]:
    response = context.client.get(f"{_objects_url(context, object_type)}/{primary_key}")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def _parameters(
    primary_key: str,
    *,
    amount: str = "50.00",
    reason: str = "approval reason is long enough",
) -> dict[str, Any]:
    return {
        "refund": {"objectType": "Refund", "primaryKey": primary_key},
        "approvedAmount": {"amount": amount, "currency": "CNY"},
        "reason": reason,
    }


def _gated_parameters(primary_key: str) -> dict[str, Any]:
    return {
        "refund": {"objectType": "Refund", "primaryKey": primary_key},
        "reason": "gated approval reason",
    }


def _execute(
    context: AcceptanceContext,
    action_type: str,
    parameters: dict[str, Any],
    idempotency_key: str,
) -> Any:
    return context.client.post(
        f"/api/v1/projects/{context.project_id}/actions/{action_type}/execute",
        headers={"Idempotency-Key": idempotency_key},
        json={"parameters": parameters},
    )


def _outbox_events(context: AcceptanceContext, topic: str) -> list[OutboxEvent]:
    with context.session_factory() as session:
        return list(
            session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.project_id == context.project_id,
                    OutboxEvent.topic == topic,
                )
            )
        )


def _decision_count(context: AcceptanceContext, refund_id: str) -> int:
    with context.session_factory() as session:
        return int(
            session.scalar(
                select(func.count())
                .select_from(ObjectRecord)
                .where(
                    ObjectRecord.project_id == context.project_id,
                    ObjectRecord.object_type == "RefundDecision",
                    ObjectRecord.data["refundId"].astext == refund_id,
                    ObjectRecord.deleted_at.is_(None),
                )
            )
            or 0
        )


def _execution_log(context: AcceptanceContext, **params: Any) -> dict[str, Any]:
    query = "&".join(f"{key}={value}" for key, value in params.items())
    suffix = f"?{query}" if query else ""
    response = context.client.get(
        f"/api/v1/projects/{context.project_id}/action-executions{suffix}"
    )
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    return payload


def test_acceptance_idempotency_outbox_and_execution_log(
    acceptance: AcceptanceContext,
) -> None:
    client = acceptance.client
    parameters = _parameters("RF-A1")

    preview = client.post(
        f"/api/v1/projects/{acceptance.project_id}/actions/AcceptanceApprove/test",
        json={"parameters": parameters},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["valid"] is True
    assert preview.json()["target"]["primaryKey"] == "RF-A1"
    assert preview.json()["requiresApproval"] is False
    assert _execution_log(acceptance)["total"] == 0

    executed = _execute(acceptance, "AcceptanceApprove", parameters, "accept-approve-1")
    assert executed.status_code == 200, executed.text
    execution = executed.json()
    assert execution["status"] == "succeeded"
    assert execution["target"]["primaryKey"] == "RF-A1"
    assert execution["approval"] is None
    assert len(execution["result"]["rules"]) == 2
    assert len(execution["result"]["sideEffects"]) == 2
    assert len(execution["auditEventIds"]) >= 2

    refund = _object(acceptance, "Refund", "RF-A1")
    assert refund["data"]["status"] == "approved"
    assert refund["data"]["approvedAmount"] == {"amount": 50.0, "currency": "CNY"}
    assert refund["revision"] == 2
    assert _decision_count(acceptance, "RF-A1") == 1
    assert len(_outbox_events(acceptance, "acceptance.refund.approved")) == 1
    assert len(_outbox_events(acceptance, "acceptance.refund.notification")) == 1

    replay = _execute(acceptance, "AcceptanceApprove", parameters, "accept-approve-1")
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == execution["id"]
    assert replay.json()["status"] == "succeeded"
    assert _object(acceptance, "Refund", "RF-A1")["revision"] == 2
    assert _decision_count(acceptance, "RF-A1") == 1
    assert len(_outbox_events(acceptance, "acceptance.refund.approved")) == 1

    conflict = _execute(
        acceptance,
        "AcceptanceApprove",
        _parameters("RF-A1", reason="a different request payload"),
        "accept-approve-1",
    )
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["error"]["code"] == "ACTION_ALREADY_EXECUTED"

    page = _execution_log(acceptance, status="succeeded", action_type="AcceptanceApprove")
    assert page["total"] == 1
    assert page["items"][0]["id"] == execution["id"]
    assert page["items"][0]["requestedBy"] == acceptance.owner.subject

    target_page = _execution_log(
        acceptance,
        target_object_type="Refund",
        target_primary_key="RF-A1",
    )
    assert target_page["total"] == 1

    detail = client.get(
        f"/api/v1/projects/{acceptance.project_id}/action-executions/{execution['id']}"
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["id"] == execution["id"]
    assert detail.json()["result"]["sideEffects"][0]["topic"] == (
        "acceptance.refund.approved"
    )

    invalid = client.get(
        f"/api/v1/projects/{acceptance.project_id}/action-executions?status=bogus"
    )
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["error"]["details"][0]["code"] == "INVALID_STATUS"


def test_acceptance_validation_permission_criterion_and_rollback(
    acceptance: AcceptanceContext,
) -> None:
    project_id = acceptance.project_id
    base = _execution_log(acceptance)
    assert base["total"] == 0

    invalid_parameters = _parameters("RF-A2")
    invalid_parameters.pop("reason")
    invalid = _execute(
        acceptance,
        "AcceptanceApprove",
        invalid_parameters,
        "accept-invalid-parameter",
    )
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["error"]["code"] == "ACTION_VALIDATION_FAILED"
    assert invalid.json()["error"]["details"][0]["path"] == "parameters.reason"
    assert _execution_log(acceptance)["total"] == 0

    missing = _execute(
        acceptance,
        "AcceptanceApprove",
        _parameters("RF-404"),
        "accept-missing-target",
    )
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "OBJECT_NOT_FOUND"
    assert _execution_log(acceptance)["total"] == 0

    acceptance.principal_holder["current"] = _principal(
        acceptance.tenant_id, "e3-accept-operator", {Role.OPERATOR}
    )
    denied = _execute(
        acceptance,
        "AcceptanceApprove",
        _parameters("RF-A2"),
        "accept-denied",
    )
    assert denied.status_code == 403, denied.text
    assert denied.json()["error"]["code"] == "ACTION_PERMISSION_DENIED"
    assert denied.json()["error"]["details"] == [
        {
            "requiredRoles": ["finance-approver"],
            "requiredGroups": [],
            "principalRoles": ["operator"],
            "principalGroups": [],
        }
    ]
    assert _execution_log(acceptance)["total"] == 0
    acceptance.principal_holder["current"] = acceptance.owner

    already_approved = _execute(
        acceptance,
        "AcceptanceApprove",
        _parameters("RF-A3", amount="30.00"),
        "accept-criterion-ok",
    )
    assert already_approved.status_code == 200, already_approved.text
    assert already_approved.json()["status"] == "succeeded"

    criterion = _execute(
        acceptance,
        "AcceptanceApprove",
        _parameters("RF-A3", amount="30.00"),
        "accept-criterion-failed",
    )
    assert criterion.status_code == 422, criterion.text
    assert criterion.json()["error"]["code"] == "ACTION_CRITERION_FAILED"
    assert criterion.json()["error"]["details"][0]["path"] == "submissionCriteria[0]"

    refund = _object(acceptance, "Refund", "RF-A3")
    assert refund["revision"] == 2
    assert refund["data"]["status"] == "approved"
    assert _decision_count(acceptance, "RF-A3") == 1
    assert len(_outbox_events(acceptance, "acceptance.refund.approved")) == 1

    broken = _execute(
        acceptance,
        "AcceptanceBroken",
        {"refund": {"objectType": "Refund", "primaryKey": "RF-A2"}},
        "accept-broken-rule",
    )
    assert broken.status_code == 422, broken.text
    assert broken.json()["error"]["code"] == "OBJECT_VALIDATION_FAILED"

    untouched = _object(acceptance, "Refund", "RF-A2")
    assert untouched["revision"] == 1
    assert untouched["data"].get("decisionNotes") is None
    assert _decision_count(acceptance, "RF-A2") == 0
    assert _outbox_events(acceptance, "acceptance.broken") == []

    failed = _execution_log(acceptance, status="failed")
    assert failed["total"] == 2
    failed_actions = {item["actionType"] for item in failed["items"]}
    assert failed_actions == {"AcceptanceApprove", "AcceptanceBroken"}
    with acceptance.session_factory() as session:
        failed_events = session.scalar(
            select(func.count())
            .select_from(AuditEvent)
            .where(
                AuditEvent.project_id == project_id,
                AuditEvent.event_type == "action.failed",
            )
        )
    assert failed_events == 2


def test_acceptance_approval_executes_exactly_once(
    acceptance: AcceptanceContext,
) -> None:
    client = acceptance.client
    project_id = acceptance.project_id

    started = _execute(
        acceptance,
        "AcceptanceGated",
        _gated_parameters("RF-A4"),
        "accept-gated-1",
    )
    assert started.status_code == 200, started.text
    execution = started.json()
    assert execution["status"] == "pending_approval"
    assert execution["approval"]["status"] == "pending"
    assert execution["approval"]["quorum"] == 1
    assert execution["approval"]["riskTier"] == "high"

    refund = _object(acceptance, "Refund", "RF-A4")
    assert refund["revision"] == 1
    assert refund["data"]["status"] == "pending"
    assert _outbox_events(acceptance, "acceptance.gated.approved") == []

    self_approval = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{execution['id']}/approve",
    )
    assert self_approval.status_code == 403, self_approval.text
    assert self_approval.json()["error"]["code"] == "SELF_APPROVAL_FORBIDDEN"

    acceptance.principal_holder["current"] = acceptance.approver
    inbox = client.get(f"/api/v1/projects/{project_id}/action-executions/inbox")
    assert inbox.status_code == 200, inbox.text
    assert any(item["id"] == execution["id"] for item in inbox.json()["items"])

    approved = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{execution['id']}/approve",
        json={"comment": "approved by acceptance approver"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "succeeded"
    assert approved.json()["approval"]["status"] == "approved"

    refund = _object(acceptance, "Refund", "RF-A4")
    assert refund["revision"] == 2
    assert refund["data"]["status"] == "approved"
    assert len(_outbox_events(acceptance, "acceptance.gated.approved")) == 1

    acceptance.principal_holder["current"] = acceptance.owner
    replay = _execute(
        acceptance,
        "AcceptanceGated",
        _gated_parameters("RF-A4"),
        "accept-gated-1",
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == execution["id"]
    assert replay.json()["status"] == "succeeded"
    assert _object(acceptance, "Refund", "RF-A4")["revision"] == 2
    assert len(_outbox_events(acceptance, "acceptance.gated.approved")) == 1

    acceptance.principal_holder["current"] = acceptance.approver
    duplicate = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{execution['id']}/approve",
    )
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["error"]["code"] == "APPROVAL_NOT_PENDING"

    acceptance.principal_holder["current"] = acceptance.owner
    rejected_started = _execute(
        acceptance,
        "AcceptanceGated",
        _gated_parameters("RF-A5"),
        "accept-gated-reject-1",
    )
    assert rejected_started.status_code == 200, rejected_started.text
    rejected_execution = rejected_started.json()
    assert rejected_execution["status"] == "pending_approval"

    acceptance.principal_holder["current"] = acceptance.approver
    missing_comment = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{rejected_execution['id']}/reject",
        json={},
    )
    assert missing_comment.status_code == 422, missing_comment.text
    assert missing_comment.json()["error"]["code"] == "ACTION_VALIDATION_FAILED"

    rejected = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{rejected_execution['id']}/reject",
        json={"comment": "rejected by acceptance approver"},
    )
    assert rejected.status_code == 200, rejected.text
    assert rejected.json()["status"] == "rejected"
    refund = _object(acceptance, "Refund", "RF-A5")
    assert refund["revision"] == 1
    assert refund["data"]["status"] == "pending"
    assert len(_outbox_events(acceptance, "acceptance.gated.approved")) == 1

    acceptance.principal_holder["current"] = acceptance.owner
    page = _execution_log(acceptance, status="succeeded", action_type="AcceptanceGated")
    assert page["total"] == 1
    assert page["items"][0]["id"] == execution["id"]
    detail = client.get(f"/api/v1/projects/{project_id}/action-executions/{execution['id']}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["approval"]["status"] == "approved"
    assert detail.json()["approval"]["approvalCount"] == 1
