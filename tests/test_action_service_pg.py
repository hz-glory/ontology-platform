from __future__ import annotations

import copy
import os
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_log_object_service import ActionLogObjectService
from odp_db.action_service import (
    ActionAlreadyCompensated,
    ActionApprovalPermissionDenied,
    ActionCancellationForbidden,
    ActionCompensationReasonRequired,
    ActionCompensationUnavailable,
    ActionCompensationWindowExpired,
    ActionCriterionFailed,
    ActionExecutionConflict,
    ActionExecutionNotFound,
    ActionPermissionDenied,
    ActionService,
    ActionTargetAmbiguous,
    ActionTargetNotFound,
    ActionValidationFailed,
    ApprovalNotPending,
    SelfApprovalForbidden,
)
from odp_db.approval_delegation_service import ApprovalDelegationService
from odp_db.automation_service import AutomationService
from odp_db.models import (
    ActionApproval,
    ActionApprovalVote,
    ActionExecution,
    AuditEvent,
    Connection,
    Membership,
    Notification,
    ObjectLink,
    ObjectRecord,
    OutboxEvent,
    Project,
    Tenant,
    User,
)
from odp_db.notification_service import KIND_APPROVAL_ESCALATED, KIND_APPROVAL_REMINDER
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService, ProjectNotFound
from odp_db.scenario_service import ScenarioService, ScenarioTargetMismatch
from odp_db.search_service import SearchService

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


def _principal(tenant_id: uuid.UUID, subject: str) -> Principal:
    return Principal(
        subject=subject,
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )


def _create_refund(project_context: ProjectContext, primary_key: str) -> None:
    with _session() as session:
        ObjectService(session).create_object(
            project_context.project_id,
            "Refund",
            {
                "refundId": primary_key,
                "refundNumber": f"REF-{primary_key}",
                "amount": {"amount": "25.00", "currency": "CNY"},
                "status": "pending",
                "reason": "damaged item",
                "requestedAt": "2026-10-28T10:00:00Z",
                "orderId": "O-1",
            },
            project_context.principal,
            idempotency_key=f"create-{primary_key}",
        )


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
        {
            "apiName": "ApproveRefundGated",
            "displayName": "Approve refund with approval",
            "description": "Approve a refund after a human approval.",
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
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "audit": {"enabled": True},
            "governance": {
                "riskTier": "high",
                "autonomy": {
                    "maxLevel": "L3",
                    "requiresHumanApproval": True,
                    "approval": {
                        "roles": ["finance-approver"],
                        "quorum": 1,
                        "timeout": "PT24H",
                    },
                },
            },
            "sideEffects": [
                {
                    "type": "event",
                    "topic": "retail.refund.approved.test",
                    "payload": {
                        "refundId": "$refund.refundId",
                        "approvedAmount": "$approvedAmount",
                    },
                    "delivery": "outbox",
                    "idempotencyKey": "$refund.refundId:$action.id",
                }
            ],
        },
        {
            "apiName": "ApproveShipmentQuorum",
            "displayName": "Approve shipment with two approvers",
            "description": "Deliver a shipment after two human approvals.",
            "status": "active",
            "parameters": [
                {
                    "name": "shipment",
                    "displayName": "Shipment",
                    "dataType": {"type": "objectRef", "objectType": "Shipment"},
                    "required": True,
                }
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$shipment",
                    "assignments": {"status": "delivered"},
                }
            ],
            "permissions": {"execute": {"roles": ["logistics-operator"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {
                    "requiresHumanApproval": True,
                    "approval": {
                        "roles": ["logistics-approver"],
                        "quorum": 2,
                        "timeout": "PT24H",
                    },
                },
            },
        },
        {
            "apiName": "ApproveRefundTwoStage",
            "displayName": "Approve refund with two serial stages",
            "description": "Finance review followed by director approval.",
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
                },
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved", "approvedAmount": "$approvedAmount"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "audit": {"enabled": True},
            "governance": {
                "riskTier": "high",
                "autonomy": {
                    "requiresHumanApproval": True,
                    "approval": {
                        "stages": [
                            {
                                "name": "财务复核",
                                "roles": ["finance-approver"],
                                "quorum": 1,
                                "timeout": "PT24H",
                            },
                            {
                                "name": "总监审批",
                                "roles": ["finance-director"],
                                "quorum": 1,
                                "timeout": "PT12H",
                            },
                        ]
                    },
                },
            },
        },
    ]


def _compensation_actions() -> list[dict[str, Any]]:
    refund_parameter = {
        "name": "refund",
        "displayName": "Refund",
        "dataType": {"type": "objectRef", "objectType": "Refund"},
        "required": True,
    }
    reason_parameter = {
        "name": "reason",
        "displayName": "Reason",
        "dataType": {"type": "string"},
        "required": True,
        "validation": {
            "engine": "cel",
            "expression": "size(reason) >= 10",
            "message": "Reason must be at least 10 characters.",
        },
    }
    return [
        {
            "apiName": "CompCharge",
            "displayName": "Charge refund",
            "description": "Approve a refund and declare a manual reversal.",
            "status": "active",
            "parameters": [refund_parameter, reason_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved", "decisionNotes": "$reason"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "audit": {"enabled": True},
            "governance": {
                "riskTier": "high",
                "autonomy": {"requiresHumanApproval": False},
                "compensation": {
                    "action": "CompReverse",
                    "window": "PT24H",
                    "mode": "manual",
                },
            },
        },
        {
            "apiName": "CompReverse",
            "displayName": "Reverse refund",
            "description": "Reverse an approved refund as compensation.",
            "status": "active",
            "parameters": [refund_parameter, reason_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "reversed", "decisionNotes": "$reason"},
                }
            ],
            "sideEffects": [
                {
                    "type": "event",
                    "topic": "retail.refund.compensated.test",
                    "payload": {
                        "refundId": "$refund.refundId",
                        "reason": "$reason",
                    },
                    "delivery": "outbox",
                    "idempotencyKey": "$refund.refundId:$action.id",
                }
            ],
            "permissions": {"execute": {"roles": ["finance-controller"]}},
            "audit": {"enabled": True},
            "governance": {
                "riskTier": "critical",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
        {
            "apiName": "CompChargeAuto",
            "displayName": "Charge refund automatically reversible",
            "description": "Approve a refund with automatic compensation.",
            "status": "active",
            "parameters": [refund_parameter, reason_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved", "decisionNotes": "$reason"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
                "compensation": {
                    "action": "CompReverseAuto",
                    "window": "P1D",
                    "mode": "automatic",
                },
            },
        },
        {
            "apiName": "CompReverseAuto",
            "displayName": "Reverse refund automatically",
            "description": "Automatic compensation action for CompChargeAuto.",
            "status": "active",
            "parameters": [
                refund_parameter,
                {
                    "name": "reason",
                    "displayName": "Reason",
                    "dataType": {"type": "string"},
                    "required": False,
                },
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "reversed"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-controller"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
        {
            "apiName": "CompChargeWindowed",
            "displayName": "Charge refund with a short window",
            "description": "Approve a refund that can only be compensated briefly.",
            "status": "active",
            "parameters": [refund_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
                "compensation": {
                    "action": "CompReverseWindowed",
                    "window": "PT1S",
                    "mode": "automatic",
                },
            },
        },
        {
            "apiName": "CompReverseWindowed",
            "displayName": "Reverse a windowed refund",
            "description": "Compensation action for CompChargeWindowed.",
            "status": "active",
            "parameters": [refund_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "reversed"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-controller"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
            },
        },
        {
            "apiName": "CompChargeApproval",
            "displayName": "Charge refund with approval-based compensation",
            "description": "Approve a refund whose reversal needs another approval.",
            "status": "active",
            "parameters": [refund_parameter, reason_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved", "decisionNotes": "$reason"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-approver"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {"requiresHumanApproval": False},
                "compensation": {
                    "action": "CompReverseApproval",
                    "window": "P7D",
                    "mode": "manual",
                },
            },
        },
        {
            "apiName": "CompReverseApproval",
            "displayName": "Reverse refund with approval",
            "description": "Compensation action that requires human approval.",
            "status": "active",
            "parameters": [refund_parameter, reason_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "reversed", "decisionNotes": "$reason"},
                }
            ],
            "permissions": {"execute": {"roles": ["finance-controller"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {
                    "requiresHumanApproval": True,
                    "approval": {
                        "roles": ["finance-controller"],
                        "quorum": 1,
                        "timeout": "PT24H",
                    },
                },
            },
        },
        {
            "apiName": "CompChargeIrreversible",
            "displayName": "Charge refund irreversibly",
            "description": "Approve a refund without any compensation action.",
            "status": "active",
            "parameters": [refund_parameter],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$refund",
                    "assignments": {"status": "approved"},
                }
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


def _side_effect_events(
    session: Session, project_id: uuid.UUID, topic: str
) -> list[OutboxEvent]:
    return list(
        session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.project_id == project_id,
                OutboxEvent.topic == topic,
            )
        )
    )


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
            "requiredUsers": [],
            "quorum": 1,
            "timeout": "PT24H",
            "stageCount": 1,
            "stages": [
                {
                    "name": "审批",
                    "requiredRoles": ["finance-approver"],
                    "requiredGroups": [],
                    "requiredUsers": [],
                    "quorum": 1,
                    "timeout": "PT24H",
                }
            ],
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
                "principalGroups": [],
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
            _shipment_parameters(status="planned"),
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
            _shipment_parameters(status="planned"),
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


def test_execute_writes_one_outbox_event_per_side_effect(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        execution = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="shipment-outbox-1",
        )
    assert execution.status == "succeeded"
    assert execution.result is not None
    assert execution.result["sideEffects"] == [
        {
            "index": 0,
            "type": "event",
            "delivery": "outbox",
            "topic": "retail.shipment.status_changed",
            "idempotencyKey": f"SH-1:{execution.id}",
            "outboxEventId": execution.result["sideEffects"][0]["outboxEventId"],
        }
    ]

    with _session() as session:
        events = _side_effect_events(
            session,
            project_context.project_id,
            "retail.shipment.status_changed",
        )
        assert len(events) == 1
        event = events[0]
        assert event.status == "pending"
        assert event.attempts == 0
        assert event.idempotency_key == f"SH-1:{execution.id}"
        assert event.payload == {
            "shipmentId": "SH-1",
            "from": "planned",
            "to": "in_transit",
        }
        assert str(event.id) == execution.result["sideEffects"][0]["outboxEventId"]

    with _session() as session:
        replay = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="shipment-outbox-1",
        )
    assert replay.id == execution.id

    with pytest.raises(ActionCriterionFailed), _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(status="planned"),
            project_context.principal,
            idempotency_key="shipment-outbox-bad-1",
        )

    with _session() as session:
        assert (
            len(
                _side_effect_events(
                    session,
                    project_context.project_id,
                    "retail.shipment.status_changed",
                )
            )
            == 1
        )


def test_postgres_writeback_binding_resolves_connection_and_values(
    project_context: ProjectContext,
) -> None:
    connection_name = f"erp-writeback-{project_context.project_id.hex[:8]}"
    with _session() as session:
        session.add(
            Connection(
                tenant_id=project_context.tenant_id,
                project_id=project_context.project_id,
                name=connection_name,
                type="postgresql",
                config_json={"dsn": "postgresql+psycopg://example.invalid/erp"},
                status="active",
            )
        )
        session.commit()
        connection_id = session.scalar(
            select(Connection.id).where(Connection.name == connection_name)
        )
    assert connection_id is not None

    def action(api_name: str, target_connection: str) -> dict[str, Any]:
        return {
            "apiName": api_name,
            "displayName": api_name,
            "description": "Write a shipment release to ERP.",
            "status": "active",
            "parameters": [
                {
                    "name": "shipment",
                    "displayName": "Shipment",
                    "dataType": {"type": "objectRef", "objectType": "Shipment"},
                    "required": True,
                },
                {
                    "name": "newStatus",
                    "displayName": "New status",
                    "dataType": {"type": "string"},
                    "required": True,
                },
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$shipment",
                    "assignments": {"status": "$newStatus"},
                }
            ],
            "sideEffects": [
                {
                    "type": "postgres",
                    "connection": target_connection,
                    "operation": "upsert",
                    "schema": "public",
                    "table": "shipment_writeback",
                    "keys": ["shipment_id"],
                    "idempotencyColumn": "idempotency_key",
                    "values": {
                        "shipment_id": "$shipment.shipmentId",
                        "status": "$newStatus",
                    },
                    "delivery": "outbox",
                    "idempotencyKey": "$shipment.shipmentId:erp:$action.id",
                }
            ],
            "permissions": {"execute": {"roles": ["operator"]}},
        }

    _publish_actions(
        project_context.project_id,
        project_context.principal,
        [
            action("WriteShipmentToErp", connection_name),
            action("WriteShipmentToMissingErp", "missing-writeback"),
        ],
    )
    parameters = {
        "shipment": {"objectType": "Shipment", "primaryKey": "SH-1"},
        "newStatus": "in_transit",
    }

    with _session() as session:
        execution = ActionService(session).execute(
            project_context.project_id,
            "WriteShipmentToErp",
            parameters,
            project_context.principal,
            idempotency_key="shipment-postgres-writeback-1",
        )
        events = _side_effect_events(
            session,
            project_context.project_id,
            "postgres.shipment_writeback",
        )

    assert execution.result is not None
    side_effect = execution.result["sideEffects"][0]
    assert side_effect["type"] == "postgres"
    assert side_effect["delivery"] == "outbox"
    assert len(events) == 1
    event = events[0]
    assert event.status == "pending"
    assert event.payload["type"] == "postgres"
    assert event.payload["connectionId"] == str(connection_id)
    assert event.payload["operation"] == "upsert"
    assert event.payload["schema"] == "public"
    assert event.payload["table"] == "shipment_writeback"
    assert event.payload["keys"] == ["shipment_id"]
    assert event.payload["idempotencyColumn"] == "idempotency_key"
    assert event.payload["values"] == {
        "shipment_id": "SH-1",
        "status": "in_transit",
    }

    with pytest.raises(ActionValidationFailed) as exc_info, _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "WriteShipmentToMissingErp",
            parameters,
            project_context.principal,
            idempotency_key="shipment-postgres-writeback-missing-1",
        )
    assert exc_info.value.details[0]["path"] == "sideEffects[0]"
    assert "connection not found" in exc_info.value.details[0]["message"]


def test_execution_outbox_events_follow_side_effect_order(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        service = ActionService(session)
        execution = service.execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="shipment-outbox-list-1",
        )
        events = service.list_execution_outbox_events(
            project_context.project_id,
            execution.id,
            project_context.principal,
        )

    assert execution.result is not None
    side_effects = execution.result["sideEffects"]
    assert len(events) == len(side_effects) == 1
    assert str(events[0].id) == side_effects[0]["outboxEventId"]
    assert events[0].topic == "retail.shipment.status_changed"
    assert events[0].status == "pending"
    assert events[0].attempts == 0


def test_approval_runs_after_quorum_and_writes_once(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    approver = _principal(project_context.tenant_id, "e3-finance-approver")

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-approval-1",
        )
    assert pending.status == "pending_approval"
    assert pending.approval is not None
    assert pending.approval.status == "pending"
    assert pending.approval.approval_count == 0
    assert pending.approval.requested_by == project_context.principal.subject
    assert pending.requested_by == project_context.principal.subject

    with _session() as session:
        inbox = ActionService(session).list_approval_inbox(
            project_context.project_id, approver
        )
    assert inbox.total == 1
    assert inbox.items[0].id == pending.id

    with pytest.raises(SelfApprovalForbidden), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            project_context.principal,
            comment="self",
        )

    with _session() as session:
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
        assert (
            _side_effect_events(
                session,
                project_context.project_id,
                "retail.refund.approved.test",
            )
            == []
        )

    with _session() as session:
        done = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            approver,
            comment="approved by finance",
        )
    assert done.id == pending.id
    assert done.status == "succeeded"
    assert done.approval is not None
    assert done.approval.status == "approved"
    assert done.approval.approval_count == 1
    assert done.result is not None
    assert [rule["type"] for rule in done.result["rules"]] == ["modifyObject"]

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "approved"
        assert refund.data["decisionNotes"] == "approved by finance"
        assert refund.data["approvedAmount"] == {
            "amount": 50.0,
            "currency": "CNY",
        }
        assert refund.revision == 2

        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == pending.id)
        )
        assert approval is not None
        assert approval.status == "approved"
        assert approval.approval_count == 1
        assert approval.decided_at is not None

        votes = list(
            session.scalars(
                select(ActionApprovalVote).where(
                    ActionApprovalVote.approval_id == approval.id
                )
            )
        )
        assert len(votes) == 1
        assert votes[0].voter_subject == approver.subject
        assert votes[0].decision == "approve"
        assert votes[0].comment == "approved by finance"

        events = _side_effect_events(
            session,
            project_context.project_id,
            "retail.refund.approved.test",
        )
        assert len(events) == 1
        assert events[0].idempotency_key == f"RF-1:{pending.id}"
        assert events[0].payload == {
            "refundId": "RF-1",
            "approvedAmount": {"amount": 50.0, "currency": "CNY"},
        }

        audits = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.resource_id == str(pending.id)
                )
            )
        )
        assert {audit.event_type for audit in audits} == {
            "action.requested",
            "action.approved",
            "action.succeeded",
        }
        assert set(done.audit_event_ids) == {str(audit.id) for audit in audits} | {
            str(
                session.scalar(
                    select(AuditEvent.id).where(
                        AuditEvent.project_id == project_context.project_id,
                        AuditEvent.event_type == "object.updated",
                        AuditEvent.resource_id == str(refund.id),
                    )
                )
            )
        }

    with pytest.raises(ApprovalNotPending), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            approver,
            comment="again",
        )

    with _session() as session:
        replay = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-approval-1",
        )
        assert replay.id == pending.id
        assert replay.status == "succeeded"
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.revision == 2


def test_reject_and_cancel_do_not_write_business_data(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    _create_refund(project_context, "RF-2")
    _create_refund(project_context, "RF-3")
    approver = _principal(project_context.tenant_id, "e3-finance-approver")

    with _session() as session:
        rejected_request = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(primary_key="RF-2"),
            project_context.principal,
            idempotency_key="gated-reject-1",
        )
    assert rejected_request.status == "pending_approval"

    with pytest.raises(ActionValidationFailed), _session() as session:
        ActionService(session).reject_execution(
            project_context.project_id,
            rejected_request.id,
            approver,
        )

    with _session() as session:
        rejected = ActionService(session).reject_execution(
            project_context.project_id,
            rejected_request.id,
            approver,
            comment="amount does not match",
        )
    assert rejected.status == "rejected"
    assert rejected.approval is not None
    assert rejected.approval.status == "rejected"

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-2",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"
        assert refund.revision == 1
        assert (
            _side_effect_events(
                session,
                project_context.project_id,
                "retail.refund.approved.test",
            )
            == []
        )
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.resource_id == str(rejected_request.id),
                AuditEvent.event_type == "action.rejected",
            )
        )
        assert audit is not None
        assert audit.after is not None
        assert audit.after["comment"] == "amount does not match"

    with pytest.raises(ApprovalNotPending), _session() as session:
        ActionService(session).reject_execution(
            project_context.project_id,
            rejected_request.id,
            approver,
            comment="again",
        )

    with _session() as session:
        cancelled_request = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(primary_key="RF-3"),
            project_context.principal,
            idempotency_key="gated-cancel-1",
        )
    assert cancelled_request.status == "pending_approval"

    with pytest.raises(ActionCancellationForbidden), _session() as session:
        ActionService(session).cancel_execution(
            project_context.project_id,
            cancelled_request.id,
            approver,
        )

    with _session() as session:
        cancelled = ActionService(session).cancel_execution(
            project_context.project_id,
            cancelled_request.id,
            project_context.principal,
            comment="no longer needed",
        )
    assert cancelled.status == "cancelled"
    assert cancelled.approval is not None
    assert cancelled.approval.status == "cancelled"

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-3",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"
        assert refund.revision == 1
        assert (
            _side_effect_events(
                session,
                project_context.project_id,
                "retail.refund.approved.test",
            )
            == []
        )
        inbox = ActionService(session).list_approval_inbox(
            project_context.project_id, approver
        )
        assert inbox.total == 0


def test_approval_quorum_requires_two_distinct_votes(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    first = _principal(project_context.tenant_id, "e3-quorum-a")
    second = _principal(project_context.tenant_id, "e3-quorum-b")

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveShipmentQuorum",
            {"shipment": {"objectType": "Shipment", "primaryKey": "SH-1"}},
            project_context.principal,
            idempotency_key="quorum-1",
        )
    assert pending.status == "pending_approval"
    assert pending.approval is not None
    assert pending.approval.quorum == 2

    with _session() as session:
        after_first = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            first,
        )
    assert after_first.status == "pending_approval"
    assert after_first.approval is not None
    assert after_first.approval.approval_count == 1
    # §9.54：投票明细透出——第一票可见（voter/决定），timeout 声明原样保留。
    assert len(after_first.approval.votes) == 1
    first_vote = after_first.approval.votes[0]
    assert first_vote.voter_subject == "e3-quorum-a"
    assert first_vote.decision == "approve"
    assert after_first.approval.timeout == "PT24H"

    with _session() as session:
        shipment = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert shipment is not None
        assert shipment.data["status"] == "planned"

    with pytest.raises(ApprovalNotPending), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            first,
        )

    with _session() as session:
        after_second = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            second,
            comment="second approval",
        )
    assert after_second.status == "succeeded"
    assert after_second.approval is not None
    assert after_second.approval.status == "approved"
    assert after_second.approval.approval_count == 2
    # 两票都可见，顺序按投票时间；第二票带意见。
    assert [vote.voter_subject for vote in after_second.approval.votes] == [
        "e3-quorum-a",
        "e3-quorum-b",
    ]
    assert all(vote.decision == "approve" for vote in after_second.approval.votes)
    assert after_second.approval.votes[1].comment == "second approval"

    with _session() as session:
        shipment = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.object_type == "Shipment",
                ObjectRecord.primary_key == "SH-1",
            )
        )
        assert shipment is not None
        assert shipment.data["status"] == "delivered"
        assert shipment.revision == 2


def test_unauthorized_user_cannot_see_or_decide_approval(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    outsider = Principal(
        subject="e3-outsider",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OPERATOR}),
        tenant_id=project_context.tenant_id,
        is_development=True,
    )

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-outsider-1",
        )
    assert pending.status == "pending_approval"

    with _session() as session:
        inbox = ActionService(session).list_approval_inbox(
            project_context.project_id, outsider
        )
    assert inbox.total == 0

    with pytest.raises(ActionApprovalPermissionDenied), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            outsider,
            comment="not my role",
        )

    with _session() as session:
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


def test_execute_replay_resumes_approved_execution_once(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-recovery-1",
        )
    assert pending.status == "pending_approval"

    # Simulate a crash after the quorum commit but before the claim/run step.
    with _session() as session:
        execution = session.get(ActionExecution, pending.id)
        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == pending.id)
        )
        assert execution is not None
        assert approval is not None
        execution.status = "approved"
        approval.status = "approved"
        approval.approval_count = 1
        session.commit()

    with _session() as session:
        resumed = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-recovery-1",
        )
    assert resumed.id == pending.id
    assert resumed.status == "succeeded"

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "approved"
        assert refund.revision == 2
        assert (
            len(
                _side_effect_events(
                    session,
                    project_context.project_id,
                    "retail.refund.approved.test",
                )
            )
            == 1
        )

    with _session() as session:
        replay = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="gated-recovery-1",
        )
    assert replay.id == pending.id
    assert replay.status == "succeeded"

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.revision == 2


def test_execution_log_lists_filters_and_details(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        success = ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            project_context.principal,
            idempotency_key="execution-log-success",
        )
    assert success.status == "succeeded"

    with pytest.raises(ActionCriterionFailed), _session() as session:
        ActionService(session).execute(
            project_context.project_id,
            "UpdateShipmentStatus",
            _shipment_parameters(status="planned"),
            project_context.principal,
            idempotency_key="execution-log-failure",
        )

    with _session() as session:
        service = ActionService(session)
        page = service.list_executions(project_context.project_id, project_context.principal)
        assert page.total == 2
        assert page.limit == 50
        assert page.offset == 0
        assert page.items[0].status == "failed"
        assert page.items[1].id == success.id

        by_status = service.list_executions(
            project_context.project_id,
            project_context.principal,
            status="succeeded",
        )
        assert by_status.total == 1
        assert by_status.items[0].id == success.id

        by_type = service.list_executions(
            project_context.project_id,
            project_context.principal,
            action_type="UpdateShipmentStatus",
        )
        assert by_type.total == 2
        no_type = service.list_executions(
            project_context.project_id,
            project_context.principal,
            action_type="ApproveRefund",
        )
        assert no_type.total == 0

        by_actor = service.list_executions(
            project_context.project_id,
            project_context.principal,
            actor=project_context.principal.subject,
        )
        assert by_actor.total == 2
        other_actor = service.list_executions(
            project_context.project_id,
            project_context.principal,
            actor="someone-else",
        )
        assert other_actor.total == 0

        by_target = service.list_executions(
            project_context.project_id,
            project_context.principal,
            target_object_type="Shipment",
            target_primary_key="SH-1",
        )
        assert by_target.total == 2

        now = datetime.now(UTC)
        future = service.list_executions(
            project_context.project_id,
            project_context.principal,
            created_from=now + timedelta(minutes=1),
        )
        assert future.total == 0
        bounded = service.list_executions(
            project_context.project_id,
            project_context.principal,
            created_to=now + timedelta(minutes=1),
        )
        assert bounded.total == 2

        first = service.list_executions(
            project_context.project_id,
            project_context.principal,
            limit=1,
            offset=0,
        )
        second = service.list_executions(
            project_context.project_id,
            project_context.principal,
            limit=1,
            offset=1,
        )
        assert len(first.items) == 1
        assert len(second.items) == 1
        assert first.items[0].id != second.items[0].id

        detail = service.get_execution(
            project_context.project_id,
            success.id,
            project_context.principal,
        )
        assert detail.id == success.id
        assert detail.target is not None
        assert detail.target.primary_key == "SH-1"
        assert detail.result is not None
        assert detail.result["sideEffects"][0]["topic"] == "retail.shipment.status_changed"

        viewer = Principal(
            subject="e3-viewer",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.VIEWER}),
            tenant_id=project_context.tenant_id,
            is_development=True,
        )
        assert (
            service.list_executions(project_context.project_id, viewer).total == 2
        )

        with pytest.raises(ActionExecutionNotFound):
            service.get_execution(
                project_context.project_id,
                uuid.uuid4(),
                project_context.principal,
            )

        with pytest.raises(ActionValidationFailed):
            service.list_executions(
                project_context.project_id,
                project_context.principal,
                status="not-a-status",
            )


def _compensation_parameters() -> dict[str, Any]:
    return {
        "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
        "reason": "approved by finance",
    }


def _compensable_context(project_context: ProjectContext) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _compensation_actions(),
    )


def _charge(project_context: ProjectContext, key: str) -> Any:
    with _session() as session:
        return ActionService(session).execute(
            project_context.project_id,
            "CompCharge",
            _compensation_parameters(),
            project_context.principal,
            idempotency_key=key,
        )


def test_compensation_emits_external_side_effect_withdrawal(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        [
            {
                "apiName": "WithdrawCharge",
                "displayName": "Charge with external side effect",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "Refund",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"status": "approved"},
                    }
                ],
                "sideEffects": [
                    {
                        "type": "event",
                        "topic": "retail.charge.captured.test",
                        "payload": {"refundId": "$refund.refundId"},
                        "delivery": "outbox",
                        "idempotencyKey": "withdraw-charge:$refund.refundId",
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
                "governance": {
                    "compensation": {"action": "WithdrawReverse", "mode": "manual"}
                },
            },
            {
                "apiName": "WithdrawReverse",
                "displayName": "Reverse charge",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "Refund",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"status": "reversed"},
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
                "governance": {"riskTier": "low"},
            },
        ],
    )
    with _session() as session:
        original = ActionService(session).execute(
            project_context.project_id,
            "WithdrawCharge",
            {"refund": {"objectType": "Refund", "primaryKey": "RF-1"}},
            project_context.principal,
            idempotency_key="withdraw-charge-1",
        )
    assert original.status == "succeeded"
    original_event = original.result["sideEffects"][0]["outboxEventId"]

    with _session() as session:
        compensation = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="withdraw-reverse-1",
            reason="customer returned the item",
        )
        assert compensation.status == "succeeded"
        withdrawals = [
            event
            for event in session.scalars(
                select(OutboxEvent).where(
                    OutboxEvent.project_id == project_context.project_id,
                    OutboxEvent.topic == "retail.charge.captured.test.withdraw",
                )
            ).all()
        ]
        assert len(withdrawals) == 1
        assert withdrawals[0].payload["op"] == "withdraw"
        assert withdrawals[0].payload["originalEventId"] == original_event
        assert withdrawals[0].idempotency_key == f"withdraw:{original_event}"

        # Re-running compensation reuses the same execution and does not duplicate.
        ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="withdraw-reverse-1",
            reason="customer returned the item",
        )
        assert (
            len(
                session.scalars(
                    select(OutboxEvent).where(
                        OutboxEvent.project_id == project_context.project_id,
                        OutboxEvent.topic == "retail.charge.captured.test.withdraw",
                    )
                ).all()
            )
            == 1
        )


def test_compensation_executes_linked_action_with_audit_and_outbox(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)

    with _session() as session:
        contract = ActionService(session).get_contract(
            project_context.project_id, "CompCharge", project_context.principal
        )
    assert contract.compensation == {
        "action": "CompReverse",
        "window": "PT24H",
        "mode": "manual",
    }
    assert contract.to_dict()["compensation"] == contract.compensation

    original = _charge(project_context, "comp-charge-1")
    assert original.status == "succeeded"
    assert original.compensated_by_execution_id is None

    with _session() as session:
        compensation = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {"reason": "customer returned the item"},
            project_context.principal,
            idempotency_key="comp-reverse-1",
            reason="customer returned the item",
        )
    assert compensation.status == "succeeded"
    assert compensation.action_type == "CompReverse"
    assert compensation.compensates_execution_id == original.id
    assert compensation.compensation_reason == "customer returned the item"
    # Original parameters seed the compensation input; objectRef is retained.
    assert compensation.parameters["refund"] == {
        "objectType": "Refund",
        "primaryKey": "RF-1",
    }
    assert compensation.parameters["reason"] == "customer returned the item"

    with _session() as session:
        service = ActionService(session)
        source = service.get_execution(
            project_context.project_id, original.id, project_context.principal
        )
        assert source.compensated_by_execution_id == compensation.id
        linked = session.get(ActionExecution, source.compensated_by_execution_id)
        assert linked is not None
        assert linked.compensates_execution_id == original.id

        compensated_events = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "action.compensated",
                    AuditEvent.resource_id == str(original.id),
                )
            )
        )
        assert len(compensated_events) == 1
        assert compensated_events[0].after["compensationExecutionId"] == str(
            compensation.id
        )
        assert compensated_events[0].after["reason"] == "customer returned the item"
        assert str(compensated_events[0].id) in source.audit_event_ids

        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "reversed"

        events = _side_effect_events(
            session,
            project_context.project_id,
            "retail.refund.compensated.test",
        )
        assert len(events) == 1
        assert events[0].payload["refundId"] == "RF-1"
        assert events[0].payload["reason"] == "customer returned the item"


def test_compensation_replay_is_idempotent(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    original = _charge(project_context, "comp-charge-replay")

    with _session() as session:
        first = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {"reason": "customer returned the item"},
            project_context.principal,
            idempotency_key="comp-reverse-replay",
            reason="customer returned the item",
        )
    with _session() as session:
        replay = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {"reason": "customer returned the item"},
            project_context.principal,
            idempotency_key="comp-reverse-replay",
            reason="customer returned the item",
        )
    assert replay.id == first.id

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ActionExecution)
                .where(ActionExecution.compensates_execution_id == original.id)
            )
            == 1
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.project_id == project_context.project_id)
                .where(OutboxEvent.topic == "retail.refund.compensated.test")
            )
            == 1
        )


def test_manual_compensation_requires_a_reason(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    original = _charge(project_context, "comp-charge-reason")

    for key, reason in (("comp-reason-missing", None), ("comp-reason-blank", "   ")):
        with pytest.raises(ActionCompensationReasonRequired), _session() as session:
            ActionService(session).compensate_execution(
                project_context.project_id,
                original.id,
                {},
                project_context.principal,
                idempotency_key=key,
                reason=reason,
            )

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ActionExecution)
                .where(ActionExecution.compensates_execution_id == original.id)
            )
            == 0
        )


def test_automatic_compensation_does_not_require_a_reason(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    with _session() as session:
        original = ActionService(session).execute(
            project_context.project_id,
            "CompChargeAuto",
            _compensation_parameters(),
            project_context.principal,
            idempotency_key="comp-charge-auto",
        )
    with _session() as session:
        compensation = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-auto",
        )
    assert compensation.status == "succeeded"
    assert compensation.action_type == "CompReverseAuto"
    assert compensation.compensation_reason is None
    assert compensation.compensates_execution_id == original.id


def test_compensation_window_is_enforced(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    with _session() as session:
        original = ActionService(session).execute(
            project_context.project_id,
            "CompChargeWindowed",
            {"refund": {"objectType": "Refund", "primaryKey": "RF-1"}},
            project_context.principal,
            idempotency_key="comp-charge-window",
        )
    with _session() as session:
        record = session.get(ActionExecution, original.id)
        assert record is not None
        record.finished_at = datetime.now(UTC) - timedelta(hours=2)
        session.commit()

    with pytest.raises(ActionCompensationWindowExpired) as error, _session() as session:
        ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-window",
        )
    assert error.value.details[0]["window"] == "PT1S"
    assert error.value.details[0]["executionId"] == str(original.id)


def test_compensation_requires_a_succeeded_original_with_a_declared_action(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    irreversible = _charge(project_context, "comp-charge-irreversible")
    with _session() as session:
        latest = ActionService(session).execute(
            project_context.project_id,
            "CompChargeIrreversible",
            {"refund": {"objectType": "Refund", "primaryKey": "RF-1"}},
            project_context.principal,
            idempotency_key="comp-charge-no-action",
        )
    assert irreversible.status == "succeeded"

    with pytest.raises(ActionCompensationUnavailable) as error, _session() as session:
        ActionService(session).compensate_execution(
            project_context.project_id,
            latest.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-none",
        )
    assert "no compensation action" in error.value.details[0]["reason"]

    # A failed original cannot be compensated either.
    with _session() as session:
        record = session.get(ActionExecution, irreversible.id)
        assert record is not None
        record.status = "failed"
        session.commit()
    with pytest.raises(ActionCompensationUnavailable) as failed, _session() as session:
        ActionService(session).compensate_execution(
            project_context.project_id,
            irreversible.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-failed",
        )
    assert "status" in failed.value.details[0]["reason"]


def test_already_compensated_execution_is_rejected(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    original = _charge(project_context, "comp-charge-twice")
    with _session() as session:
        first = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-first",
            reason="customer returned the item",
        )
    assert first.status == "succeeded"

    with pytest.raises(ActionAlreadyCompensated) as error, _session() as session:
        ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-second",
            reason="customer returned the item",
        )
    assert error.value.details[0]["compensationExecutionId"] == str(first.id)
    assert error.value.details[0]["status"] == "succeeded"


def test_compensation_that_needs_approval_audits_request_and_completion(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    with _session() as session:
        original = ActionService(session).execute(
            project_context.project_id,
            "CompChargeApproval",
            _compensation_parameters(),
            project_context.principal,
            idempotency_key="comp-charge-approval",
        )
    with _session() as session:
        pending = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-approval",
            reason="customer returned the item",
        )
    assert pending.status == "pending_approval"
    assert pending.compensates_execution_id == original.id
    assert pending.approval is not None

    with _session() as session:
        requested = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "action.compensation_requested",
                    AuditEvent.resource_id == str(original.id),
                )
            )
        )
        assert len(requested) == 1
        assert requested[0].after["compensationExecutionId"] == str(pending.id)
        assert requested[0].after["reason"] == "customer returned the item"

    approver = _principal(project_context.tenant_id, "comp-approver")
    with _session() as session:
        done = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            approver,
            comment="approved",
        )
    assert done.status == "succeeded"
    assert done.compensates_execution_id == original.id

    with _session() as session:
        compensated = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.event_type == "action.compensated",
                    AuditEvent.resource_id == str(original.id),
                )
            )
        )
        assert len(compensated) == 1
        assert compensated[0].after["status"] == "succeeded"

    with pytest.raises(ActionAlreadyCompensated), _session() as session:
        ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {},
            project_context.principal,
            idempotency_key="comp-reverse-approval-second",
            reason="customer returned the item",
        )


def _timeout_action(timeout: str) -> list[dict[str, Any]]:
    return [
        {
            "apiName": "ExpireShipment",
            "displayName": "Ship after timed approval",
            "description": "Deliver a shipment after a human approval that can time out.",
            "status": "active",
            "parameters": [
                {
                    "name": "shipment",
                    "displayName": "Shipment",
                    "dataType": {"type": "objectRef", "objectType": "Shipment"},
                    "required": True,
                }
            ],
            "rules": [
                {
                    "type": "modifyObject",
                    "object": "$shipment",
                    "assignments": {"status": "delivered"},
                }
            ],
            "permissions": {"execute": {"roles": ["logistics-operator"]}},
            "governance": {
                "riskTier": "medium",
                "autonomy": {
                    "requiresHumanApproval": True,
                    "approval": {
                        "roles": ["logistics-approver"],
                        "quorum": 1,
                        "timeout": timeout,
                    },
                },
            },
        }
    ]


def test_expired_approval_auto_cancelled_by_sweep(
    project_context: ProjectContext,
) -> None:
    """§9.57：timeout 窗口过后，worker sweep 自动取消 pending 审批。"""

    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _timeout_action("PT1S"),
    )
    approver = _principal(project_context.tenant_id, "e3-timeout-approver")

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ExpireShipment",
            {"shipment": {"objectType": "Shipment", "primaryKey": "SH-1"}},
            project_context.principal,
            idempotency_key="timeout-1",
        )
    assert pending.status == "pending_approval"
    assert pending.approval is not None
    assert pending.approval.timeout == "PT1S"

    # 未到期：sweep 不动它。
    with _session() as session:
        assert ActionService(session).cancel_expired_approvals() == []
    with _session() as session:
        service = ActionService(session)
        inbox = service.list_approval_inbox(project_context.project_id, approver)
        assert inbox.total == 1

    time.sleep(1.2)

    with _session() as session:
        cancelled = ActionService(session).cancel_expired_approvals()
    assert cancelled == [pending.id]

    with _session() as session:
        execution = session.get(ActionExecution, pending.id)
        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == pending.id)
        )
        assert execution is not None and approval is not None
        assert execution.status == "cancelled"
        assert execution.finished_at is not None
        assert approval.status == "cancelled"
        assert approval.decided_at is not None
        audit = session.scalar(
            select(AuditEvent)
            .where(AuditEvent.event_type == "action.cancelled")
            .where(AuditEvent.resource_id == str(pending.id))
            .order_by(AuditEvent.created_at.desc())
        )
        assert audit is not None
        assert audit.actor_type == "system"
        assert audit.event_metadata.get("auto") is True
        assert audit.after.get("decision") == "cancel"

    # 取消后不可再投票，收件箱清空。
    with pytest.raises(ApprovalNotPending), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            approver,
        )
    with _session() as session:
        inbox = ActionService(session).list_approval_inbox(
            project_context.project_id, approver
        )
        assert inbox.total == 0

    # 再次 sweep：已取消的不再重复处理。
    with _session() as session:
        assert ActionService(session).cancel_expired_approvals() == []


def test_sweep_skips_approvals_without_timeout(
    project_context: ProjectContext,
) -> None:
    """§9.57：无 timeout 声明的审批永不自动取消。"""

    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefund",
            _parameters(),
            project_context.principal,
            idempotency_key="no-timeout-1",
        )
    assert pending.status == "pending_approval"

    with _session() as session:
        assert ActionService(session).cancel_expired_approvals() == []
    with _session() as session:
        execution = session.get(ActionExecution, pending.id)
        assert execution is not None
        assert execution.status == "pending_approval"


def test_serial_approval_advances_stage_and_runs_after_final(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    finance = _principal(project_context.tenant_id, "stage-finance")
    director = _principal(project_context.tenant_id, "stage-director")

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundTwoStage",
            _parameters(),
            project_context.principal,
            idempotency_key="serial-approval-1",
        )
    assert pending.status == "pending_approval"
    assert pending.approval is not None
    assert pending.approval.current_stage == 0
    assert pending.approval.stage_count == 2
    assert pending.approval.quorum == 1
    assert pending.approval.required_roles == ("finance-approver",)
    assert [stage.name for stage in pending.approval.stages] == ["财务复核", "总监审批"]
    assert [stage.status for stage in pending.approval.stages] == ["pending", "waiting"]

    with _session() as session:
        after_first = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            finance,
            comment="finance ok",
        )
    assert after_first.status == "pending_approval"
    assert after_first.approval is not None
    assert after_first.approval.current_stage == 1
    assert after_first.approval.approval_count == 0
    assert after_first.approval.required_roles == ("finance-director",)
    assert after_first.approval.timeout == "PT12H"
    assert [stage.status for stage in after_first.approval.stages] == ["approved", "pending"]
    assert len(after_first.approval.votes) == 1
    assert after_first.approval.votes[0].stage_index == 0
    assert after_first.approval.votes[0].stage_name == "财务复核"

    with _session() as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.resource_id == str(pending.id),
                AuditEvent.event_type == "action.approval.stage_advanced",
            )
        )
        assert audit is not None
        assert audit.event_metadata["stageIndex"] == 0
        assert audit.after["stageIndex"] == 1

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"

    with _session() as session:
        done = ActionService(session).approve_execution(
            project_context.project_id,
            pending.id,
            director,
            comment="director ok",
        )
    assert done.status == "succeeded"
    assert done.approval is not None
    assert done.approval.status == "approved"
    assert done.approval.current_stage == 1
    assert [stage.status for stage in done.approval.stages] == ["approved", "approved"]
    assert [vote.stage_index for vote in done.approval.votes] == [0, 1]
    assert [vote.stage_name for vote in done.approval.votes] == ["财务复核", "总监审批"]

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "approved"


def test_serial_approval_reject_in_second_stage_stops_execution(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    finance = _principal(project_context.tenant_id, "stage-finance-reject")
    director = _principal(project_context.tenant_id, "stage-director-reject")
    _create_refund(project_context, "RF-SR")

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundTwoStage",
            _parameters(primary_key="RF-SR"),
            project_context.principal,
            idempotency_key="serial-approval-reject",
        )

    with _session() as session:
        after_first = ActionService(session).approve_execution(
            project_context.project_id, pending.id, finance
        )
    assert after_first.status == "pending_approval"

    with _session() as session:
        rejected = ActionService(session).reject_execution(
            project_context.project_id,
            pending.id,
            director,
            comment="budget not available",
        )
    assert rejected.status == "rejected"
    assert rejected.approval is not None
    assert rejected.approval.status == "rejected"
    assert [stage.status for stage in rejected.approval.stages] == ["approved", "rejected"]
    assert [vote.stage_index for vote in rejected.approval.votes] == [0, 1]

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-SR",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"


def test_approval_sla_reminder_then_escalation_are_emitted_once(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
            idempotency_key="approval-sla-1",
        )
    assert pending.status == "pending_approval"

    # 20h of a 24h window: past the reminder ratio but below escalation.
    with _session() as session:
        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == pending.id)
        )
        assert approval is not None
        approval.stage_started_at = datetime.now(UTC) - timedelta(hours=20)
        session.commit()

    with _session() as session:
        first = ActionService(session).sweep_approval_sla()
    assert pending.id in first.reminded
    assert first.escalated == ()

    with _session() as session:
        view = ActionService(session).get_execution(
            project_context.project_id, pending.id, project_context.principal
        )
        assert view.approval is not None
        assert view.approval.stage_reminded_at is not None
        assert view.approval.stage_escalated_at is None
        kinds = {
            row.kind
            for row in session.scalars(select(Notification).where(Notification.tenant_id == project_context.tenant_id))
        }
        assert KIND_APPROVAL_REMINDER in kinds
        assert KIND_APPROVAL_ESCALATED not in kinds

    with _session() as session:
        repeat = ActionService(session).sweep_approval_sla()
    assert repeat.reminded == ()
    assert repeat.escalated == ()

    # 23h of 24h: escalation is due and must not be duplicated either.
    with _session() as session:
        approval = session.scalar(
            select(ActionApproval).where(ActionApproval.execution_id == pending.id)
        )
        assert approval is not None
        approval.stage_started_at = datetime.now(UTC) - timedelta(hours=23)
        session.commit()

    with _session() as session:
        second = ActionService(session).sweep_approval_sla()
    assert pending.id in second.escalated
    assert second.reminded == ()

    with _session() as session:
        view = ActionService(session).get_execution(
            project_context.project_id, pending.id, project_context.principal
        )
        assert view.approval is not None
        assert view.approval.stage_escalated_at is not None
        kinds = {
            row.kind
            for row in session.scalars(select(Notification).where(Notification.tenant_id == project_context.tenant_id))
        }
        assert KIND_APPROVAL_ESCALATED in kinds
        events = {
            row.event_type
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.resource_id == str(pending.id))
            )
        }
        assert "action.approval.reminded" in events
        assert "action.approval.escalated" in events


def _delegation_user(
    project_context: ProjectContext,
    label: str,
    role: Role,
) -> tuple[User, Principal]:
    with _session() as session:
        user = User(
            email=f"delegate-{label}-{uuid.uuid4().hex[:8]}@example.com",
            display_name=label,
            status="active",
            email_verified_at=datetime.now(UTC),
        )
        session.add(user)
        session.flush()
        session.add(
            Membership(
                tenant_id=project_context.tenant_id,
                user_id=user.id,
                role=role.value,
                status="active",
            )
        )
        session.commit()
        principal = Principal(
            subject=user.email,
            actor_type=ActorType.USER,
            roles=frozenset({role}),
            tenant_id=project_context.tenant_id,
            actor_id=user.id,
        )
        return user, principal


def test_approval_delegation_allows_and_audits_proxy_decision(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    delegator, delegator_principal = _delegation_user(
        project_context, "delegator", Role.OWNER
    )
    delegate, delegate_principal = _delegation_user(
        project_context, "delegate", Role.OPERATOR
    )
    _create_refund(project_context, "RF-DLG")
    with _session() as session:
        service = ApprovalDelegationService(session)
        view = service.create_delegation(
            delegator_principal,
            project_context.tenant_id,
            to_user_id=delegate.id,
            starts_at=datetime.now(UTC) - timedelta(hours=1),
            ends_at=datetime.now(UTC) + timedelta(hours=2),
            reason="on leave",
        )
        assert view.from_user_id == delegator.id
        session.commit()

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(primary_key="RF-DLG"),
            project_context.principal,
            idempotency_key="delegation-1",
        )
    assert pending.status == "pending_approval"

    _, stranger_principal = _delegation_user(
        project_context, "stranger", Role.OPERATOR
    )
    with pytest.raises(ActionApprovalPermissionDenied), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id, pending.id, stranger_principal
        )

    with _session() as session:
        inbox = ActionService(session).list_approval_inbox(
            project_context.project_id, delegate_principal
        )
    assert inbox.total == 1
    assert inbox.items[0].id == pending.id

    with _session() as session:
        done = ActionService(session).approve_execution(
            project_context.project_id, pending.id, delegate_principal, comment="proxy ok"
        )
    assert done.status in {"approved", "succeeded"}
    assert done.approval is not None
    assert len(done.approval.votes) == 1
    assert done.approval.votes[0].voter_subject == delegate.email
    assert done.approval.votes[0].delegated_from_subject == delegator.email

    with _session() as session:
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.resource_id == str(pending.id),
                AuditEvent.event_type == "action.approved",
            )
        )
        assert audit is not None
        assert audit.event_metadata["delegatedFrom"] == delegator.email


def test_revoked_delegation_no_longer_grants_approval(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    _, delegator_principal = _delegation_user(project_context, "revoker", Role.OWNER)
    delegate, delegate_principal = _delegation_user(
        project_context, "revoked-delegate", Role.OPERATOR
    )
    _create_refund(project_context, "RF-REV")
    with _session() as session:
        service = ApprovalDelegationService(session)
        view = service.create_delegation(
            delegator_principal,
            project_context.tenant_id,
            to_user_id=delegate.id,
            starts_at=datetime.now(UTC) - timedelta(hours=1),
            ends_at=datetime.now(UTC) + timedelta(hours=1),
        )
        session.commit()
        delegation_id = view.id

    with _session() as session:
        pending = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(primary_key="RF-REV"),
            project_context.principal,
            idempotency_key="delegation-revoke-1",
        )

    with _session() as session:
        ApprovalDelegationService(session).revoke_delegation(
            delegator_principal, project_context.tenant_id, delegation_id
        )
        session.commit()

    with pytest.raises(ActionApprovalPermissionDenied), _session() as session:
        ActionService(session).approve_execution(
            project_context.project_id, pending.id, delegate_principal
        )


def test_preview_impact_simulates_writes_without_persisting(
    project_context: ProjectContext,
) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        _custom_actions(),
    )
    with _session() as session:
        executions_before = session.scalar(
            select(func.count()).select_from(ActionExecution).where(
                ActionExecution.project_id == project_context.project_id
            )
        )
        outbox_before = session.scalar(
            select(func.count()).select_from(OutboxEvent).where(
                OutboxEvent.project_id == project_context.project_id
            )
        )

    with _session() as session:
        preview = ActionService(session).test_action(
            project_context.project_id,
            "ApproveRefundGated",
            _parameters(),
            project_context.principal,
        )
    assert preview.impact is not None
    assert len(preview.impact.objects) == 1
    changed = preview.impact.objects[0]
    assert changed["operation"] == "update"
    assert changed["objectType"] == "Refund"
    assert changed["primaryKey"] == "RF-1"
    assert changed["changes"]["status"]["before"] == "pending"
    assert changed["changes"]["status"]["after"] == "approved"
    assert any(
        effect["topic"] == "retail.refund.approved.test"
        for effect in preview.impact.side_effects
    )
    assert any("人工审批" in warning for warning in preview.impact.warnings)

    with _session() as session:
        refund = session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_context.project_id,
                ObjectRecord.object_type == "Refund",
                ObjectRecord.primary_key == "RF-1",
            )
        )
        assert refund is not None
        assert refund.data["status"] == "pending"
        assert (
            session.scalar(
                select(func.count()).select_from(ActionExecution).where(
                    ActionExecution.project_id == project_context.project_id
                )
            )
            == executions_before
        )
        assert (
            session.scalar(
                select(func.count()).select_from(OutboxEvent).where(
                    OutboxEvent.project_id == project_context.project_id
                )
            )
            == outbox_before
        )


def test_execution_view_exposes_compensation_eligibility(
    project_context: ProjectContext,
) -> None:
    _compensable_context(project_context)
    original = _charge(project_context, "comp-eligibility-1")

    with _session() as session:
        view = ActionService(session).get_execution(
            project_context.project_id, original.id, project_context.principal
        )
    assert view.compensation is not None
    assert view.compensation["action"] == "CompReverse"
    assert view.compensation["window"] == "PT24H"
    assert view.compensation["mode"] == "manual"
    assert view.compensation["available"] is True
    assert view.compensation["reasonRequired"] is True
    assert view.compensation["expiredAt"] is not None

    with _session() as session:
        compensation = ActionService(session).compensate_execution(
            project_context.project_id,
            original.id,
            {"reason": "customer returned the item"},
            project_context.principal,
            idempotency_key="comp-eligibility-reverse-1",
            reason="customer returned the item",
        )
    assert compensation.status == "succeeded"

    with _session() as session:
        after = ActionService(session).get_execution(
            project_context.project_id, original.id, project_context.principal
        )
    assert after.compensated_by_execution_id == compensation.id
    assert after.compensation is not None
    assert after.compensation["available"] is False
    assert "已经发起过补偿" in after.compensation["reason"]


def test_global_search_finds_types_and_instances(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        type_result = SearchService(session).search(
            project_context.project_id, project_context.principal, "Refund"
        )
    assert any(hit.api_name == "Refund" for hit in type_result.object_types)

    with _session() as session:
        instance_result = SearchService(session).search(
            project_context.project_id, project_context.principal, "REF-1001"
        )
    assert any(
        hit.object_type == "Refund" and hit.primary_key == "RF-1"
        for hit in instance_result.objects
    )

    with _session() as session:
        empty = SearchService(session).search(
            project_context.project_id, project_context.principal, "   "
        )
    assert empty.query == ""
    assert empty.total == 0


def _publish_function_action(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack["spec"]
        spec["functions"] = [
            {
                "apiName": "markApproved",
                "displayName": "标记通过",
                "language": "cel",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                    }
                ],
                "expression": (
                    '{"type": "modifyObject", "object": refund, '
                    '"assignments": {"status": "approved"}}'
                ),
            }
        ]
        spec["actionTypes"].append(
            {
                "apiName": "ApproveRefundByFunction",
                "displayName": "函数驱动批准退款",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "function",
                        "function": "markApproved",
                        "inputs": {"refund": "$refund"},
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
            }
        )
        updated = service.put_draft(project_id, pack, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)


def _publish_staged_action(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack["spec"]
        spec["functions"] = [
            {
                "apiName": "setStagedReason",
                "displayName": "写入阶段原因",
                "language": "cel",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                    }
                ],
                "expression": (
                    '{"type": "modifyObject", "object": refund, '
                    '"assignments": {"reason": "staged reason"}}'
                ),
            },
            {
                "apiName": "deriveFromStagedReason",
                "displayName": "读取阶段原因",
                "language": "cel",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                    },
                    {
                        "name": "currentReason",
                        "displayName": "当前原因",
                        "dataType": {"type": "string"},
                    },
                ],
                "expression": (
                    '{"type": "modifyObject", "object": refund, "assignments": {"status": '
                    'currentReason == "staged reason" ? "approved" : "pending"}}'
                ),
            },
        ]
        spec["actionTypes"].append(
            {
                "apiName": "RefundStagedFlow",
                "displayName": "退款读己之写流程",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "function",
                        "function": "setStagedReason",
                        "inputs": {"refund": "$refund"},
                    },
                    {
                        "type": "function",
                        "function": "deriveFromStagedReason",
                        "inputs": {
                            "refund": "$refund",
                            "currentReason": "$staged.Refund.RF-1.reason",
                        },
                    },
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
            }
        )
        updated = service.put_draft(project_id, pack, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)


def _publish_automation(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        service = OntologyService(session)
        draft = service.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack["spec"]
        spec["actionTypes"].append(
            {
                "apiName": "ApproveRefundAutomated",
                "displayName": "自动批准退款",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"status": "approved"},
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
            }
        )
        spec["automations"] = [
            {
                "apiName": "pendingRefundApproval",
                "displayName": "待处理退款自动批准",
                "objectType": "Refund",
                "condition": {
                    "kind": "threshold",
                    "property": "status",
                    "operator": "eq",
                    "value": "pending",
                },
                "effects": [
                    {
                        "type": "action",
                        "action": "ApproveRefundAutomated",
                        "parameters": {"refund": "$object"},
                    }
                ],
            }
        ]
        updated = service.put_draft(project_id, pack, draft.revision, principal)
        service.publish(project_id, updated.revision, principal)


def test_scenario_preview_is_read_only_and_batch(project_context: ProjectContext) -> None:
    _publish_actions(
        project_context.project_id,
        project_context.principal,
        [
            {
                "apiName": "ApproveRefundSimple",
                "displayName": "批准退款",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"status": "approved"},
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
            }
        ],
    )
    with _session() as session:
        service = ScenarioService(session)
        result = service.preview(
            project_context.project_id,
            project_context.principal,
            object_type="Refund",
            action_type="ApproveRefundSimple",
            parameters={},
        )
    assert result["matched"] >= 1
    assert len(result["scenarios"]) >= 1
    assert result["scenarios"][0]["impact"] is not None

    with _session() as session:
        refund = ObjectService(session).get_object(
            project_context.project_id, "Refund", "RF-1", project_context.principal
        )
        assert refund.data["status"] == "pending"

    with _session() as session, pytest.raises(ScenarioTargetMismatch):
        ScenarioService(session).preview(
            project_context.project_id,
            project_context.principal,
            object_type="Supplier",
            action_type="ApproveRefundSimple",
            parameters={},
        )


def test_automation_submits_governed_action(project_context: ProjectContext) -> None:
    _publish_automation(project_context.project_id, project_context.principal)

    with _session() as session:
        project = session.scalar(
            select(Project).where(Project.id == project_context.project_id)
        )
        assert project is not None
        result = AutomationService(session).run_project(project)
    assert result["triggered"] >= 1

    with _session() as session:
        refund = ObjectService(session).get_object(
            project_context.project_id, "Refund", "RF-1", project_context.principal
        )
        assert refund.data["status"] == "approved"
        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type == "automation.triggered",
            )
        )
        assert audit is not None


def test_function_rule_applies_staged_writes_and_is_audited(
    project_context: ProjectContext,
) -> None:
    _publish_function_action(project_context.project_id, project_context.principal)

    with _session() as session:
        impact = ActionService(session).test_action(
            project_context.project_id,
            "ApproveRefundByFunction",
            {"refund": _parameters()["refund"]},
            project_context.principal,
        )
    assert impact.impact is not None
    assert any(edit.get("objectType") == "Refund" for edit in impact.impact.objects)

    with _session() as session:
        result = ActionService(session).execute(
            project_context.project_id,
            "ApproveRefundByFunction",
            {"refund": _parameters()["refund"]},
            project_context.principal,
            idempotency_key="function-rule-1",
        )
    assert result.status == "succeeded"

    with _session() as session:
        refund = ObjectService(session).get_object(
            project_context.project_id, "Refund", "RF-1", project_context.principal
        )
        assert refund.data["status"] == "approved"
        function_audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type == "function.called",
            )
        )
        assert function_audit is not None


def _publish_extended_automation(project_id: uuid.UUID, principal: Principal) -> None:
    with _session() as session:
        ontology = OntologyService(session)
        draft = ontology.get_draft(project_id, principal)
        pack = copy.deepcopy(draft.schema_json)
        spec = pack["spec"]
        spec["actionTypes"].append(
            {
                "apiName": "ApproveRefundAutomated",
                "displayName": "自动批准退款",
                "status": "active",
                "parameters": [
                    {
                        "name": "refund",
                        "displayName": "退款",
                        "dataType": {"type": "objectRef", "objectType": "Refund"},
                        "required": True,
                    }
                ],
                "rules": [
                    {
                        "type": "modifyObject",
                        "object": "$refund",
                        "assignments": {"status": "approved"},
                    }
                ],
                "permissions": {"execute": {"roles": ["owner"]}},
            }
        )
        spec["automations"] = [
            {
                "apiName": "refundOperations",
                "displayName": "退款运营自动化",
                "objectType": "Refund",
                "condition": {
                    "kind": "allOf",
                    "conditions": [
                        {
                            "kind": "threshold",
                            "property": "status",
                            "operator": "eq",
                            "value": "pending",
                        },
                        {"kind": "timeWindow", "notBefore": "00:00", "notAfter": "23:59"},
                    ],
                },
                "effects": [
                    {
                        "type": "notify",
                        "title": "待处理退款",
                        "message": "$primaryKey",
                        "recipients": ["owner"],
                    },
                    {
                        "type": "action",
                        "action": "ApproveRefundAutomated",
                        "parameters": {"refund": "$object"},
                    },
                    {
                        "type": "action",
                        "action": "ApproveRefundAutomated",
                        "parameters": {
                            "refund": {"objectType": "Refund", "primaryKey": "MISSING"}
                        },
                    },
                ],
                "fallback": [
                    {"type": "notify", "title": "自动化回退", "message": "$primaryKey"}
                ],
            },
            {
                "apiName": "refundNotice",
                "displayName": "退款值守通知",
                "objectType": "Refund",
                "condition": {
                    "kind": "threshold",
                    "property": "status",
                    "operator": "eq",
                    "value": "pending",
                },
                "effects": [
                    {"type": "notify", "title": "退款值守通知", "message": "$primaryKey"}
                ],
            },
        ]
        updated = ontology.put_draft(project_id, pack, draft.revision, principal)
        ontology.publish(project_id, updated.revision, principal)


def test_automation_effects_fallback_history_and_runtime_control(
    project_context: ProjectContext,
) -> None:
    _publish_extended_automation(project_context.project_id, project_context.principal)
    pid = project_context.project_id
    principal = project_context.principal

    with _session() as session:
        project = session.scalar(select(Project).where(Project.id == pid))
        assert project is not None
        service = AutomationService(session)
        item = service.get_automation(pid, "refundOperations", principal)
        assert item["runtime"] == {"paused": False, "silenced": False}

        # Notify effects are idempotent per object/effect/day, and a manual run
        # executes only the named automation.
        assert service.run_named(pid, "refundNotice", principal)["triggered"] == 1
        assert service.run_named(pid, "refundNotice", principal)["triggered"] == 0
        notice_rows = session.scalars(
            select(Notification).where(
                Notification.project_id == pid,
                Notification.kind == "automation",
                Notification.title == "退款值守通知",
            )
        ).all()
        assert len(notice_rows) == 1

        until = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
        service.pause(pid, "refundOperations", principal, until=until, silence=True)
        paused = service.get_automation(pid, "refundOperations", principal)
        assert paused["runtime"]["silenced"] is True
        assert service.run_project(project)["triggered"] == 0

        service.resume(pid, "refundOperations", principal)
        result = service.run_named(pid, "refundOperations", principal)
        assert result["triggered"] >= 2
        assert result["triggeredBy"] == principal.subject

        notifications = session.scalars(
            select(Notification).where(
                Notification.project_id == pid,
                Notification.kind == "automation",
            )
        ).all()
        titles = {row.title for row in notifications}
        assert "待处理退款" in titles
        assert "自动化回退" in titles

        events = {row["eventType"] for row in service.history(pid, "refundOperations", principal)}
        assert {"automation.skipped", "automation.failed", "automation.fallback"} <= events

        refund = ObjectService(session).get_object(pid, "Refund", "RF-1", principal)
        assert refund.data["status"] == "approved"


def test_action_log_projection_is_queryable_and_cbac_aware(
    project_context: ProjectContext,
) -> None:
    pid = project_context.project_id
    principal = project_context.principal
    with _session() as session:
        execution = ActionService(session).execute(
            pid,
            "UpdateShipmentStatus",
            _shipment_parameters(),
            principal,
            idempotency_key="action-log-projection-1",
        )
        service = ActionLogObjectService(session)
        contract = service.contract(pid, principal)
        assert contract["apiName"] == "ActionExecutionLog"
        page = service.list_records(pid, principal, limit=10)
        assert any(item["primaryKey"] == str(execution.id) for item in page["items"])
        detail = service.get(pid, execution.id, principal)
        assert detail["data"]["actionType"] == "UpdateShipmentStatus"
        assert detail["links"][0]["primaryKey"] == "SH-1"
        aggregated = service.aggregate(pid, principal, group_by=["actionType"])
        assert aggregated["rows"]

        viewer = Principal(
            subject="action-log-viewer",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.VIEWER}),
            tenant_id=project_context.tenant_id,
            is_development=True,
        )
        viewer_detail = service.get(pid, execution.id, viewer)
        assert viewer_detail["data"]["errorCode"] == "••••"


def test_staged_writes_preview_simulates_read_your_writes(
    project_context: ProjectContext,
) -> None:
    _publish_staged_action(project_context.project_id, project_context.principal)
    with _session() as session:
        preview = ActionService(session).test_action(
            project_context.project_id,
            "RefundStagedFlow",
            {"refund": {"objectType": "Refund", "primaryKey": "RF-1"}},
            project_context.principal,
        )
        changes = {
            key: change["after"]
            for obj in preview.impact.objects
            for key, change in obj["changes"].items()
        }
        assert changes.get("reason") == "staged reason"
        assert changes.get("status") == "approved"
        unchanged = ObjectService(session).get_object(
            project_context.project_id, "Refund", "RF-1", project_context.principal
        )
        assert unchanged.data["status"] == "pending"


def test_staged_writes_support_read_your_writes(project_context: ProjectContext) -> None:
    _publish_staged_action(project_context.project_id, project_context.principal)
    pid = project_context.project_id
    principal = project_context.principal

    with _session() as session:
        execution = ActionService(session).execute(
            pid,
            "RefundStagedFlow",
            {"refund": {"objectType": "Refund", "primaryKey": "RF-1"}},
            principal,
            idempotency_key="staged-writes-1",
        )
        assert execution.status == "succeeded"
        refund = ObjectService(session).get_object(pid, "Refund", "RF-1", principal)
        assert refund.data["reason"] == "staged reason"
        assert refund.data["status"] == "approved"
        function_calls = session.scalars(
            select(AuditEvent).where(
                AuditEvent.project_id == pid,
                AuditEvent.event_type == "function.called",
            )
        ).all()
        assert len(function_calls) == 2
