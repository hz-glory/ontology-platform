from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import (
    ActionCriterionFailed,
    ActionExecutionConflict,
    ActionPermissionDenied,
    ActionService,
    ActionTargetAmbiguous,
    ActionTargetNotFound,
    ActionValidationFailed,
)
from odp_db.models import (
    ActionApproval,
    ActionExecution,
    AuditEvent,
    ObjectLink,
    ObjectRecord,
    Project,
    Tenant,
)
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService, ProjectNotFound

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL action service tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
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
        for table in (
            "action_executions",
            "action_approvals",
            "action_approval_votes",
            "objects",
        ):
            if not inspector.has_table(table):
                pytest.skip("E3 migrations are not applied to ODP_TEST_DATABASE_URL")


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


@pytest.fixture()
def project_context() -> Iterator[ProjectContext]:
    _require_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"e3-{tenant_id.hex[:12]}",
                name="E3 Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"e3-{project_id.hex[:12]}",
                name="E3 Test Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="e3-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        service = OntologyService(session)
        install = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, install.draft.revision, principal)

    refund = {
        "refundId": "RF-1",
        "refundNumber": "REF-1001",
        "amount": {"amount": "50.00", "currency": "CNY"},
        "status": "pending",
        "reason": "damaged item",
        "requestedAt": "2026-10-28T10:00:00Z",
        "orderId": "O-1",
    }
    shipment = {
        "shipmentId": "SH-1",
        "trackingNumber": "TRACK-1",
        "status": "planned",
        "estimatedArrival": "2026-11-01",
        "supplierId": "SUP-1",
        "orderId": "O-1",
    }
    with _session() as session:
        objects = ObjectService(session)
        objects.create_object(
            project_id,
            "Refund",
            refund,
            principal,
            idempotency_key="e3-refund-1",
        )
        objects.create_object(
            project_id,
            "Shipment",
            shipment,
            principal,
            idempotency_key="e3-shipment-1",
        )

    try:
        yield ProjectContext(
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
        )
    finally:
        _cleanup_tenant(tenant_id)


def _parameters(
    *,
    primary_key: str = "RF-1",
    reason: str = "approved by finance",
    amount: str = "50.00",
    currency: str = "CNY",
) -> dict[str, Any]:
    return {
        "refund": {"objectType": "Refund", "primaryKey": primary_key},
        "approvedAmount": {"amount": amount, "currency": currency},
        "reason": reason,
    }


def _shipment_parameters(*, status: str = "in_transit") -> dict[str, Any]:
    return {
        "shipment": {"objectType": "Shipment", "primaryKey": "SH-1"},
        "status": status,
        "note": "moving",
    }


def _publish_actions(
    project_id: uuid.UUID,
    principal: Principal,
    actions: list[dict[str, Any]],
) -> None:
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack.get("spec")
        assert isinstance(spec, dict)
        spec.setdefault("actionTypes", []).extend(copy.deepcopy(actions))
        updated = service.put_draft(project_id, pack, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)


def _custom_actions() -> list[dict[str, Any]]:
    return [
        {
            "apiName": "ApproveRefundFast",
            "displayName": "Approve refund quickly",
            "description": "Approve a refund without the approval branch.",
            "status": "active",
            "parameters": [
                {
                    "name": "refund",
                    "displayName": "Refund",
                    "dataType": {"type": "objectRef", "objectType": "Refund"},
                    "required": True,
                },
                {
                    "name": "approvedAmount",
                    "displayName": "Approved amount",
                    "dataType": {"type": "shared", "sharedPropertyType": "Money"},
                    "required": True,
                },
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
                {
                    "type": "createLink",
                    "linkType": "RefundDecisionLink",
                    "from": "$refund",
                    "to": "$RefundDecision",
                },
            ],
            "submissionCriteria": [
                {
                    "engine": "cel",
                    "expression": "refund.status == 'pending'",
                    "message": "Refund must be pending.",
                    "severity": "error",
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
        {
            "apiName": "DeleteRefundDecision",
            "displayName": "Delete refund decision",
            "description": "Remove a decision and its link.",
            "status": "active",
            "parameters": [
                {
                    "name": "decision",
                    "displayName": "Decision",
                    "dataType": {"type": "objectRef", "objectType": "RefundDecision"},
                    "required": True,
                }
            ],
            "rules": [
                {
                    "type": "deleteLink",
                    "linkType": "RefundDecisionLink",
                    "from": "$decision.refundId",
                    "to": "$decision",
                },
                {"type": "deleteObject", "object": "$decision"},
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
    ]


def _count(session: Session, model: type[Any]) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def test_contract_and_preview_do_not_write(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ActionService(session)
        contract = service.get_contract(
            project_context.project_id, "ApproveRefund", project_context.principal
        )
        assert contract.target_parameter == "refund"
        assert contract.target_object_type == "Refund"
        assert contract.requires_approval is True
        assert contract.approval == {
            "requiredRoles": ["finance-approver"],
            "requiredGroups": [],
            "quorum": 1,
            "timeout": "PT24H",
        }
        assert contract.parameter_schema["required"] == [
            "refund",
            "approvedAmount",
            "reason",
        ]
        assert contract.parameter_schema["properties"]["refund"]["properties"]["objectType"] == {
            "type": "string",
            "const": "Refund",
        }

        preview = service.test_action(
            project_context.project_id,
            "ApproveRefund",
            _parameters(),
            project_context.principal,
        )
        assert preview.target is not None
        assert preview.target.primary_key == "RF-1"
        assert preview.target.title == "REF-1001"
        assert preview.parameters["reason"] == "approved by finance"
        assert preview.contract.requires_approval is True

        assert _count(session, ActionExecution) == 0
        assert _count(session, ActionApproval) == 0
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.event_type == "action.requested")
            )
            == 0
        )
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"
        assert refund.revision == 1


def test_preview_rejects_invalid_parameters_target_and_permission(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        service = ActionService(session)

        with pytest.raises(ActionValidationFailed) as invalid:
            service.test_action(
                project_context.project_id,
                "ApproveRefund",
                {
                    "refund": {"primaryKey": "RF-1"},
                    "approvedAmount": {"amount": "50.00", "currency": "CNY"},
                },
                project_context.principal,
            )
        assert {issue.path for issue in invalid.value.issues} == {"parameters.reason"}

        with pytest.raises(ActionTargetNotFound):
            service.test_action(
                project_context.project_id,
                "ApproveRefund",
                _parameters(primary_key="RF-404"),
                project_context.principal,
            )

        with pytest.raises(ActionValidationFailed) as wrong_type:
            service.test_action(
                project_context.project_id,
                "ApproveRefund",
                {
                    **_parameters(),
                    "refund": {"objectType": "Order", "primaryKey": "RF-1"},
                },
                project_context.principal,
            )
        assert wrong_type.value.issues[0].path == "parameters.refund.objectType"
        assert wrong_type.value.issues[0].code == "INVALID_VALUE"

        operator = Principal(
            subject="e3-operator",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.OPERATOR}),
            tenant_id=project_context.tenant_id,
        )
        with pytest.raises(ActionPermissionDenied) as denied:
            service.test_action(
                project_context.project_id,
                "ApproveRefund",
                _parameters(),
                operator,
            )
        assert denied.value.details == [
            {
                "requiredRoles": ["finance-approver"],
                "requiredGroups": ["finance"],
                "principalRoles": ["operator"],
            }
        ]


def test_ambiguous_action_target_is_rejected(project_context: ProjectContext) -> None:
    with _session() as session:
        service = ActionService(session)
        with pytest.raises(ActionTargetAmbiguous) as error:
            service.get_contract(
                project_context.project_id,
                "AssignSupplier",
                project_context.principal,
            )
        assert error.value.details == [{"objectRefParameters": ["order", "supplier"]}]


def test_begin_execution_persists_pending_approval_and_is_idempotent(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        execution = ActionService(session).begin_execution(
            project_context.project_id,
            "ApproveRefund",
            _parameters(),
            project_context.principal,
            idempotency_key="exec-1",
        )
    assert execution.status == "pending_approval"
    assert execution.target is not None
    assert execution.target.primary_key == "RF-1"
    assert execution.approval is not None
    assert execution.approval.status == "pending"
    assert execution.approval.required_roles == ("finance-approver",)
    assert execution.approval.quorum == 1
    assert execution.audit_event_ids

    with _session() as session:
        assert _count(session, ActionExecution) == 1
        assert _count(session, ActionApproval) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.event_type == "action.requested")
            )
            == 1
        )
        record = session.scalar(select(ActionExecution).where(ActionExecution.id == execution.id))
        assert record is not None
        assert record.action_version == 1
        assert record.target_primary_key == "RF-1"
        assert record.action_config["apiName"] == "ApproveRefund"

    with _session() as session:
        replay = ActionService(session).begin_execution(
            project_context.project_id,
            "ApproveRefund",
            _parameters(),
            project_context.principal,
            idempotency_key="exec-1",
        )
    assert replay.id == execution.id
    assert replay.status == "pending_approval"

    with _session() as session:
        assert _count(session, ActionExecution) == 1
        assert _count(session, ActionApproval) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.event_type == "action.requested")
            )
            == 1
        )

    with pytest.raises(ActionExecutionConflict), _session() as session:
        ActionService(session).begin_execution(
            project_context.project_id,
            "ApproveRefund",
            _parameters(reason="different request"),
            project_context.principal,
            idempotency_key="exec-1",
        )


def test_begin_execution_failures_leave_no_execution(
    project_context: ProjectContext,
) -> None:
    with pytest.raises(ActionValidationFailed), _session() as session:
        ActionService(session).begin_execution(
            project_context.project_id,
            "ApproveRefund",
            {"refund": {"primaryKey": "RF-1"}},
            project_context.principal,
            idempotency_key="bad-1",
        )

    with pytest.raises(ActionTargetNotFound), _session() as session:
        ActionService(session).begin_execution(
            project_context.project_id,
            "ApproveRefund",
            _parameters(primary_key="RF-404"),
            project_context.principal,
            idempotency_key="bad-2",
        )

    with _session() as session:
        assert _count(session, ActionExecution) == 0
        assert _count(session, ActionApproval) == 0


def test_action_service_is_tenant_scoped(project_context: ProjectContext) -> None:
    other = Principal(
        subject="other-tenant",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    with _session() as session:
        service = ActionService(session)
        with pytest.raises(ProjectNotFound):
            service.get_contract(
                project_context.project_id,
                "ApproveRefund",
                other,
            )
        with pytest.raises(ProjectNotFound):
            service.begin_execution(
                project_context.project_id,
                "ApproveRefund",
                _parameters(),
                other,
                idempotency_key="other-1",
            )


def test_execute_applies_rules_audit_and_is_idempotent(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        execution = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="shipment-exec-1",
        )
    assert execution.status == "succeeded"
    assert execution.to_dict()["createdAt"].endswith("+00:00")
    assert execution.target is not None
    assert execution.target.primary_key == "SH-1"
    assert execution.result is not None
    assert execution.result["rules"] == [
        {
            "index": 0,
            "type": "modifyObject",
            "objectType": "Shipment",
            "primaryKey": "SH-1",
            "revision": 2,
        }
    ]
    assert len(execution.audit_event_ids) == 3

    with _session() as session:
        shipment = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert shipment is not None
        assert shipment.data["status"] == "in_transit"
        assert shipment.data["actualArrival"].endswith("Z")
        assert shipment.revision == 2
        audits = list(
            session.scalars(
                select(AuditEvent)
                .where(AuditEvent.resource_id == str(execution.id))
                .order_by(AuditEvent.created_at)
            )
        )
        assert {audit.event_type for audit in audits} == {
            "action.requested",
            "action.succeeded",
        }
        object_audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.resource_type == "object",
                    AuditEvent.resource_id == str(shipment.id),
                    AuditEvent.event_type == "object.updated",
                )
            )
        )
        assert len(object_audits) == 1
        assert object_audits[0].before is not None
        assert object_audits[0].before["data"]["status"] == "planned"
        assert object_audits[0].after["data"]["status"] == "in_transit"
        assert object_audits[0].event_metadata["actionExecutionId"] == str(execution.id)
        assert set(execution.audit_event_ids) == {
            str(audits[0].id),
            str(audits[1].id),
            str(object_audits[0].id),
        }

    with _session() as session:
        replay = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="shipment-exec-1",
        )
    assert replay.id == execution.id
    assert replay.status == "succeeded"

    with _session() as session:
        assert _count(session, ObjectRecord) == 2
        shipment = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert shipment is not None
        assert shipment.revision == 2
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.resource_id == str(shipment.id),
                    AuditEvent.event_type == "object.updated",
                )
            )
            == 1
        )

    with pytest.raises(ActionExecutionConflict), _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(status="cancelled"),
            project_context.principal,
            idempotency_key="shipment-exec-1",
        )


def test_execute_criterion_failure_rolls_back_business_writes(
    project_context: ProjectContext,
) -> None:
    with pytest.raises(ActionCriterionFailed) as error, _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(status="delivered"),
            project_context.principal,
            idempotency_key="shipment-bad-1",
        )
    assert error.value.details == [
        {
            "path": "submissionCriteria[0]",
            "expression": (
                "(shipment.status == 'planned' && status in ['in_transit', 'cancelled']) "
                "|| (shipment.status == 'in_transit' && status in "
                "['delivered', 'delayed', 'cancelled']) || (shipment.status == 'delayed' "
                "&& status in ['in_transit', 'delivered', 'cancelled'])"
            ),
            "message": "Invalid shipment status transition.",
            "severity": "error",
        }
    ]

    with _session() as session:
        shipment = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert shipment is not None
        assert shipment.data["status"] == "planned"
        assert shipment.revision == 1
        execution = session.scalar(
            select(ActionExecution).where(ActionExecution.idempotency_key == "shipment-bad-1")
        )
        assert execution is not None
        assert execution.status == "failed"
        assert execution.error is not None
        assert execution.error["code"] == "ACTION_CRITERION_FAILED"
        failed_audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.resource_id == str(execution.id),
                    AuditEvent.event_type == "action.failed",
                )
            )
        )
        assert len(failed_audits) == 1
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "object.updated",
                )
            )
            == 0
        )

    with _session() as session:
        replay = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(status="delivered"),
            project_context.principal,
            idempotency_key="shipment-bad-1",
        )
    assert replay.id == execution.id
    assert replay.status == "failed"
    assert replay.error is not None
    assert replay.error["code"] == "ACTION_CRITERION_FAILED"


def test_execute_requires_action_permission(project_context: ProjectContext) -> None:
    operator = Principal(
        subject="e3-operator",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
    )
    with pytest.raises(ActionPermissionDenied), _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            operator,
            idempotency_key="shipment-denied-1",
        )

    with _session() as session:
        assert _count(session, ActionExecution) == 0


def test_execute_creates_updates_and_deletes_rules(project_context: ProjectContext) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )

    with pytest.raises(ActionValidationFailed), _session() as session:
        ActionService(session).test_action(
            project_context.project_id,
            "ApproveRefundFast",
            {**_parameters(), "reason": "short"},
            project_context.principal,
        )

    with pytest.raises(ActionValidationFailed), _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundFast",
            {**_parameters(), "reason": "short"},
            project_context.principal,
            idempotency_key="fast-bad-1",
        )

    with _session() as session:
        execution = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundFast",
            _parameters(),
            project_context.principal,
            idempotency_key="fast-1",
        )
    assert execution.status == "succeeded"
    assert execution.result is not None
    assert [rule["type"] for rule in execution.result["rules"]] == [
        "modifyObject",
        "createObject",
        "createLink",
    ]
    assert len(execution.audit_event_ids) == 4

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "approved"
        assert refund.revision == 2

        decision = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "RefundDecision",
                ObjectRecord.data["refundId"].astext == "RF-1",
            )
        )
        assert decision is not None
        assert decision.data["decision"] == "approved"
        assert decision.data["notes"] == "approved by finance"
        assert decision.data["decidedAt"].endswith("Z")
        link = session.scalar(
            select(ObjectLink).where(
                ObjectLink.link_type == "RefundDecisionLink",
                ObjectLink.from_object_id == refund.id,
                ObjectLink.to_object_id == decision.id,
            )
        )
        assert link is not None
        decision_id = decision.id
        decision_primary_key = decision.data["decisionId"]

    with _session() as session:
        deletion = ActionService(session).execute(
            project_context.project_id,
            "DeleteRefundDecision",
            {
                "decision": {
                    "objectType": "RefundDecision",
                    "primaryKey": decision_primary_key,
                }
            },
            project_context.principal,
            idempotency_key="delete-decision-1",
        )
    assert deletion.status == "succeeded"
    assert deletion.result is not None
    assert [rule["type"] for rule in deletion.result["rules"]] == [
        "deleteLink",
        "deleteObject",
    ]

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectLink)
                .where(ObjectLink.link_type == "RefundDecisionLink")
            )
            == 0
        )
        decision = session.get(ObjectRecord, decision_id)
        assert decision is not None
        assert decision.deleted_at is not None
        assert decision.revision == 2
        archived = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.resource_id == str(decision_id),
                    AuditEvent.event_type == "object.archived",
                )
            )
        )
        assert len(archived) == 1
