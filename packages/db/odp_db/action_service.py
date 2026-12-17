"""Business action contracts, parameter validation, and execution records."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import (
    ACTION_KEY_SCOPES,
    Principal,
    require_api_key_scope,
    require_role,
    require_role_or_grant_scope,
)
from odp_core.cel import CelError, evaluate_cel
from odp_core.duration import parse_duration_seconds
from odp_core.enums import (
    MANAGER_ROLES,
    MEMBER_ROLES,
    OPERATOR_ROLES,
    ActionApprovalStatus,
    ActionExecutionStatus,
    ActorType,
    GrantScope,
    OntologyVersionStatus,
    ProjectStatus,
    Role,
)
from odp_core.functions import FunctionError, call_function, functions_for
from odp_core.ids import uuid7
from odp_core.settings import get_settings
from odp_db.approval_delegation_service import (
    active_delegations,
    principal_user_id,
)
from odp_db.models import (
    ActionApproval,
    ActionApprovalVote,
    ActionExecution,
    ActionTypeIndex,
    ApprovalDelegation,
    AuditEvent,
    Connection,
    Group,
    GroupMember,
    LinkTypeIndex,
    Membership,
    ObjectLink,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    OutboxEvent,
    Project,
    User,
)
from odp_db.notification_service import (
    KIND_APPROVAL_APPROVED,
    KIND_APPROVAL_REJECTED,
    notify_action_failed,
    notify_approval_cancelled,
    notify_approval_escalated,
    notify_approval_pending,
    notify_approval_reminder,
    notify_approval_result,
)
from odp_db.object_service import (
    ObjectValidationFailed,
    ObjectValidationIssue,
    ObjectView,
    _search_vector_expression,
    build_object_data,
    property_map,
    quality_rules_for,
    shared_types_for,
    title_for,
)
from odp_db.ontology_service import (
    ActionTypeNotFound,
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectNotFound,
)
from odp_db.outbox_service import OutboxEventView, emit_withdrawal_events
from odp_db.protocol_connectors import (
    PROTOCOL_TYPES,
    ProtocolConnectorError,
    validate_protocol_config,
)
from odp_db.semantic_index_jobs import enqueue_semantic_index_object
from odp_db.usage_service import UsageService

_NUMERIC_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")
_REQUIRED_PATTERN = re.compile(r"'(.+)' is a required property")
_SIDE_EFFECT_REF_PATTERN = re.compile(r"^\$[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*$")
_SIDE_EFFECT_TOKEN_PATTERN = re.compile(r"\$([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)*)")
_POSTGRES_OPERATIONS = frozenset({"insert", "update", "upsert", "call"})
_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


class ActionServiceError(OntologyServiceError):
    """Base error raised by the action runtime."""

    code = "ACTION_ERROR"
    status_code = 400


class ActionContractInvalid(ActionServiceError):
    code = "ACTION_CONTRACT_INVALID"
    status_code = 500


class ActionValidationFailed(ActionServiceError):
    code = "ACTION_VALIDATION_FAILED"
    status_code = 422

    def __init__(self, issues: Sequence[ActionValidationIssue]) -> None:
        super().__init__(
            "action parameters failed validation",
            details=[issue.to_dict() for issue in issues],
        )
        self.issues = tuple(issues)


class ActionTargetAmbiguous(ActionServiceError):
    code = "ACTION_TARGET_AMBIGUOUS"
    status_code = 400

    def __init__(self, parameters: Sequence[str]) -> None:
        super().__init__(
            "action has more than one objectRef parameter; the target cannot be derived",
            details=[{"objectRefParameters": list(parameters)}],
        )


class ActionTargetNotFound(ActionServiceError):
    code = "OBJECT_NOT_FOUND"
    status_code = 404

    def __init__(self, object_type: str, primary_key: str) -> None:
        super().__init__(
            "action target object not found",
            details=[{"objectType": object_type, "primaryKey": primary_key}],
        )


class ActionPermissionDenied(ActionServiceError):
    code = "ACTION_PERMISSION_DENIED"
    status_code = 403

    def __init__(
        self,
        required_roles: Sequence[str],
        required_groups: Sequence[str],
        principal_roles: Sequence[str],
        principal_groups: Sequence[str] = (),
    ) -> None:
        super().__init__(
            "principal does not satisfy the action execute permission",
            details=[
                {
                    "requiredRoles": list(required_roles),
                    "requiredGroups": list(required_groups),
                    "principalRoles": list(principal_roles),
                    "principalGroups": list(principal_groups),
                }
            ],
        )


class ActionExecutionConflict(ActionServiceError):
    code = "ACTION_ALREADY_EXECUTED"
    status_code = 409

    def __init__(self, action_type: str, idempotency_key: str) -> None:
        super().__init__(
            "idempotency key was already used for a different action request",
            details=[{"actionType": action_type, "idempotencyKey": idempotency_key}],
        )


class ActionProjectArchived(ActionServiceError):
    code = "PROJECT_ARCHIVED"
    status_code = 409

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "project is archived",
            details=[{"projectId": str(project_id)}],
        )


class ActionCriterionFailed(ActionServiceError):
    code = "ACTION_CRITERION_FAILED"
    status_code = 422

    def __init__(self, issues: Sequence[dict[str, Any]]) -> None:
        super().__init__(
            "action submission criteria were not met",
            details=list(issues),
        )
        self.issues = tuple(issues)


class ActionRuleNotSupported(ActionServiceError):
    code = "ACTION_RULE_NOT_SUPPORTED"
    status_code = 422

    def __init__(self, index: int, rule_type: str) -> None:
        super().__init__(
            "action contains an unsupported rule primitive",
            details=[{"path": f"rules[{index}]", "ruleType": rule_type}],
        )


class ActionRuleFailed(ActionValidationFailed):
    def __init__(self, index: int, rule_type: str, message: str) -> None:
        super().__init__(
            [
                ActionValidationIssue(
                    path=f"rules[{index}]",
                    code="INVALID_RULE",
                    message=message,
                )
            ]
        )
        self.rule_type = rule_type


class ActionExecutionNotFound(ActionServiceError):
    code = "ACTION_NOT_FOUND"
    status_code = 404

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "action execution not found",
            details=[{"executionId": str(execution_id)}],
        )


class ApprovalNotPending(ActionServiceError):
    code = "APPROVAL_NOT_PENDING"
    status_code = 409

    def __init__(self, execution_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "approval is not pending",
            details=[{"executionId": str(execution_id), "status": status}],
        )


class SelfApprovalForbidden(ActionServiceError):
    code = "SELF_APPROVAL_FORBIDDEN"
    status_code = 403

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "the requester cannot approve their own high-risk action",
            details=[{"executionId": str(execution_id)}],
        )


class ActionApprovalPermissionDenied(ActionServiceError):
    code = "FORBIDDEN"
    status_code = 403

    def __init__(
        self,
        required_roles: Sequence[str],
        required_groups: Sequence[str],
        principal_roles: Sequence[str],
        principal_groups: Sequence[str] = (),
    ) -> None:
        super().__init__(
            "principal does not satisfy the approval requirement",
            details=[
                {
                    "requiredRoles": list(required_roles),
                    "requiredGroups": list(required_groups),
                    "principalRoles": list(principal_roles),
                    "principalGroups": list(principal_groups),
                }
            ],
        )


class ActionCancellationForbidden(ActionServiceError):
    code = "FORBIDDEN"
    status_code = 403

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "only the requester can cancel this approval",
            details=[{"executionId": str(execution_id)}],
        )


class ActionCompensationUnavailable(ActionServiceError):
    code = "COMPENSATION_NOT_AVAILABLE"
    status_code = 409

    def __init__(self, execution_id: uuid.UUID, reason: str) -> None:
        super().__init__(
            "action execution cannot be compensated",
            details=[{"executionId": str(execution_id), "reason": reason}],
        )


class ActionCompensationWindowExpired(ActionServiceError):
    code = "COMPENSATION_WINDOW_EXPIRED"
    status_code = 409

    def __init__(
        self,
        execution_id: uuid.UUID,
        window: str,
        expired_at: datetime,
    ) -> None:
        super().__init__(
            "the compensation window has expired",
            details=[
                {
                    "executionId": str(execution_id),
                    "window": window,
                    "expiredAt": _utc(expired_at).isoformat(),
                }
            ],
        )


class ActionAlreadyCompensated(ActionServiceError):
    code = "ACTION_ALREADY_COMPENSATED"
    status_code = 409

    def __init__(
        self,
        execution_id: uuid.UUID,
        compensation_execution_id: uuid.UUID,
        status: str,
    ) -> None:
        super().__init__(
            "action execution already has a compensation execution",
            details=[
                {
                    "executionId": str(execution_id),
                    "compensationExecutionId": str(compensation_execution_id),
                    "status": status,
                }
            ],
        )


class ActionCompensationReasonRequired(ActionServiceError):
    code = "COMPENSATION_REASON_REQUIRED"
    status_code = 422

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(
            "manual compensation requires a reason",
            details=[{"executionId": str(execution_id)}],
        )


@dataclass(frozen=True, slots=True)
class ActionValidationIssue:
    path: str
    code: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "code": self.code, "message": self.message}


@dataclass(frozen=True, slots=True)
class ActionTargetView:
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    revision: int

    @classmethod
    def from_record(cls, record: ObjectRecord) -> ActionTargetView:
        return cls(
            id=record.id,
            object_type=record.object_type,
            primary_key=record.primary_key,
            title=record.title,
            revision=record.revision,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "objectType": self.object_type,
            "primaryKey": self.primary_key,
            "title": self.title,
            "revision": self.revision,
        }


@dataclass(frozen=True, slots=True)
class ActionParameterView:
    name: str
    display_name: str
    description: str | None
    required: bool
    multiple: bool
    data_type: dict[str, Any]
    schema: dict[str, Any]
    validation: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "description": self.description,
            "required": self.required,
            "multiple": self.multiple,
            "dataType": copy.deepcopy(self.data_type),
            "schema": copy.deepcopy(self.schema),
            "validation": copy.deepcopy(self.validation),
        }


@dataclass(frozen=True, slots=True)
class ActionApprovalVoteView:
    voter_subject: str
    decision: str
    comment: str | None
    created_at: datetime
    stage_index: int = 0
    stage_name: str | None = None
    delegated_from_subject: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "voterSubject": self.voter_subject,
            "decision": self.decision,
            "comment": self.comment,
            "createdAt": _utc(self.created_at).isoformat(),
            "stageIndex": self.stage_index,
            "stageName": self.stage_name,
            "delegatedFrom": self.delegated_from_subject,
        }


@dataclass(frozen=True, slots=True)
class ActionApprovalStageView:
    index: int
    name: str
    status: str
    required_roles: tuple[str, ...]
    required_groups: tuple[str, ...]
    required_users: tuple[str, ...]
    quorum: int
    approval_count: int
    timeout: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "status": self.status,
            "requiredRoles": list(self.required_roles),
            "requiredGroups": list(self.required_groups),
            "requiredUsers": list(self.required_users),
            "quorum": self.quorum,
            "approvalCount": self.approval_count,
            "timeout": self.timeout,
        }


@dataclass(frozen=True, slots=True)
class ApprovalSlaSweepResult:
    reminded: tuple[uuid.UUID, ...]
    escalated: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class ActionApprovalView:
    id: uuid.UUID
    status: str
    required_roles: tuple[str, ...]
    required_groups: tuple[str, ...]
    quorum: int
    approval_count: int
    timeout: str | None
    requested_by: str
    decided_at: datetime | None
    risk_tier: str | None = None
    required_users: tuple[str, ...] = ()
    votes: tuple[ActionApprovalVoteView, ...] = ()
    current_stage: int = 0
    stage_started_at: datetime | None = None
    stage_reminded_at: datetime | None = None
    stage_escalated_at: datetime | None = None
    stages: tuple[ActionApprovalStageView, ...] = ()

    @property
    def stage_count(self) -> int:
        return len(self.stages) or 1

    def with_votes(self, votes: tuple[ActionApprovalVoteView, ...]) -> ActionApprovalView:
        """Return a copy of this view with vote details attached."""

        return replace(self, votes=votes)

    @classmethod
    def from_record(cls, record: ActionApproval) -> ActionApprovalView:
        stage_views = _approval_stage_views(record)
        return cls(
            id=record.id,
            status=record.status,
            required_roles=tuple(record.required_roles),
            required_groups=tuple(record.required_groups),
            required_users=tuple(record.required_users),
            quorum=record.quorum,
            approval_count=record.approval_count,
            timeout=record.timeout,
            requested_by=record.requested_by_subject,
            decided_at=record.decided_at,
            risk_tier=record.risk_tier,
            current_stage=record.current_stage,
            stage_started_at=record.stage_started_at,
            stage_reminded_at=record.stage_reminded_at,
            stage_escalated_at=record.stage_escalated_at,
            stages=stage_views,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "status": self.status,
            "requiredRoles": list(self.required_roles),
            "requiredGroups": list(self.required_groups),
            "requiredUsers": list(self.required_users),
            "quorum": self.quorum,
            "approvalCount": self.approval_count,
            "timeout": self.timeout,
            "requestedBy": self.requested_by,
            "decidedAt": _utc(self.decided_at).isoformat() if self.decided_at else None,
            "riskTier": self.risk_tier,
            "currentStage": self.current_stage,
            "stageCount": len(self.stages) or 1,
            "stageStartedAt": (
                _utc(self.stage_started_at).isoformat() if self.stage_started_at else None
            ),
            "stageRemindedAt": (
                _utc(self.stage_reminded_at).isoformat() if self.stage_reminded_at else None
            ),
            "stageEscalatedAt": (
                _utc(self.stage_escalated_at).isoformat() if self.stage_escalated_at else None
            ),
            "stages": [stage.to_dict() for stage in self.stages],
            "votes": [vote.to_dict() for vote in self.votes],
        }


def _stage_name(record: ActionApproval, index: int) -> str:
    stages = record.stages or []
    if 0 <= index < len(stages):
        return str(stages[index].get("name") or f"第 {index + 1} 级")
    return f"第 {index + 1} 级"


def _approval_stage_views(record: ActionApproval) -> tuple[ActionApprovalStageView, ...]:
    """Render the stage snapshot with per-stage progress.

    Older approvals created before multi-stage support have an empty snapshot;
    they are represented as a single implicit stage so the UI has one shape.
    """

    raw_stages = record.stages or []
    if not raw_stages:
        raw_stages = [
            {
                "name": "审批",
                "requiredRoles": list(record.required_roles or ()),
                "requiredGroups": list(record.required_groups or ()),
                "requiredUsers": list(record.required_users or ()),
                "quorum": record.quorum,
                "timeout": record.timeout,
            }
        ]
    current = record.current_stage
    views: list[ActionApprovalStageView] = []
    for index, stage in enumerate(raw_stages):
        if index < current:
            status = ActionApprovalStatus.APPROVED.value
            count = int(stage.get("quorum") or 1)
        elif index > current:
            status = "waiting"
            count = 0
        else:
            status = record.status
            count = record.approval_count
        views.append(
            ActionApprovalStageView(
                index=index,
                name=str(stage.get("name") or f"第 {index + 1} 级"),
                status=status,
                required_roles=tuple(stage.get("requiredRoles") or ()),
                required_groups=tuple(stage.get("requiredGroups") or ()),
                required_users=tuple(stage.get("requiredUsers") or ()),
                quorum=int(stage.get("quorum") or 1),
                approval_count=count,
                timeout=stage.get("timeout") if isinstance(stage.get("timeout"), str) else None,
            )
        )
    return tuple(views)


@dataclass(frozen=True, slots=True)
class ActionContract:
    action_type: str
    display_name: str
    description: str | None
    version: int
    target_parameter: str | None
    target_object_type: str | None
    parameter_schema: dict[str, Any]
    parameters: tuple[ActionParameterView, ...]
    rules: tuple[dict[str, Any], ...]
    submission_criteria: tuple[dict[str, Any], ...]
    side_effects: tuple[dict[str, Any], ...]
    permissions: dict[str, Any]
    requires_approval: bool
    approval: dict[str, Any] | None
    risk_tier: str | None
    compensation: dict[str, Any] | None
    action_config: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "actionType": self.action_type,
            "displayName": self.display_name,
            "description": self.description,
            "version": self.version,
            "targetParameter": self.target_parameter,
            "targetObjectType": self.target_object_type,
            "parameterSchema": copy.deepcopy(self.parameter_schema),
            "parameters": [parameter.to_dict() for parameter in self.parameters],
            "rules": copy.deepcopy(list(self.rules)),
            "submissionCriteria": copy.deepcopy(list(self.submission_criteria)),
            "sideEffects": copy.deepcopy(list(self.side_effects)),
            "permissions": copy.deepcopy(self.permissions),
            "requiresApproval": self.requires_approval,
            "approval": copy.deepcopy(self.approval),
            "riskTier": self.risk_tier,
            "compensation": copy.deepcopy(self.compensation),
        }


@dataclass(frozen=True, slots=True)
class ActionBatchResult:
    total: int
    executions: tuple[ActionExecutionView, ...]
    failures: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "succeeded": len(self.executions),
            "failed": len(self.failures),
            "executions": [item.to_dict() for item in self.executions],
            "failures": copy.deepcopy(list(self.failures)),
        }


_MAX_BATCH_SIZE = 50


@dataclass(frozen=True, slots=True)
class ActionImpact:
    """Read-only simulation of the writes an action would perform."""

    objects: tuple[dict[str, Any], ...] = ()
    links: tuple[dict[str, Any], ...] = ()
    side_effects: tuple[dict[str, Any], ...] = ()
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "objects": [copy.deepcopy(item) for item in self.objects],
            "links": [copy.deepcopy(item) for item in self.links],
            "sideEffects": [copy.deepcopy(item) for item in self.side_effects],
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True, slots=True)
class ActionPreview:
    contract: ActionContract
    target: ActionTargetView | None
    parameters: dict[str, Any]
    impact: ActionImpact | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = self.contract.to_dict()
        payload.update(
            {
                "target": self.target.to_dict() if self.target is not None else None,
                "input": copy.deepcopy(self.parameters),
                "impact": self.impact.to_dict() if self.impact is not None else None,
            }
        )
        return payload


@dataclass(frozen=True, slots=True)
class ActionExecutionView:
    id: uuid.UUID
    action_type: str
    action_version: int
    status: str
    target: ActionTargetView | None
    parameters: dict[str, Any]
    result: dict[str, Any] | None
    error: dict[str, Any] | None
    audit_event_ids: tuple[str, ...]
    approval: ActionApprovalView | None
    requested_by: str
    created_at: datetime
    updated_at: datetime
    compensates_execution_id: uuid.UUID | None = None
    compensated_by_execution_id: uuid.UUID | None = None
    compensation_reason: str | None = None
    compensation: dict[str, Any] | None = None
    reverts_execution_id: uuid.UUID | None = None
    reverted_by_execution_id: uuid.UUID | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "actionType": self.action_type,
            "actionVersion": self.action_version,
            "status": self.status,
            "target": self.target.to_dict() if self.target is not None else None,
            "parameters": copy.deepcopy(self.parameters),
            "result": copy.deepcopy(self.result),
            "error": copy.deepcopy(self.error),
            "auditEventIds": list(self.audit_event_ids),
            "approval": self.approval.to_dict() if self.approval is not None else None,
            "requestedBy": self.requested_by,
            "createdAt": _utc(self.created_at).isoformat(),
            "updatedAt": _utc(self.updated_at).isoformat(),
            "compensatesExecutionId": (
                str(self.compensates_execution_id)
                if self.compensates_execution_id is not None
                else None
            ),
            "compensatedByExecutionId": (
                str(self.compensated_by_execution_id)
                if self.compensated_by_execution_id is not None
                else None
            ),
            "compensationReason": self.compensation_reason,
            "compensation": copy.deepcopy(self.compensation),
            "revertsExecutionId": (
                str(self.reverts_execution_id)
                if self.reverts_execution_id is not None
                else None
            ),
            "revertedByExecutionId": (
                str(self.reverted_by_execution_id)
                if self.reverted_by_execution_id is not None
                else None
            ),
        }


@dataclass(frozen=True, slots=True)
class ActionExecutionPage:
    items: tuple[ActionExecutionView, ...]
    total: int
    limit: int
    offset: int


def build_parameter_schema(
    action_config: Mapping[str, Any],
    shared_types: Mapping[str, Mapping[str, Any]],
    *,
    parameters_key: str = "parameters",
) -> dict[str, Any]:
    """Build a JSON Schema object for declared parameters or query inputs."""

    raw_parameters = action_config.get(parameters_key)
    parameters = raw_parameters if isinstance(raw_parameters, list) else []
    properties: dict[str, Any] = {}
    required: list[str] = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        name = parameter.get("name")
        data_type = parameter.get("dataType")
        if not isinstance(name, str) or not isinstance(data_type, dict):
            continue
        parameter_schema = _schema_for_data_type(data_type, shared_types)
        if parameter.get("multiple") is True:
            parameter_schema = {"type": "array", "items": parameter_schema}
        if "default" in parameter:
            parameter_schema["default"] = copy.deepcopy(parameter["default"])
        if parameter.get("description"):
            parameter_schema["description"] = parameter["description"]
        properties[name] = parameter_schema
        if parameter.get("required") is True:
            required.append(name)

    object_schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        object_schema["required"] = required
    return object_schema


def parameter_views(
    action_config: Mapping[str, Any],
    schema: Mapping[str, Any],
    *,
    parameters_key: str = "parameters",
) -> tuple[ActionParameterView, ...]:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    raw_parameters = action_config.get(parameters_key)
    parameters = raw_parameters if isinstance(raw_parameters, list) else []
    views: list[ActionParameterView] = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        name = parameter.get("name")
        data_type = parameter.get("dataType")
        if not isinstance(name, str) or not isinstance(data_type, dict):
            continue
        parameter_schema = properties.get(name)
        views.append(
            ActionParameterView(
                name=name,
                display_name=str(parameter.get("displayName") or name),
                description=(
                    str(parameter["description"])
                    if isinstance(parameter.get("description"), str)
                    else None
                ),
                required=parameter.get("required") is True,
                multiple=parameter.get("multiple") is True,
                data_type=copy.deepcopy(data_type),
                schema=copy.deepcopy(parameter_schema)
                if isinstance(parameter_schema, dict)
                else {},
                validation=(
                    copy.deepcopy(parameter["validation"])
                    if isinstance(parameter.get("validation"), dict)
                    else None
                ),
            )
        )
    return tuple(views)


def validate_parameters(
    schema: Mapping[str, Any],
    parameters: Any,
) -> tuple[dict[str, Any], list[ActionValidationIssue]]:
    """Validate and copy action parameters, returning field-level issues."""

    if not isinstance(parameters, dict):
        return {}, [
            ActionValidationIssue(
                path="parameters",
                code="INVALID_TYPE",
                message="parameters must be an object",
            )
        ]

    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    issues: list[ActionValidationIssue] = []
    for error in sorted(validator.iter_errors(parameters), key=_error_sort_key):
        path = ".".join(["parameters", *(str(part) for part in error.absolute_path)])
        if error.validator == "required":
            match = _REQUIRED_PATTERN.search(error.message)
            if match is not None:
                path = f"parameters.{match.group(1)}"
        issues.append(
            ActionValidationIssue(
                path=path,
                code=_validation_code(error.validator),
                message=error.message,
            )
        )
    return copy.deepcopy(parameters), issues


def target_parameter(
    action_config: Mapping[str, Any],
) -> tuple[str | None, str | None]:
    """Return the single objectRef parameter name and its declared object type."""

    raw_parameters = action_config.get("parameters")
    parameters = raw_parameters if isinstance(raw_parameters, list) else []
    targets: list[dict[str, Any]] = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        data_type = parameter.get("dataType")
        if isinstance(data_type, dict) and data_type.get("type") == "objectRef":
            targets.append(parameter)
    if len(targets) > 1:
        names = [
            str(parameter.get("name"))
            for parameter in targets
            if isinstance(parameter.get("name"), str)
        ]
        raise ActionTargetAmbiguous(names)
    if not targets:
        return None, None
    parameter = targets[0]
    if parameter.get("multiple") is True:
        return None, None
    data_type = parameter.get("dataType")
    object_type = data_type.get("objectType") if isinstance(data_type, dict) else None
    return (
        str(parameter.get("name")) if isinstance(parameter.get("name"), str) else None,
        object_type if isinstance(object_type, str) else None,
    )


class ActionService:
    """Project-scoped action contracts, previews, and execution records.

    ``test_action`` and ``get_contract`` never write. ``begin_execution`` only
    persists the execution/approval snapshot; business rules run in later
    milestones so their writes and the execution status can roll back
    independently.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    # ------------------------------------------------------------------
    # Reads and preview
    # ------------------------------------------------------------------

    def get_contract(
        self,
        project_id: uuid.UUID,
        action_type: str,
        principal: Principal,
    ) -> ActionContract:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        index = self._action_type_index(version, action_type)
        return self._contract(version, index)

    def test_action(
        self,
        project_id: uuid.UUID,
        action_type: str,
        parameters: Mapping[str, Any] | None,
        principal: Principal,
    ) -> ActionPreview:
        contract = self.get_contract(project_id, action_type, principal)
        project = self._project(project_id, principal)
        validated, issues = validate_parameters(contract.parameter_schema, dict(parameters or {}))
        if issues:
            raise ActionValidationFailed(issues)
        self._check_permission(principal, contract)
        version = self._require_published(project)
        target_record = self._target_record(project.id, contract, validated)
        target = ActionTargetView.from_record(target_record) if target_record is not None else None
        context = self._cel_context(
            project,
            version,
            contract,
            validated,
            target_record,
            principal,
            action_id=None,
        )
        self._validate_parameter_rules(contract, validated, context)
        impact = self._simulate_impact(
            project, version, contract, validated, principal, target_record, context
        )
        return ActionPreview(
            contract=contract, target=target, parameters=validated, impact=impact
        )

    def _simulate_impact(
        self,
        project: Project,
        version: OntologyVersion,
        contract: ActionContract,
        parameters: Mapping[str, Any],
        principal: Principal,
        target_record: ObjectRecord | None,
        context: Mapping[str, Any],
    ) -> ActionImpact:
        """Compute the object/link/side-effect writes without performing them."""

        shared_types = shared_types_for(version)
        object_types = self._object_type_map(version)
        link_types = self._link_type_map(version)
        created: dict[str, dict[str, Any]] = {}
        objects: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        side_effects: list[dict[str, Any]] = []
        warnings: list[str] = []
        del target_record, principal, parameters

        # Expand function rules lazily so a later function can read edits
        # simulated by an earlier rule (read-your-writes in preview too).
        staged: dict[str, dict[str, dict[str, Any]]] = {}
        pending_rules: list[dict[str, Any]] = [dict(rule) for rule in contract.rules]
        index = 0
        while pending_rules:
            rule = pending_rules.pop(0)
            if rule.get("type") == "function":
                pending_rules = [
                    *self._expand_function_rules(
                        version,
                        [rule],
                        context,
                        created,
                        staged=staged,
                    ),
                    *pending_rules,
                ]
                continue
            rule_type = str(rule.get("type") or "")
            if rule_type == "modifyObject":
                record = self._rule_object(
                    rule.get("object"), context, created, project.id,
                    object_types, index, rule_type,
                )
                type_index = object_types.get(record.object_type)
                if type_index is None:
                    raise ObjectTypeNotFound(record.object_type)
                before = _json_copy(record.data)
                assignments = self._resolve_assignments(
                    rule.get("assignments"), context, created, index, rule_type
                )
                after_data, issues = build_object_data(
                    type_index.config_json,
                    dict(shared_types),
                    assignments,
                    existing=record.data,
                    allow_form_hidden=True,
                    quality_rules=quality_rules_for(version),
                )
                if issues:
                    raise ObjectValidationFailed(issues)
                after = _json_copy(after_data)
                staged.setdefault(record.object_type, {})[record.primary_key] = after
                changes = {
                    key: {"before": before.get(key), "after": value}
                    for key, value in after.items()
                    if before.get(key) != value
                }
                objects.append(
                    {
                        "ruleIndex": index,
                        "operation": "update",
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "revisionBefore": record.revision,
                        "revisionAfter": record.revision + 1,
                        "changes": changes,
                    }
                )
            elif rule_type == "createObject":
                object_type = rule.get("objectType")
                if not isinstance(object_type, str):
                    raise ActionRuleFailed(index, rule_type, "createObject requires objectType")
                type_index = object_types.get(object_type)
                if type_index is None:
                    raise ObjectTypeNotFound(object_type)
                assignments = self._resolve_assignments(
                    rule.get("assignments"), context, created, index, rule_type
                )
                data, issues = build_object_data(
                    type_index.config_json, dict(shared_types), assignments,
                    allow_form_hidden=True,
                    quality_rules=quality_rules_for(version),
                )
                if issues:
                    raise ObjectValidationFailed(issues)
                primary_key = str(data[type_index.primary_key])
                self._check_unique(type_index, project.id, data, primary_key)
                record = ObjectRecord(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    object_type=object_type,
                    primary_key=primary_key,
                    title=title_for(type_index.config_json, data, primary_key),
                    data=data,
                    revision=1,
                )
                created[object_type] = self._object_context(record, type_index, shared_types)
                staged.setdefault(object_type, {})[primary_key] = _json_copy(data)
                objects.append(
                    {
                        "ruleIndex": index,
                        "operation": "create",
                        "objectType": object_type,
                        "primaryKey": primary_key,
                        "revisionBefore": 0,
                        "revisionAfter": 1,
                        "changes": {
                            key: {"before": None, "after": value}
                            for key, value in _json_copy(data).items()
                        },
                    }
                )
            elif rule_type == "deleteObject":
                record = self._rule_object(
                    rule.get("object"), context, created, project.id,
                    object_types, index, rule_type,
                )
                staged.get(record.object_type, {}).pop(record.primary_key, None)
                objects.append(
                    {
                        "ruleIndex": index,
                        "operation": "delete",
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "revisionBefore": record.revision,
                        "revisionAfter": record.revision + 1,
                        "changes": {},
                    }
                )
            elif rule_type in {"createLink", "deleteLink"}:
                link_type = rule.get("linkType")
                if not isinstance(link_type, str):
                    raise ActionRuleFailed(index, rule_type, "link rule requires linkType")
                link_index = link_types.get(link_type)
                if link_index is None:
                    raise ActionRuleFailed(index, rule_type, f"link type not found: {link_type}")
                from_record = self._rule_object(
                    rule.get("from"), context, created, project.id, object_types,
                    index, rule_type, expected_type=link_index.from_type,
                )
                to_record = self._rule_object(
                    rule.get("to"), context, created, project.id, object_types,
                    index, rule_type, expected_type=link_index.to_type,
                )
                links.append(
                    {
                        "ruleIndex": index,
                        "operation": "create" if rule_type == "createLink" else "delete",
                        "linkType": link_type,
                        "from": {
                            "objectType": from_record.object_type,
                            "primaryKey": from_record.primary_key,
                        },
                        "to": {
                            "objectType": to_record.object_type,
                            "primaryKey": to_record.primary_key,
                        },
                    }
                )
            else:
                raise ActionRuleNotSupported(index, str(rule_type))
            index += 1

        for index, effect in enumerate(contract.side_effects):
            if not isinstance(effect, Mapping):
                continue
            effect_type = str(effect.get("type") or "event")
            delivery = str(effect.get("delivery") or "outbox")
            topic = effect.get("topic")
            if not isinstance(topic, str) or not topic:
                topic = str(effect.get("url") or effect_type)
            payload = self._resolve_side_effect_value(
                effect.get("payload") or {}, context, created, index=index
            )
            raw_key = effect.get("idempotencyKey")
            key = (
                self._resolve_side_effect_template(raw_key, context, created, index=index)
                if isinstance(raw_key, str) and raw_key
                else f"{contract.action_type}:<executionId>:{index}"
            )
            side_effects.append(
                {
                    "index": index,
                    "type": effect_type,
                    "delivery": delivery,
                    "topic": topic[:120],
                    "idempotencyKey": key,
                    "payload": _json_copy(payload),
                }
            )

        if contract.requires_approval:
            warnings.append("该动作需要人工审批；预览展示的是批准后的写入。")
        if not objects and not links and not side_effects:
            warnings.append("该动作没有声明规则或副作用，不会产生业务写入。")
        return ActionImpact(
            objects=tuple(objects),
            links=tuple(links),
            side_effects=tuple(side_effects),
            warnings=tuple(warnings),
        )

    # ------------------------------------------------------------------
    # Execution persistence skeleton
    # ------------------------------------------------------------------

    def begin_execution(
        self,
        project_id: uuid.UUID,
        action_type: str,
        parameters: Mapping[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
        compensates_execution_id: uuid.UUID | None = None,
        compensation_reason: str | None = None,
    ) -> ActionExecutionView:
        require_role_or_grant_scope(
            principal, OPERATOR_ROLES, GrantScope.ACTIONS_EXECUTE
        )
        require_api_key_scope(principal, ACTION_KEY_SCOPES)
        request_hash = _request_hash(action_type, parameters)

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            version = self._require_published(project)
            index = self._action_type_index(version, action_type)
            contract = self._contract(version, index)

            validated, issues = validate_parameters(contract.parameter_schema, dict(parameters))
            if issues:
                raise ActionValidationFailed(issues)
            self._check_permission(principal, contract)

            existing = self._find_execution(project.id, action_type, idempotency_key)
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise ActionExecutionConflict(action_type, idempotency_key)
                return self._execution_view(existing)

            target = self._resolve_target(project.id, contract, validated)
            approval_config = contract.approval
            status = (
                ActionExecutionStatus.PENDING_APPROVAL
                if approval_config is not None
                else ActionExecutionStatus.PENDING
            )
            execution = ActionExecution(
                tenant_id=project.tenant_id,
                project_id=project.id,
                action_type=contract.action_type,
                action_version=contract.version,
                action_config=copy.deepcopy(contract.action_config),
                status=status.value,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
                target_object_type=target.object_type if target is not None else None,
                target_object_id=target.id if target is not None else None,
                target_primary_key=target.primary_key if target is not None else None,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                actor_subject=principal.subject,
                input=copy.deepcopy(validated),
                audit_event_ids=[],
                compensates_execution_id=compensates_execution_id,
                compensation_reason=compensation_reason,
            )
            self.session.add(execution)
            try:
                self.session.flush()
            except IntegrityError:
                self.session.rollback()
                existing = self._find_execution(project.id, action_type, idempotency_key)
                if existing is None:
                    raise
                if existing.request_hash != request_hash:
                    raise ActionExecutionConflict(action_type, idempotency_key) from None
                return self._execution_view(existing)

            approval: ActionApproval | None = None
            if approval_config is not None:
                stages = list(approval_config["stages"])
                first_stage = stages[0]
                now = datetime.now(UTC)
                approval = ActionApproval(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    execution_id=execution.id,
                    status="pending",
                    required_roles=list(first_stage["requiredRoles"]),
                    required_groups=list(first_stage["requiredGroups"]),
                    required_users=list(first_stage["requiredUsers"]),
                    quorum=int(first_stage["quorum"]),
                    approval_count=0,
                    timeout=first_stage.get("timeout"),
                    stages=stages,
                    current_stage=0,
                    stage_started_at=now,
                    requested_by_subject=principal.subject,
                    risk_tier=contract.risk_tier,
                )
                self.session.add(approval)
                self.session.flush()
                notify_approval_pending(self.session, project, execution, approval)

            audit = self._requested_audit(project, principal, execution, target, idempotency_key)
            self.session.add(audit)
            self.session.flush()
            execution.audit_event_ids = [str(audit.id)]
            return self._execution_view(execution, approval=approval)

    def execute(
        self,
        project_id: uuid.UUID,
        action_type: str,
        parameters: Mapping[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
        compensates_execution_id: uuid.UUID | None = None,
        compensation_reason: str | None = None,
    ) -> ActionExecutionView:
        """Execute an action once, returning the original outcome on replay.

        The execution row is created first. Only one caller can move it from
        ``pending`` to ``running``; business writes, object audits, the success
        audit, and the final status then commit together. A failure rolls the
        business transaction back and records ``failed`` in a new transaction.
        """

        metering_project = self._project(project_id, principal)
        UsageService(self.session).meter(metering_project.tenant_id, "action_executions")
        started = self.begin_execution(
            project_id,
            action_type,
            parameters,
            principal,
            idempotency_key=idempotency_key,
            compensates_execution_id=compensates_execution_id,
            compensation_reason=compensation_reason,
        )
        if started.status == ActionExecutionStatus.APPROVED.value:
            return self._run_approved_execution(started.id, principal)
        if started.status != ActionExecutionStatus.PENDING.value:
            return started

        execution = self._claim_execution(started.id)
        if execution is None:
            return self._execution_view_by_id(started.id)

        try:
            self._run_execution(execution, principal)
        except Exception as exc:
            self.session.rollback()
            self._fail_execution(execution.id, exc)
            raise
        return self._execution_view_by_id(execution.id)

    def execute_batch(
        self,
        project_id: uuid.UUID,
        action_type: str,
        primary_keys: list[str],
        parameters: Mapping[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
    ) -> ActionBatchResult:
        """Execute one targeted action over many objects, continuing on failures.

        Each object gets its own derived idempotency key and a real execution
        (with the same validation, approvals, audit, and side effects as a
        single call). Per-object failures are reported, not raised, so a bad
        row does not abort the rest of the batch.
        """

        contract = self.get_contract(project_id, action_type, principal)
        if contract.target_parameter is None or contract.target_object_type is None:
            raise ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path="actionType",
                        code="INVALID_VALUE",
                        message="batch execution requires an action with one objectRef parameter",
                    )
                ]
            )
        # Fail fast on generic gates before any per-object writes.
        require_role_or_grant_scope(
            principal, OPERATOR_ROLES, GrantScope.ACTIONS_EXECUTE
        )
        require_api_key_scope(principal, ACTION_KEY_SCOPES)

        unique_keys = list(dict.fromkeys(primary_keys))
        if not unique_keys or len(unique_keys) > _MAX_BATCH_SIZE:
            raise ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path="primaryKeys",
                        code="INVALID_VALUE",
                        message=f"primaryKeys must contain 1..{_MAX_BATCH_SIZE} unique keys",
                    )
                ]
            )

        executions: list[ActionExecutionView] = []
        failures: list[dict[str, Any]] = []
        for primary_key in unique_keys:
            derived_key = f"batch:{idempotency_key}:{primary_key}"
            if len(derived_key) > 255:
                derived_key = hashlib.sha256(derived_key.encode("utf-8")).hexdigest()
            item_parameters = dict(parameters)
            item_parameters[contract.target_parameter] = {
                "objectType": contract.target_object_type,
                "primaryKey": primary_key,
            }
            try:
                execution = self.execute(
                    project_id,
                    action_type,
                    item_parameters,
                    principal,
                    idempotency_key=derived_key,
                )
            except Exception as exc:
                failures.append(
                    {
                        "primaryKey": primary_key,
                        "code": exc.code if isinstance(exc, OntologyServiceError) else "INTERNAL_ERROR",
                        "message": getattr(exc, "message", None) or str(exc),
                    }
                )
            else:
                executions.append(execution)
        return ActionBatchResult(
            total=len(unique_keys),
            executions=tuple(executions),
            failures=tuple(failures),
        )

    def compensate_execution(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        parameters: Mapping[str, Any],
        principal: Principal,
        *,
        idempotency_key: str,
        reason: str | None = None,
    ) -> ActionExecutionView:
        """Run the declared compensation action for a succeeded execution.

        Compensation is a normal action execution: it reuses parameter
        validation, submission criteria, rules, audit, approvals, and side
        effects. The original parameters seed the compensation parameters,
        caller overrides win, and a matching objectRef parameter is filled from
        the original target when possible. ``manual`` compensation requires an
        explicit reason; both modes enforce ``governance.compensation.window``.
        """

        require_role_or_grant_scope(
            principal, OPERATOR_ROLES, GrantScope.ACTIONS_EXECUTE
        )
        require_api_key_scope(principal, ACTION_KEY_SCOPES)
        project = self._project(project_id, principal)
        original = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.id == execution_id,
                ActionExecution.project_id == project.id,
            )
        )
        if original is None:
            raise ActionExecutionNotFound(execution_id)
        if original.status != ActionExecutionStatus.SUCCEEDED.value:
            raise ActionCompensationUnavailable(
                original.id,
                f"original execution status is {original.status!r}",
            )

        version = self._require_published(project)
        contract = self._contract_from_config(version, original.action_type, original.action_config)
        compensation = contract.compensation
        compensation_action = compensation.get("action") if isinstance(compensation, dict) else None
        if not isinstance(compensation_action, str) or not compensation_action:
            raise ActionCompensationUnavailable(
                original.id, "the action declares no compensation action"
            )

        existing = self._find_execution(project.id, compensation_action, idempotency_key)
        if existing is not None:
            if existing.compensates_execution_id != original.id:
                raise ActionExecutionConflict(compensation_action, idempotency_key)
            return self._execution_view(existing)

        current = self.session.scalar(
            select(ActionExecution)
            .where(
                ActionExecution.compensates_execution_id == original.id,
                ActionExecution.status.in_(
                    ("pending", "running", "succeeded", "pending_approval", "approved")
                ),
            )
            .order_by(ActionExecution.created_at.desc())
            .limit(1)
        )
        if current is not None:
            raise ActionAlreadyCompensated(original.id, current.id, current.status)

        window = compensation.get("window") if isinstance(compensation, dict) else None
        if window is not None:
            seconds = parse_duration_seconds(window)
            if seconds is None:
                raise ActionCompensationUnavailable(
                    original.id, f"invalid compensation window: {window!r}"
                )
            base = _utc(original.finished_at or original.created_at)
            expired_at = base + timedelta(seconds=seconds)
            if datetime.now(UTC) > expired_at:
                raise ActionCompensationWindowExpired(original.id, str(window), expired_at)

        mode = compensation.get("mode") if isinstance(compensation, dict) else None
        if mode is not None and mode not in {"automatic", "manual"}:
            raise ActionCompensationUnavailable(original.id, f"invalid compensation mode: {mode!r}")
        if mode == "manual" and not (reason and reason.strip()):
            raise ActionCompensationReasonRequired(original.id)

        resolved = self._compensation_parameters(
            version,
            original,
            compensation_action,
            parameters,
            reason,
        )
        result = self.execute(
            project.id,
            compensation_action,
            resolved,
            principal,
            idempotency_key=idempotency_key,
            compensates_execution_id=original.id,
            compensation_reason=reason.strip() if reason else None,
        )

        if result.status == ActionExecutionStatus.SUCCEEDED.value:
            withdrawals = emit_withdrawal_events(
                self.session,
                project,
                original.id,
                original.result if isinstance(original.result, dict) else None,
                result.id,
                reason=reason,
            )
            if withdrawals:
                compensating = self.session.get(ActionExecution, result.id)
                if compensating is not None:
                    compensating.result = {
                        **(compensating.result or {}),
                        "withdrawals": withdrawals,
                    }
                    self.session.commit()
        if result.status in {
            ActionExecutionStatus.PENDING_APPROVAL.value,
            ActionExecutionStatus.APPROVED.value,
        }:
            current = self.session.get(ActionExecution, result.id)
            source = self.session.get(ActionExecution, original.id)
            if current is not None and source is not None:
                audit = self._compensation_audit(
                    project,
                    source,
                    current,
                    event_type="action.compensation_requested",
                    grant_id=principal.grant_id,
                )
                self.session.add(audit)
                self.session.flush()
                source.audit_event_ids = [*source.audit_event_ids, str(audit.id)]
                self.session.commit()
        return result

    def _compensation_parameters(
        self,
        version: OntologyVersion,
        original: ActionExecution,
        compensation_action: str,
        parameters: Mapping[str, Any],
        reason: str | None,
    ) -> dict[str, Any]:
        contract = self._contract(version, self._action_type_index(version, compensation_action))
        names = {parameter.name for parameter in contract.parameters}
        resolved = {
            name: copy.deepcopy(value) for name, value in original.input.items() if name in names
        }
        resolved.update(copy.deepcopy(dict(parameters)))
        for parameter in contract.parameters:
            data_type = parameter.data_type
            if (
                parameter.name not in resolved
                and data_type.get("type") == "objectRef"
                and original.target_object_type == data_type.get("objectType")
                and original.target_primary_key is not None
            ):
                resolved[parameter.name] = {
                    "objectType": original.target_object_type,
                    "primaryKey": original.target_primary_key,
                }
        if reason and "reason" in names:
            resolved["reason"] = reason.strip()
        return resolved

    def _compensation_audit(
        self,
        project: Project,
        original: ActionExecution,
        compensation: ActionExecution,
        *,
        event_type: str,
        grant_id: uuid.UUID | None = None,
    ) -> AuditEvent:
        return AuditEvent(
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=compensation.actor_type,
            actor_id=compensation.actor_id,
            grant_id=grant_id,
            event_type=event_type,
            resource_type="action_execution",
            resource_id=str(original.id),
            before=None,
            after={
                "compensationExecutionId": str(compensation.id),
                "actionType": compensation.action_type,
                "status": compensation.status,
                "reason": compensation.compensation_reason,
            },
            event_metadata={
                "sourceExecutionId": str(original.id),
                "compensationExecutionId": str(compensation.id),
            },
        )

    def _run_approved_execution(
        self,
        execution_id: uuid.UUID,
        principal: Principal,
    ) -> ActionExecutionView:
        """Run an execution whose approval quorum has been reached, exactly once."""

        execution = self._claim_execution(execution_id, from_status=ActionExecutionStatus.APPROVED)
        if execution is None:
            return self._execution_view_by_id(execution_id)
        try:
            self._run_execution(execution, principal)
        except Exception as exc:
            self.session.rollback()
            self._fail_execution(execution.id, exc)
            raise
        return self._execution_view_by_id(execution.id)

    # ------------------------------------------------------------------
    # Approval branch
    # ------------------------------------------------------------------

    def list_executions(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        status: str | None = None,
        action_type: str | None = None,
        actor: str | None = None,
        target_object_type: str | None = None,
        target_primary_key: str | None = None,
        created_from: datetime | None = None,
        created_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ActionExecutionPage:
        """Return the project execution log with stable ordering and filters."""

        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        conditions: list[Any] = [ActionExecution.project_id == project.id]
        if status is not None:
            try:
                status_value = ActionExecutionStatus(status).value
            except ValueError as exc:
                raise ActionValidationFailed(
                    [
                        ActionValidationIssue(
                            path="status",
                            code="INVALID_STATUS",
                            message=f"unsupported execution status: {status}",
                        )
                    ]
                ) from exc
            conditions.append(ActionExecution.status == status_value)
        if action_type:
            conditions.append(ActionExecution.action_type == action_type)
        if actor:
            conditions.append(ActionExecution.actor_subject == actor)
        if target_object_type:
            conditions.append(ActionExecution.target_object_type == target_object_type)
        if target_primary_key:
            conditions.append(ActionExecution.target_primary_key == target_primary_key)
        if created_from is not None:
            conditions.append(ActionExecution.created_at >= _utc(created_from))
        if created_to is not None:
            conditions.append(ActionExecution.created_at <= _utc(created_to))

        total = int(
            self.session.scalar(
                select(func.count()).select_from(ActionExecution).where(*conditions)
            )
            or 0
        )
        rows = self.session.scalars(
            select(ActionExecution)
            .where(*conditions)
            .order_by(ActionExecution.created_at.desc(), ActionExecution.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return ActionExecutionPage(
            items=tuple(self._execution_view(execution) for execution in rows),
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_execution(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
    ) -> ActionExecutionView:
        """Return one execution after enforcing project and role scope."""

        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        execution = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.id == execution_id,
                ActionExecution.project_id == project.id,
            )
        )
        if execution is None:
            raise ActionExecutionNotFound(execution_id)
        return self._execution_view(execution)

    def list_execution_outbox_events(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[OutboxEventView, ...]:
        """Return the outbox events declared by one execution, in side-effect order."""

        execution = self.get_execution(project_id, execution_id, principal)
        result = execution.result if isinstance(execution.result, dict) else {}
        raw_effects = result.get("sideEffects")
        event_ids: list[uuid.UUID] = []
        seen: set[uuid.UUID] = set()
        if isinstance(raw_effects, list):
            for effect in raw_effects:
                if not isinstance(effect, Mapping):
                    continue
                raw_id = effect.get("outboxEventId")
                if not isinstance(raw_id, str):
                    continue
                try:
                    event_id = uuid.UUID(raw_id)
                except ValueError:
                    continue
                if event_id not in seen:
                    seen.add(event_id)
                    event_ids.append(event_id)
        if not event_ids:
            return ()
        rows = self.session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.project_id == project_id,
                OutboxEvent.id.in_(event_ids),
            )
        )
        by_id = {row.id: OutboxEventView.from_record(row) for row in rows}
        return tuple(by_id[event_id] for event_id in event_ids if event_id in by_id)

    def list_approval_inbox(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> ActionExecutionPage:
        """Return pending approvals the principal is allowed to decide."""

        require_role(principal, OPERATOR_ROLES)
        project = self._project(project_id, principal)
        rows = self.session.execute(
            select(ActionExecution, ActionApproval)
            .join(ActionApproval, ActionApproval.execution_id == ActionExecution.id)
            .where(
                ActionExecution.project_id == project.id,
                ActionExecution.status == ActionExecutionStatus.PENDING_APPROVAL.value,
                ActionApproval.status == ActionApprovalStatus.PENDING.value,
            )
            .order_by(ActionExecution.created_at.desc(), ActionExecution.id.desc())
        )
        visible = [
            (execution, approval)
            for execution, approval in rows
            if self._can_approve_with_delegation(principal, approval)
        ]
        page = visible[offset : offset + limit]
        return ActionExecutionPage(
            items=tuple(
                self._execution_view(execution, approval=approval) for execution, approval in page
            ),
            total=len(visible),
            limit=limit,
            offset=offset,
        )

    def approve_execution(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
        *,
        comment: str | None = None,
    ) -> ActionExecutionView:
        """Record an approval vote and advance the stage or run the action."""

        run = False
        with self._write():
            project, execution, approval = self._lock_pending_approval(
                project_id, execution_id, principal
            )
            self._require_approver(principal, approval)
            self._forbid_self_approval(principal, execution)
            if self._has_voted(approval, principal):
                raise ApprovalNotPending(execution.id, "already_voted")

            delegation = self._delegation_for_approval(principal, approval)
            delegated_from = self._delegation_subject(delegation)
            now = datetime.now(UTC)
            before_count = approval.approval_count
            stage_index = approval.current_stage
            self.session.add(
                ActionApprovalVote(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    approval_id=approval.id,
                    voter_actor_type=principal.actor_type.value,
                    voter_actor_id=principal.actor_id,
                    voter_subject=principal.subject,
                    decision="approve",
                    stage_index=stage_index,
                    delegated_from_subject=delegated_from,
                    comment=_clean_comment(comment),
                )
            )
            approval.approval_count += 1
            execution.updated_at = now
            advanced = False
            if approval.approval_count >= approval.quorum:
                stages = approval.stages or []
                next_index = stage_index + 1
                if next_index < len(stages):
                    next_stage = stages[next_index]
                    approval.current_stage = next_index
                    approval.approval_count = 0
                    approval.required_roles = list(next_stage.get("requiredRoles") or ())
                    approval.required_groups = list(next_stage.get("requiredGroups") or ())
                    approval.required_users = list(next_stage.get("requiredUsers") or ())
                    approval.quorum = int(next_stage.get("quorum") or 1)
                    approval.timeout = (
                        next_stage.get("timeout")
                        if isinstance(next_stage.get("timeout"), str)
                        else None
                    )
                    approval.stage_started_at = now
                    approval.stage_reminded_at = None
                    approval.stage_escalated_at = None
                    advanced = True
                    notify_approval_pending(self.session, project, execution, approval)
                else:
                    approval.status = ActionApprovalStatus.APPROVED.value
                    approval.decided_at = now
                    execution.status = ActionExecutionStatus.APPROVED.value
                    run = True
                    notify_approval_result(
                        self.session,
                        project,
                        execution,
                        kind=KIND_APPROVAL_APPROVED,
                        title=f"审批通过：{execution.action_type}",
                        body=f"{execution.action_type} 已通过审批并开始执行。",
                        comment=_clean_comment(comment),
                    )
            self._approval_audit(
                project,
                principal,
                execution,
                approval,
                event_type=(
                    "action.approval.stage_advanced" if advanced else "action.approved"
                ),
                decision="advance" if advanced else "approve",
                comment=_clean_comment(comment),
                before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                before_count=before_count,
                stage_index=stage_index,
                delegated_from=delegated_from,
            )
            self.session.flush()
            view = self._execution_view(execution, approval=approval)

        if run:
            return self._run_approved_execution(execution.id, principal)
        return view

    def reject_execution(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
        *,
        comment: str | None = None,
    ) -> ActionExecutionView:
        """Reject a pending approval; the action performs no business writes."""

        cleaned = _clean_comment(comment)
        if not cleaned:
            raise ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path="comment",
                        code="MISSING_REQUIRED",
                        message="a rejection comment is required",
                    )
                ]
            )
        with self._write():
            project, execution, approval = self._lock_pending_approval(
                project_id, execution_id, principal
            )
            self._require_approver(principal, approval)
            if self._has_voted(approval, principal):
                raise ApprovalNotPending(execution.id, "already_voted")

            delegation = self._delegation_for_approval(principal, approval)
            delegated_from = self._delegation_subject(delegation)
            now = datetime.now(UTC)
            self.session.add(
                ActionApprovalVote(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    approval_id=approval.id,
                    voter_actor_type=principal.actor_type.value,
                    voter_actor_id=principal.actor_id,
                    voter_subject=principal.subject,
                    decision="reject",
                    stage_index=approval.current_stage,
                    delegated_from_subject=delegated_from,
                    comment=cleaned,
                )
            )
            approval.status = ActionApprovalStatus.REJECTED.value
            approval.decided_at = now
            execution.status = ActionExecutionStatus.REJECTED.value
            execution.finished_at = now
            execution.updated_at = now
            notify_approval_result(
                self.session,
                project,
                execution,
                kind=KIND_APPROVAL_REJECTED,
                title=f"审批拒绝：{execution.action_type}",
                body=f"{execution.action_type} 被拒绝，未执行业务写入。",
                comment=cleaned,
            )
            self._approval_audit(
                project,
                principal,
                execution,
                approval,
                event_type="action.rejected",
                decision="reject",
                comment=cleaned,
                before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                before_count=approval.approval_count,
                delegated_from=delegated_from,
            )
            self.session.flush()
            return self._execution_view(execution, approval=approval)

    def cancel_execution(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
        *,
        comment: str | None = None,
    ) -> ActionExecutionView:
        """Cancel the requester's own pending approval."""

        with self._write():
            project, execution, approval = self._lock_pending_approval(
                project_id, execution_id, principal
            )
            if principal.subject != execution.actor_subject:
                raise ActionCancellationForbidden(execution.id)
            now = datetime.now(UTC)
            cleaned = _clean_comment(comment)
            approval.status = ActionApprovalStatus.CANCELLED.value
            approval.decided_at = now
            execution.status = ActionExecutionStatus.CANCELLED.value
            execution.finished_at = now
            execution.updated_at = now
            notify_approval_cancelled(self.session, project, execution, approval)
            self._approval_audit(
                project,
                principal,
                execution,
                approval,
                event_type="action.cancelled",
                decision="cancel",
                comment=cleaned,
                before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                before_count=approval.approval_count,
            )
            self.session.flush()
            return self._execution_view(execution, approval=approval)

    def sweep_approval_sla(self) -> ApprovalSlaSweepResult:
        """Emit one reminder and one escalation notice per approval stage.

        Timings are fractions of the current stage's declared timeout, so
        multi-stage approvals get a fresh SLA when they advance. Notices are
        written in the same transaction as their markers; a second worker tick
        cannot duplicate them because the rows are locked with ``skip_locked``.
        """

        settings = get_settings()
        system = Principal(
            subject="odp-system",
            actor_type=ActorType.SYSTEM,
            roles=frozenset(),
        )
        now = datetime.now(UTC)
        reminded: list[uuid.UUID] = []
        escalated: list[uuid.UUID] = []
        with self._write():
            rows = self.session.execute(
                select(ActionApproval, ActionExecution, Project)
                .join(ActionExecution, ActionApproval.execution_id == ActionExecution.id)
                .join(Project, ActionExecution.project_id == Project.id)
                .where(
                    ActionApproval.status == ActionApprovalStatus.PENDING.value,
                    ActionExecution.status == ActionExecutionStatus.PENDING_APPROVAL.value,
                    ActionApproval.timeout.is_not(None),
                )
                .order_by(ActionApproval.created_at)
                .with_for_update(of=[ActionApproval, ActionExecution], skip_locked=True)
            ).all()
            for approval, execution, project in rows:
                total = parse_duration_seconds(approval.timeout)
                if total is None or total <= 0:
                    continue
                started = approval.stage_started_at or approval.created_at
                elapsed = (now - _utc(started)).total_seconds()
                if elapsed < 0:
                    continue
                remaining = total - elapsed
                progress = elapsed / total
                stage_index = approval.current_stage

                if (
                    progress >= settings.approval_escalation_ratio
                    and approval.stage_escalated_at is None
                ):
                    if approval.stage_reminded_at is None:
                        approval.stage_reminded_at = now
                    approval.stage_escalated_at = now
                    notify_approval_escalated(
                        self.session,
                        project,
                        execution,
                        approval,
                        remaining_seconds=remaining,
                    )
                    self._approval_audit(
                        project,
                        system,
                        execution,
                        approval,
                        event_type="action.approval.escalated",
                        decision="escalate",
                        comment="审批 SLA 即将到期，已升级给租户管理员",
                        before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                        before_count=approval.approval_count,
                        auto=True,
                        stage_index=stage_index,
                    )
                    escalated.append(execution.id)
                elif (
                    progress >= settings.approval_reminder_ratio
                    and approval.stage_reminded_at is None
                ):
                    approval.stage_reminded_at = now
                    notify_approval_reminder(
                        self.session,
                        project,
                        execution,
                        approval,
                        remaining_seconds=remaining,
                    )
                    self._approval_audit(
                        project,
                        system,
                        execution,
                        approval,
                        event_type="action.approval.reminded",
                        decision="remind",
                        comment="审批 SLA 即将到期，已提醒当前审批人",
                        before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                        before_count=approval.approval_count,
                        auto=True,
                        stage_index=stage_index,
                    )
                    reminded.append(execution.id)
            if reminded or escalated:
                self.session.flush()
        return ApprovalSlaSweepResult(
            reminded=tuple(reminded), escalated=tuple(escalated)
        )

    def cancel_expired_approvals(self) -> list[uuid.UUID]:
        """Auto-cancel pending approvals whose timeout window has elapsed.

        Called by the worker sweep across all tenants and projects; the audit
        trail records a system actor with ``auto: true`` so automated cancels
        stay distinguishable from human ones.
        """

        system = Principal(
            subject="odp-system",
            actor_type=ActorType.SYSTEM,
            roles=frozenset(),
        )
        cancelled: list[uuid.UUID] = []
        with self._write():
            now = datetime.now(UTC)
            rows = self.session.execute(
                select(ActionApproval, ActionExecution, Project)
                .join(ActionExecution, ActionApproval.execution_id == ActionExecution.id)
                .join(Project, ActionExecution.project_id == Project.id)
                .where(
                    ActionApproval.status == ActionApprovalStatus.PENDING.value,
                    ActionExecution.status == ActionExecutionStatus.PENDING_APPROVAL.value,
                    ActionApproval.timeout.is_not(None),
                )
                .order_by(ActionApproval.created_at)
                .with_for_update(of=[ActionApproval, ActionExecution], skip_locked=True)
            ).all()
            for approval, execution, project in rows:
                seconds = parse_duration_seconds(approval.timeout)
                if seconds is None:
                    continue
                stage_started_at = approval.stage_started_at or approval.created_at
                expires_at = _utc(stage_started_at) + timedelta(seconds=seconds)
                if now < expires_at:
                    continue
                approval.status = ActionApprovalStatus.CANCELLED.value
                approval.decided_at = now
                execution.status = ActionExecutionStatus.CANCELLED.value
                execution.finished_at = now
                execution.updated_at = now
                notify_approval_cancelled(
                    self.session, project, execution, approval, auto=True
                )
                self._approval_audit(
                    project,
                    system,
                    execution,
                    approval,
                    event_type="action.cancelled",
                    decision="cancel",
                    comment=f"超时自动取消（timeout {approval.timeout}）",
                    before_status=ActionExecutionStatus.PENDING_APPROVAL.value,
                    before_count=approval.approval_count,
                    auto=True,
                )
                cancelled.append(execution.id)
            if cancelled:
                self.session.flush()
            return cancelled

    def _lock_pending_approval(
        self,
        project_id: uuid.UUID,
        execution_id: uuid.UUID,
        principal: Principal,
    ) -> tuple[Project, ActionExecution, ActionApproval]:
        require_role(principal, OPERATOR_ROLES)
        project = self._project(project_id, principal)
        execution = self.session.scalar(
            select(ActionExecution)
            .where(
                ActionExecution.id == execution_id,
                ActionExecution.project_id == project.id,
            )
            .with_for_update()
        )
        if execution is None:
            raise ActionExecutionNotFound(execution_id)
        approval = self.session.scalar(
            select(ActionApproval)
            .where(ActionApproval.execution_id == execution.id)
            .with_for_update()
        )
        if (
            approval is None
            or execution.status != ActionExecutionStatus.PENDING_APPROVAL.value
            or approval.status != ActionApprovalStatus.PENDING.value
        ):
            raise ApprovalNotPending(execution.id, execution.status)
        return project, execution, approval

    @staticmethod
    def _can_approve(principal: Principal, approval: ActionApproval) -> bool:
        if not principal.roles.isdisjoint(MANAGER_ROLES):
            return True
        required_roles = set(approval.required_roles or ())
        required_groups = set(approval.required_groups or ())
        required_users = set(approval.required_users or ())
        if not required_roles and not required_groups and not required_users:
            return True
        if principal.subject in required_users:
            return True
        principal_roles = {role.value for role in principal.roles}
        principal_groups = set(principal.groups)
        return bool(principal_roles & required_roles) or bool(principal_groups & required_groups)

    def _delegator_principal(
        self,
        user_id: uuid.UUID,
        tenant_id: uuid.UUID,
    ) -> Principal | None:
        membership = self.session.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
                Membership.status == "active",
            )
        )
        user = self.session.get(User, user_id)
        if membership is None or user is None:
            return None
        group_names = self.session.scalars(
            select(Group.name)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(Group.tenant_id == tenant_id, GroupMember.user_id == user_id)
        ).all()
        return Principal(
            subject=user.email,
            actor_type=ActorType.USER,
            roles=frozenset({Role(membership.role)}),
            tenant_id=tenant_id,
            actor_id=user_id,
            groups=frozenset(group_names),
        )

    def _delegation_for_approval(
        self,
        principal: Principal,
        approval: ActionApproval,
    ) -> ApprovalDelegation | None:
        """Active delegation whose original approver is eligible for this stage."""

        delegate_id = principal_user_id(self.session, principal)
        if delegate_id is None:
            return None
        for record in active_delegations(self.session, approval.tenant_id):
            if record.to_user_id != delegate_id:
                continue
            delegator = self._delegator_principal(record.from_user_id, approval.tenant_id)
            if delegator is not None and self._can_approve(delegator, approval):
                return record
        return None

    def _delegation_subject(self, delegation: ApprovalDelegation | None) -> str | None:
        if delegation is None:
            return None
        user = self.session.get(User, delegation.from_user_id)
        return user.email if user is not None else None

    def _can_approve_with_delegation(
        self, principal: Principal, approval: ActionApproval
    ) -> bool:
        return self._can_approve(principal, approval) or (
            self._delegation_for_approval(principal, approval) is not None
        )

    def _require_approver(self, principal: Principal, approval: ActionApproval) -> None:
        if self._can_approve_with_delegation(principal, approval):
            return
        raise ActionApprovalPermissionDenied(
            approval.required_roles,
            approval.required_groups,
            sorted(role.value for role in principal.roles),
            sorted(principal.groups),
        )

    def _has_voted(self, approval: ActionApproval, principal: Principal) -> bool:
        return (
            self.session.scalar(
                select(ActionApprovalVote.id).where(
                    ActionApprovalVote.approval_id == approval.id,
                    ActionApprovalVote.stage_index == approval.current_stage,
                    ActionApprovalVote.voter_subject == principal.subject,
                )
            )
            is not None
        )

    @staticmethod
    def _forbid_self_approval(principal: Principal, execution: ActionExecution) -> None:
        governance = execution.action_config.get("governance")
        governance = governance if isinstance(governance, dict) else {}
        if (
            governance.get("riskTier") in {"high", "critical"}
            and principal.subject == execution.actor_subject
        ):
            raise SelfApprovalForbidden(execution.id)

    def _approval_audit(
        self,
        project: Project,
        principal: Principal,
        execution: ActionExecution,
        approval: ActionApproval,
        *,
        event_type: str,
        decision: str,
        comment: str | None,
        before_status: str,
        before_count: int,
        auto: bool = False,
        stage_index: int | None = None,
        delegated_from: str | None = None,
    ) -> None:
        stages = approval.stages or []
        stage_count = len(stages) or 1
        position = approval.current_stage if stage_index is None else stage_index
        stage_name = (
            str(stages[position].get("name") or f"第 {position + 1} 级")
            if 0 <= position < len(stages)
            else f"第 {position + 1} 级"
        )
        after_position = approval.current_stage
        after_stage_name = (
            str(stages[after_position].get("name") or f"第 {after_position + 1} 级")
            if 0 <= after_position < len(stages)
            else stage_name
        )
        audit = AuditEvent(
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            grant_id=principal.grant_id,
            event_type=event_type,
            resource_type="action_execution",
            resource_id=str(execution.id),
            before={
                "status": before_status,
                "approvalStatus": ActionApprovalStatus.PENDING.value,
                "approvalCount": before_count,
                "stageIndex": position,
                "stageName": stage_name,
                "stageCount": stage_count,
                "delegatedFrom": delegated_from,
            },
            after={
                "status": execution.status,
                "approvalStatus": approval.status,
                "approvalCount": approval.approval_count,
                "decision": decision,
                "comment": comment,
                "stageIndex": after_position,
                "stageName": after_stage_name,
                "stageCount": stage_count,
                "delegatedFrom": delegated_from,
            },
            event_metadata={
                "actionType": execution.action_type,
                "actionVersion": execution.action_version,
                "approvalId": str(approval.id),
                "stageIndex": position,
                "stageName": stage_name,
                "stageCount": stage_count,
                "delegatedFrom": delegated_from,
                **({"auto": True} if auto else {}),
            },
        )
        self.session.add(audit)
        self.session.flush()
        execution.audit_event_ids = [*execution.audit_event_ids, str(audit.id)]

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @contextmanager
    def _write(self) -> Iterator[None]:
        try:
            yield
            self.session.commit()
        except Exception:
            self.session.rollback()
            raise

    def _claim_execution(
        self,
        execution_id: uuid.UUID,
        *,
        from_status: ActionExecutionStatus = ActionExecutionStatus.PENDING,
    ) -> ActionExecution | None:
        now = datetime.now(UTC)
        result = self.session.execute(
            update(ActionExecution)
            .where(
                ActionExecution.id == execution_id,
                ActionExecution.status == from_status.value,
            )
            .values(
                status=ActionExecutionStatus.RUNNING.value,
                started_at=now,
                updated_at=now,
            )
        )
        if getattr(result, "rowcount", 0) != 1:
            self.session.rollback()
            return None
        self.session.commit()
        return self.session.get(ActionExecution, execution_id)

    def _execution_view_by_id(self, execution_id: uuid.UUID) -> ActionExecutionView:
        execution = self.session.get(ActionExecution, execution_id)
        if execution is None:
            raise ActionExecutionNotFound(execution_id)
        return self._execution_view(execution)

    def _run_execution(self, execution: ActionExecution, principal: Principal) -> None:
        project = self.session.get(Project, execution.project_id)
        if project is None:
            raise ProjectNotFound(execution.project_id)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ActionProjectArchived(project.id)

        version = self._require_published(project)
        contract = self._contract_from_config(
            version, execution.action_type, execution.action_config
        )
        target_record = self._target_record(project.id, contract, execution.input)
        context = self._cel_context(
            project,
            version,
            contract,
            execution.input,
            target_record,
            principal,
            action_id=execution.id,
        )
        self._validate_parameter_rules(contract, execution.input, context)
        warnings = self._evaluate_criteria(contract, context)
        result = self._execute_rules(
            project,
            version,
            contract,
            execution,
            principal,
            context,
        )
        if warnings:
            result["warnings"] = warnings

        now = datetime.now(UTC)
        execution.started_at = execution.started_at or now
        execution.finished_at = now
        execution.status = ActionExecutionStatus.SUCCEEDED.value
        execution.result = copy.deepcopy(result)
        self.session.flush()
        for rule in result.get("rules") or []:
            if (
                isinstance(rule, dict)
                and isinstance(rule.get("objectType"), str)
                and isinstance(rule.get("primaryKey"), str)
            ):
                enqueue_semantic_index_object(
                    self.session,
                    project.id,
                    str(rule["objectType"]),
                    str(rule["primaryKey"]),
                )

        audit = self._execution_audit(
            project,
            execution,
            event_type="action.succeeded",
            after={"result": copy.deepcopy(result)},
            grant_id=principal.grant_id,
        )
        self.session.add(audit)
        self.session.flush()
        execution.audit_event_ids = [*execution.audit_event_ids, str(audit.id)]
        if execution.compensates_execution_id is not None:
            source = self.session.get(ActionExecution, execution.compensates_execution_id)
            if source is not None:
                compensation_audit = self._compensation_audit(
                    project,
                    source,
                    execution,
                    event_type="action.compensated",
                    grant_id=principal.grant_id,
                )
                self.session.add(compensation_audit)
                self.session.flush()
                source.audit_event_ids = [
                    *source.audit_event_ids,
                    str(compensation_audit.id),
                ]
        self.session.commit()

    def _fail_execution(self, execution_id: uuid.UUID, exc: Exception) -> None:
        execution = self.session.get(ActionExecution, execution_id)
        if execution is None:
            return
        now = datetime.now(UTC)
        if isinstance(exc, OntologyServiceError):
            code = exc.code
            message = exc.message
            details = copy.deepcopy(exc.details)
        else:
            code = "INTERNAL_ERROR"
            message = "action execution failed"
            details = [{"error": str(exc)}]
        execution.status = ActionExecutionStatus.FAILED.value
        execution.error = {"code": code, "message": message, "details": details}
        execution.started_at = execution.started_at or now
        execution.finished_at = now
        self.session.flush()

        project = self.session.get(Project, execution.project_id)
        if project is not None:
            audit = self._execution_audit(
                project,
                execution,
                event_type="action.failed",
                after={"error": copy.deepcopy(execution.error)},
            )
            self.session.add(audit)
            self.session.flush()
            execution.audit_event_ids = [*execution.audit_event_ids, str(audit.id)]
            notify_action_failed(self.session, project, execution)
        self.session.commit()

    def _execution_audit(
        self,
        project: Project,
        execution: ActionExecution,
        *,
        event_type: str,
        after: dict[str, Any],
        grant_id: uuid.UUID | None = None,
    ) -> AuditEvent:
        return AuditEvent(
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=execution.actor_type,
            actor_id=execution.actor_id,
            grant_id=grant_id,
            event_type=event_type,
            resource_type="action_execution",
            resource_id=str(execution.id),
            before=None,
            after=after,
            event_metadata={
                "actionType": execution.action_type,
                "actionVersion": execution.action_version,
                "idempotencyKey": execution.idempotency_key,
            },
        )

    # ------------------------------------------------------------------
    # CEL context and validation
    # ------------------------------------------------------------------

    def _cel_context(
        self,
        project: Project,
        version: OntologyVersion,
        contract: ActionContract,
        parameters: Mapping[str, Any],
        target_record: ObjectRecord | None,
        principal: Principal,
        *,
        action_id: uuid.UUID | None,
    ) -> dict[str, Any]:
        shared_types = shared_types_for(version)
        object_types = self._object_type_map(version)
        context: dict[str, Any] = {
            "user": {
                "subject": principal.subject,
                "actorType": principal.actor_type.value,
                "roles": sorted(role.value for role in principal.roles),
                "groups": list(getattr(principal, "groups", ()) or ()),
                "tenantId": str(principal.tenant_id) if principal.tenant_id else None,
                "actorId": str(principal.actor_id) if principal.actor_id else None,
            },
            "now": datetime.now(UTC),
            "action": {
                "id": str(action_id) if action_id is not None else "",
                "type": contract.action_type,
                "version": contract.version,
            },
        }
        for parameter in contract.parameters:
            value = parameters.get(parameter.name)
            if value is None:
                context[parameter.name] = None
                continue
            if parameter.multiple and isinstance(value, list):
                context[parameter.name] = [
                    self._cel_parameter_value(
                        project.id,
                        parameter.data_type,
                        item,
                        object_types,
                        shared_types,
                    )
                    for item in value
                ]
            else:
                context[parameter.name] = self._cel_parameter_value(
                    project.id,
                    parameter.data_type,
                    value,
                    object_types,
                    shared_types,
                )
        if target_record is not None and contract.target_parameter is not None:
            index = object_types.get(target_record.object_type)
            if index is not None:
                context[contract.target_parameter] = self._object_context(
                    target_record, index, shared_types
                )
        return context

    def _cel_parameter_value(
        self,
        project_id: uuid.UUID,
        data_type: Mapping[str, Any],
        value: Any,
        object_types: Mapping[str, ObjectTypeIndex],
        shared_types: Mapping[str, Mapping[str, Any]],
    ) -> Any:
        if isinstance(value, dict) and data_type.get("type") == "objectRef":
            object_type = value.get("objectType") or data_type.get("objectType")
            primary_key = value.get("primaryKey")
            if isinstance(primary_key, (str, int)) and isinstance(object_type, str):
                index = object_types.get(object_type)
                if index is None:
                    raise ObjectTypeNotFound(object_type)
                record = self._active_record(project_id, object_type, str(primary_key))
                return self._object_context(record, index, shared_types)
        return _cel_value(value, data_type, shared_types)

    def _object_context(
        self,
        record: ObjectRecord,
        index: ObjectTypeIndex,
        shared_types: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        properties = property_map(index.config_json)
        data = {
            name: _cel_value(
                value,
                properties.get(name, {}).get("dataType")
                if isinstance(properties.get(name), dict)
                else {},
                shared_types,
            )
            for name, value in record.data.items()
        }
        data.update(
            {
                "id": str(record.id),
                "objectType": record.object_type,
                "primaryKey": record.primary_key,
                "title": record.title,
                "revision": record.revision,
            }
        )
        return data

    def _validate_parameter_rules(
        self,
        contract: ActionContract,
        parameters: Mapping[str, Any],
        context: Mapping[str, Any],
    ) -> None:
        issues: list[ActionValidationIssue] = []
        for parameter in contract.parameters:
            validation = parameter.validation
            if not isinstance(validation, dict):
                continue
            engine = validation.get("engine")
            expression = validation.get("expression")
            if not isinstance(expression, str) or not expression:
                continue
            value = parameters.get(parameter.name)
            if value is None:
                continue
            values = value if parameter.multiple and isinstance(value, list) else [value]
            for position, item in enumerate(values):
                path = f"parameters.{parameter.name}"
                if parameter.multiple:
                    path = f"{path}[{position}]"
                if engine == "regex":
                    try:
                        matched = (
                            isinstance(item, str) and re.fullmatch(expression, item) is not None
                        )
                    except re.error as exc:
                        raise ActionContractInvalid(
                            f"invalid regex validation for {parameter.name}: {exc}"
                        ) from exc
                    if not matched:
                        issues.append(
                            ActionValidationIssue(
                                path=path,
                                code="INVALID_FORMAT",
                                message=str(
                                    validation.get("message")
                                    or f"{parameter.name} does not match the required pattern"
                                ),
                            )
                        )
                elif engine == "cel":
                    item_context = dict(context)
                    item_context[parameter.name] = item
                    try:
                        passed = bool(evaluate_cel(expression, item_context))
                    except CelError as exc:
                        issues.append(
                            ActionValidationIssue(
                                path=path,
                                code="CEL_ERROR",
                                message=exc.message,
                            )
                        )
                        continue
                    if not passed:
                        issues.append(
                            ActionValidationIssue(
                                path=path,
                                code="VALIDATION_FAILED",
                                message=str(
                                    validation.get("message")
                                    or f"{parameter.name} failed validation"
                                ),
                            )
                        )
                else:
                    issues.append(
                        ActionValidationIssue(
                            path=path,
                            code="UNSUPPORTED_VALIDATION",
                            message=f"unsupported validation engine: {engine}",
                        )
                    )
        if issues:
            raise ActionValidationFailed(issues)

    def _evaluate_criteria(
        self,
        contract: ActionContract,
        context: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        errors: list[dict[str, Any]] = []
        warnings: list[dict[str, Any]] = []
        for position, criterion in enumerate(contract.submission_criteria):
            engine = criterion.get("engine")
            expression = criterion.get("expression")
            severity = criterion.get("severity", "error")
            path = f"submissionCriteria[{position}]"
            if engine != "cel" or not isinstance(expression, str):
                errors.append(
                    {
                        "path": path,
                        "expression": expression,
                        "message": f"unsupported submission criterion engine: {engine}",
                        "severity": severity,
                    }
                )
                continue
            try:
                passed = bool(evaluate_cel(expression, dict(context)))
            except CelError as exc:
                issue = {
                    "path": path,
                    "expression": expression,
                    "message": exc.message,
                    "severity": severity,
                }
                (warnings if severity == "warning" else errors).append(issue)
                continue
            if not passed:
                issue = {
                    "path": path,
                    "expression": expression,
                    "message": str(criterion.get("message") or "submission criterion failed"),
                    "severity": severity,
                }
                (warnings if severity == "warning" else errors).append(issue)
        if errors:
            raise ActionCriterionFailed(errors)
        return warnings

    # ------------------------------------------------------------------
    # Rule execution
    # ------------------------------------------------------------------

    def _expand_function_rules(
        self,
        version: OntologyVersion,
        rules: Sequence[Mapping[str, Any]],
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        staged: Mapping[str, Mapping[str, dict[str, Any]]] | None = None,
        audit: tuple[Project, Principal] | None = None,
    ) -> list[dict[str, Any]]:
        """Expand function rules into the primitive rules they produce.

        Function output may be one edit map, a list of edit maps, or a map with
        an ``edits`` list. Only the existing primitive rule shapes are accepted;
        staged writes therefore share the same validation and transaction.
        """

        functions = functions_for(version.schema_json)
        expanded: list[dict[str, Any]] = []
        for index, rule in enumerate(rules):
            if rule.get("type") != "function":
                expanded.append(dict(rule))
                continue
            name = rule.get("function")
            contract = functions.get(name) if isinstance(name, str) else None
            if contract is None:
                raise ActionRuleNotSupported(index, f"function:{name}")
            inputs = {
                key: self._resolve_value(
                    value,
                    context,
                    created,
                    index=index,
                    rule_type="function",
                    staged=staged,
                )
                for key, value in (rule.get("inputs") or {}).items()
                if isinstance(key, str)
            }
            try:
                output = call_function(contract, inputs)
            except FunctionError as exc:
                raise ActionRuleFailed(index, "function", str(exc)) from exc
            if isinstance(output, dict) and isinstance(output.get("edits"), list):
                edits = output["edits"]
            elif isinstance(output, list):
                edits = output
            elif isinstance(output, dict):
                edits = [output]
            else:
                raise ActionRuleFailed(index, "function", "function must return rule edits")
            for edit in edits:
                if not isinstance(edit, dict) or edit.get("type") not in {
                    "modifyObject",
                    "createObject",
                    "deleteObject",
                    "createLink",
                    "deleteLink",
                }:
                    raise ActionRuleFailed(
                        index, "function", "function returned an unsupported edit"
                    )
                expanded.append(dict(edit))
            if audit is not None:
                project, principal = audit
                self.session.add(
                    AuditEvent(
                        tenant_id=project.tenant_id,
                        project_id=project.id,
                        actor_type=principal.actor_type.value,
                        actor_id=principal.actor_id,
                        event_type="function.called",
                        resource_type="function",
                        resource_id=contract.api_name,
                        event_metadata={"version": contract.version, "via": "action"},
                    )
                )
        return expanded

    def _execute_rules(
        self,
        project: Project,
        version: OntologyVersion,
        contract: ActionContract,
        execution: ActionExecution,
        principal: Principal,
        context: dict[str, Any],
    ) -> dict[str, Any]:
        shared_types = shared_types_for(version)
        object_types = self._object_type_map(version)
        link_types = self._link_type_map(version)
        created: dict[str, dict[str, Any]] = {}
        staged: dict[str, dict[str, dict[str, Any]]] = {}
        records: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        outcomes: list[dict[str, Any]] = []

        # Functions are expanded when reached, in declaration order, so a
        # later function can read edits staged by an earlier rule
        # (read-your-writes). All edits still share the one action transaction.
        pending_rules: list[dict[str, Any]] = [dict(rule) for rule in contract.rules]
        index = 0
        while pending_rules:
            rule = pending_rules.pop(0)
            if rule.get("type") == "function":
                pending_rules = [
                    *self._expand_function_rules(
                        version,
                        [rule],
                        context,
                        created,
                        staged=staged,
                        audit=(project, principal),
                    ),
                    *pending_rules,
                ]
                continue
            rule_type = rule.get("type")
            if rule_type == "modifyObject":
                record = self._rule_object(
                    rule.get("object"),
                    context,
                    created,
                    project.id,
                    object_types,
                    index,
                    "modifyObject",
                    staged=staged,
                )
                assignments = self._resolve_assignments(
                    rule.get("assignments"),
                    context,
                    created,
                    index,
                    "modifyObject",
                    staged=staged,
                )
                type_index = object_types.get(record.object_type)
                if type_index is None:
                    raise ObjectTypeNotFound(record.object_type)
                before = ObjectView.from_record(record)
                data, issues = build_object_data(
                    type_index.config_json,
                    dict(shared_types),
                    assignments,
                    existing=record.data,
                    allow_form_hidden=True,
                    quality_rules=quality_rules_for(version),
                )
                if issues:
                    raise ObjectValidationFailed(issues)
                primary_key = str(data[type_index.primary_key])
                self._check_unique(
                    type_index,
                    project.id,
                    data,
                    primary_key,
                    exclude_id=record.id,
                )
                now = datetime.now(UTC)
                record.data = data
                staged.setdefault(record.object_type, {})[record.primary_key] = copy.deepcopy(data)
                record.title = title_for(type_index.config_json, data, primary_key)
                record.search_vector = _search_vector_expression(
                    property_map(type_index.config_json),
                    dict(shared_types),
                    record.title,
                    primary_key,
                    data,
                )
                record.revision += 1
                record.updated_at = now
                self.session.flush()
                self._object_audit(
                    project,
                    principal,
                    execution,
                    "object.updated",
                    record,
                    before=before,
                )
                view = ObjectView.from_record(record).to_dict()
                records.append(view)
                outcomes.append(
                    {
                        "index": index,
                        "type": rule_type,
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "revision": record.revision,
                    }
                )
            elif rule_type == "createObject":
                object_type = rule.get("objectType")
                if not isinstance(object_type, str):
                    raise ActionRuleFailed(index, rule_type, "createObject requires objectType")
                type_index = object_types.get(object_type)
                if type_index is None:
                    raise ObjectTypeNotFound(object_type)
                assignments = self._resolve_assignments(
                    rule.get("assignments"),
                    context,
                    created,
                    index,
                    "createObject",
                    staged=staged,
                )
                data, issues = build_object_data(
                    type_index.config_json,
                    dict(shared_types),
                    assignments,
                    allow_form_hidden=True,
                    quality_rules=quality_rules_for(version),
                )
                if issues:
                    raise ObjectValidationFailed(issues)
                primary_key = str(data[type_index.primary_key])
                self._check_unique(type_index, project.id, data, primary_key)
                now = datetime.now(UTC)
                record_id: uuid.UUID | None = None
                if rule.get("id") is not None:
                    raw_id = self._resolve_value(
                        rule.get("id"),
                        context,
                        created,
                        index=index,
                        rule_type=rule_type,
                        staged=staged,
                    )
                    try:
                        record_id = uuid.UUID(str(raw_id))
                    except ValueError as exc:
                        raise ActionRuleFailed(
                            index, rule_type, "createObject id must be a UUID"
                        ) from exc
                record = ObjectRecord(
                    id=record_id or uuid7(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    object_type=object_type,
                    primary_key=primary_key,
                    title=title_for(type_index.config_json, data, primary_key),
                    data=data,
                    revision=1,
                    created_at=now,
                    updated_at=now,
                    search_vector=_search_vector_expression(
                        property_map(type_index.config_json),
                        dict(shared_types),
                        title_for(type_index.config_json, data, primary_key),
                        primary_key,
                        data,
                    ),
                )
                self.session.add(record)
                try:
                    self.session.flush()
                except IntegrityError as exc:
                    raise ObjectValidationFailed(
                        [
                            ObjectValidationIssue(
                                path=f"data.{type_index.primary_key}",
                                code="DUPLICATE_VALUE",
                                message="an object with this primary key already exists",
                            )
                        ]
                    ) from exc
                self._object_audit(
                    project,
                    principal,
                    execution,
                    "object.created",
                    record,
                    before=None,
                )
                created[object_type] = self._object_context(record, type_index, shared_types)
                staged.setdefault(object_type, {})[primary_key] = copy.deepcopy(data)
                view = ObjectView.from_record(record).to_dict()
                records.append(view)
                outcomes.append(
                    {
                        "index": index,
                        "type": rule_type,
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "revision": record.revision,
                    }
                )
            elif rule_type == "deleteObject":
                record = self._rule_object(
                    rule.get("object"),
                    context,
                    created,
                    project.id,
                    object_types,
                    index,
                    "deleteObject",
                    staged=staged,
                )
                before = ObjectView.from_record(record)
                now = datetime.now(UTC)
                record.deleted_at = now
                record.revision += 1
                record.updated_at = now
                staged.get(record.object_type, {}).pop(record.primary_key, None)
                self.session.flush()
                self._object_audit(
                    project,
                    principal,
                    execution,
                    "object.archived",
                    record,
                    before=before,
                )
                view = ObjectView.from_record(record).to_dict()
                records.append(view)
                outcomes.append(
                    {
                        "index": index,
                        "type": rule_type,
                        "objectType": record.object_type,
                        "primaryKey": record.primary_key,
                        "revision": record.revision,
                    }
                )
            elif rule_type in {"createLink", "deleteLink"}:
                link_type = rule.get("linkType")
                if not isinstance(link_type, str):
                    raise ActionRuleFailed(index, rule_type, "link rule requires linkType")
                link_index = link_types.get(link_type)
                if link_index is None:
                    raise ActionRuleFailed(index, rule_type, f"link type not found: {link_type}")
                from_record = self._rule_object(
                    rule.get("from"),
                    context,
                    created,
                    project.id,
                    object_types,
                    index,
                    rule_type,
                    expected_type=link_index.from_type,
                    staged=staged,
                )
                to_record = self._rule_object(
                    rule.get("to"),
                    context,
                    created,
                    project.id,
                    object_types,
                    index,
                    rule_type,
                    expected_type=link_index.to_type,
                    staged=staged,
                )
                if from_record.object_type != link_index.from_type:
                    raise ActionRuleFailed(
                        index,
                        rule_type,
                        f"link from must be {link_index.from_type}, got {from_record.object_type}",
                    )
                if to_record.object_type != link_index.to_type:
                    raise ActionRuleFailed(
                        index,
                        rule_type,
                        f"link to must be {link_index.to_type}, got {to_record.object_type}",
                    )
                existing = self.session.scalar(
                    select(ObjectLink).where(
                        ObjectLink.project_id == project.id,
                        ObjectLink.link_type == link_type,
                        ObjectLink.from_object_id == from_record.id,
                        ObjectLink.to_object_id == to_record.id,
                    )
                )
                if rule_type == "createLink":
                    if existing is None:
                        self.session.add(
                            ObjectLink(
                                tenant_id=project.tenant_id,
                                project_id=project.id,
                                link_type=link_type,
                                from_object_id=from_record.id,
                                to_object_id=to_record.id,
                            )
                        )
                        self.session.flush()
                    links.append(
                        {
                            "linkType": link_type,
                            "from": str(from_record.id),
                            "to": str(to_record.id),
                        }
                    )
                elif existing is not None:
                    self.session.delete(existing)
                    self.session.flush()
                outcomes.append(
                    {
                        "index": index,
                        "type": rule_type,
                        "linkType": link_type,
                        "from": str(from_record.id),
                        "to": str(to_record.id),
                    }
                )
            else:
                raise ActionRuleNotSupported(index, str(rule_type))
            index += 1

        side_effects = self._write_side_effects(project, contract, execution, context, created)
        return {
            "rules": outcomes,
            "objects": records,
            "links": links,
            "sideEffects": side_effects,
        }

    def _write_side_effects(
        self,
        project: Project,
        contract: ActionContract,
        execution: ActionExecution,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Write one transactional outbox row per declared side effect."""

        written: list[dict[str, Any]] = []
        used_keys: set[str] = set()
        for index, effect in enumerate(contract.side_effects):
            if not isinstance(effect, Mapping):
                continue
            effect_type = str(effect.get("type") or "event")
            delivery = str(effect.get("delivery") or "outbox")
            topic = effect.get("topic")
            if not isinstance(topic, str) or not topic:
                topic = str(effect.get("url") or effect_type)
            binding: dict[str, Any] = {}
            try:
                payload = self._resolve_side_effect_value(
                    effect.get("payload") or {},
                    context,
                    created,
                    index=index,
                )
                if effect_type == "postgres":
                    binding = self._postgres_side_effect_payload(
                        project,
                        effect,
                        context,
                        created,
                        index=index,
                    )
                elif effect_type in {"jdbc", "odata"}:
                    binding = self._protocol_side_effect_payload(
                        project,
                        effect,
                        context,
                        created,
                        index=index,
                    )
                raw_key = effect.get("idempotencyKey")
                if isinstance(raw_key, str) and raw_key:
                    key = self._resolve_side_effect_template(raw_key, context, created, index=index)
                else:
                    key = f"{execution.action_type}:{execution.id}:{index}"
            except ActionRuleFailed as exc:
                raise ActionValidationFailed(
                    [
                        ActionValidationIssue(
                            path=f"sideEffects[{index}]",
                            code="INVALID_SIDE_EFFECT",
                            message=exc.message,
                        )
                    ]
                ) from exc

            if not isinstance(payload, dict):
                payload = {"value": payload}
            if effect_type in {"postgres", "jdbc", "odata"} and not isinstance(
                effect.get("topic"), str
            ):
                target = binding.get("table") or binding.get("procedure")
                topic = f"{effect_type}.{target}" if target else effect_type
            retry = effect.get("retry")
            if effect_type != "event" or delivery != "outbox" or isinstance(retry, Mapping):
                wrapped: dict[str, Any] = {
                    "type": effect_type,
                    "delivery": delivery,
                    "url": effect.get("url"),
                    "template": effect.get("template"),
                    "payload": payload,
                }
                wrapped.update(binding)
                if isinstance(retry, Mapping):
                    wrapped["retry"] = copy.deepcopy(dict(retry))
                payload = wrapped
            if key in used_keys:
                key = f"{key}:{index}"
            used_keys.add(key)
            if len(key) > 255:
                key = hashlib.sha256(key.encode("utf-8")).hexdigest()

            event = OutboxEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                topic=topic[:120],
                payload=copy.deepcopy(payload),
                status="pending",
                idempotency_key=key,
            )
            self.session.add(event)
            self.session.flush()
            written.append(
                {
                    "index": index,
                    "type": effect_type,
                    "delivery": delivery,
                    "topic": topic[:120],
                    "idempotencyKey": key,
                    "outboxEventId": str(event.id),
                }
            )
        return written

    def _postgres_side_effect_payload(
        self,
        project: Project,
        effect: Mapping[str, Any],
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        index: int,
    ) -> dict[str, Any]:
        """Resolve a PostgreSQL writeback binding into an outbox-safe payload."""

        def invalid(message: str) -> ActionValidationFailed:
            return ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path=f"sideEffects[{index}]",
                        code="INVALID_SIDE_EFFECT",
                        message=message,
                    )
                ]
            )

        connection_name = effect.get("connection")
        if not isinstance(connection_name, str) or not connection_name.strip():
            raise invalid("postgres side effect requires a connection name")
        connection = self.session.scalar(
            select(Connection).where(
                Connection.project_id == project.id,
                Connection.name == connection_name.strip(),
            )
        )
        if connection is None:
            raise invalid(f"postgres connection not found: {connection_name}")
        if connection.type != "postgresql":
            raise invalid(
                f"connection {connection.name!r} is {connection.type!r}, not 'postgresql'"
            )

        operation = effect.get("operation")
        if not isinstance(operation, str) or operation not in _POSTGRES_OPERATIONS:
            raise invalid(f"unsupported postgres operation: {operation!r}")
        binding: dict[str, Any] = {
            "connectionId": str(connection.id),
            "connection": connection.name,
            "operation": operation,
        }

        schema = effect.get("schema")
        if schema is not None:
            if not isinstance(schema, str) or not _IDENTIFIER_PATTERN.fullmatch(schema):
                raise invalid(f"invalid postgres schema: {schema!r}")
            binding["schema"] = schema

        if operation == "call":
            procedure = effect.get("procedure")
            if not isinstance(procedure, str) or not _IDENTIFIER_PATTERN.fullmatch(procedure):
                raise invalid(f"invalid postgres procedure: {procedure!r}")
            arguments = self._resolve_side_effect_value(
                effect.get("arguments") or {},
                context,
                created,
                index=index,
            )
            if not isinstance(arguments, dict):
                raise invalid("postgres arguments must be an object")
            binding["procedure"] = procedure
            binding["arguments"] = arguments
            return binding

        table = effect.get("table")
        if not isinstance(table, str) or not _IDENTIFIER_PATTERN.fullmatch(table):
            raise invalid(f"invalid postgres table: {table!r}")
        values = self._resolve_side_effect_value(
            effect.get("values") or {},
            context,
            created,
            index=index,
        )
        if not isinstance(values, dict) or not values:
            raise invalid("postgres side effect requires values")
        keys = effect.get("keys")
        if keys is not None:
            if (
                not isinstance(keys, list)
                or not keys
                or not all(
                    isinstance(key, str) and _IDENTIFIER_PATTERN.fullmatch(key) for key in keys
                )
            ):
                raise invalid("postgres keys must be a non-empty array of columns")
            binding["keys"] = list(keys)
        elif operation in {"update", "upsert"}:
            raise invalid(f"postgres {operation} requires keys")
        idempotency_column = effect.get("idempotencyColumn")
        if idempotency_column is not None:
            if not isinstance(idempotency_column, str) or not _IDENTIFIER_PATTERN.fullmatch(
                idempotency_column
            ):
                raise invalid(f"invalid postgres idempotencyColumn: {idempotency_column!r}")
            binding["idempotencyColumn"] = idempotency_column
        binding["table"] = table
        binding["values"] = values
        return binding

    def _protocol_side_effect_payload(
        self,
        project: Project,
        effect: Mapping[str, Any],
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        index: int,
    ) -> dict[str, Any]:
        """Resolve a JDBC/OData writeback binding into an outbox-safe payload."""

        def invalid(message: str) -> ActionValidationFailed:
            return ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path=f"sideEffects[{index}]",
                        code="INVALID_SIDE_EFFECT",
                        message=message,
                    )
                ]
            )

        effect_type = str(effect.get("type"))
        connection_name = effect.get("connection")
        if not isinstance(connection_name, str) or not connection_name.strip():
            raise invalid("protocol side effect requires a connection name")
        connection = self.session.scalar(
            select(Connection).where(
                Connection.project_id == project.id,
                Connection.name == connection_name.strip(),
            )
        )
        if connection is None:
            raise invalid(f"protocol connection not found: {connection_name}")
        if connection.type not in PROTOCOL_TYPES or connection.type != effect_type:
            raise invalid(
                f"connection {connection.name!r} is {connection.type!r}, not {effect_type!r}"
            )
        try:
            validate_protocol_config(connection.type, connection.config_json, connection.secret_ref)
        except ProtocolConnectorError as exc:
            raise invalid(str(exc)) from exc

        operation = effect.get("operation", "upsert")
        if operation not in {"insert", "update", "upsert"}:
            raise invalid(f"unsupported {effect_type} operation: {operation!r}")
        table = effect.get("table")
        if not isinstance(table, str) or not _IDENTIFIER_PATTERN.fullmatch(table):
            raise invalid(f"invalid {effect_type} table: {table!r}")
        config = validate_protocol_config(
            connection.type, connection.config_json, connection.secret_ref
        )
        if table not in config.tables:
            raise invalid(f"table {table!r} is not in the connection allowlist")
        values = self._resolve_side_effect_value(
            effect.get("values") or {}, context, created, index=index
        )
        if not isinstance(values, dict) or not values:
            raise invalid("protocol side effect requires values")
        keys = effect.get("keys")
        if keys is not None:
            if (
                not isinstance(keys, list)
                or not keys
                or not all(
                    isinstance(key, str) and _IDENTIFIER_PATTERN.fullmatch(key) for key in keys
                )
            ):
                raise invalid("protocol keys must be a non-empty array of columns")
        elif operation in {"update", "upsert"}:
            raise invalid(f"protocol {operation} requires keys")
        binding: dict[str, Any] = {
            "connectionId": str(connection.id),
            "connection": connection.name,
            "operation": operation,
            "table": table,
            "values": values,
        }
        if keys is not None:
            binding["keys"] = list(keys)
        return binding

    def _resolve_side_effect_value(
        self,
        value: Any,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        index: int,
    ) -> Any:
        if isinstance(value, dict):
            return {
                str(name): self._resolve_side_effect_value(item, context, created, index=index)
                for name, item in value.items()
            }
        if isinstance(value, list):
            return [
                self._resolve_side_effect_value(item, context, created, index=index)
                for item in value
            ]
        if not isinstance(value, str):
            return copy.deepcopy(value)
        if _SIDE_EFFECT_REF_PATTERN.fullmatch(value):
            return self._resolve_value(value, context, created, index=index, rule_type="sideEffect")
        return self._resolve_side_effect_template(value, context, created, index=index)

    def _resolve_side_effect_template(
        self,
        template: str,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        index: int,
    ) -> str:
        def replace(match: re.Match[str]) -> str:
            resolved = self._resolve_value(
                f"${match.group(1)}",
                context,
                created,
                index=index,
                rule_type="sideEffect",
            )
            if resolved is None:
                return ""
            if isinstance(resolved, bool):
                return "true" if resolved else "false"
            if isinstance(resolved, (dict, list)):
                return json.dumps(resolved, ensure_ascii=False, sort_keys=True)
            return str(resolved)

        return _SIDE_EFFECT_TOKEN_PATTERN.sub(replace, template)

    def _rule_object(
        self,
        expression: Any,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        project_id: uuid.UUID,
        object_types: Mapping[str, ObjectTypeIndex],
        index: int,
        rule_type: str,
        *,
        expected_type: str | None = None,
        staged: Mapping[str, Mapping[str, dict[str, Any]]] | None = None,
    ) -> ObjectRecord:
        value = self._resolve_value(
            expression, context, created, index=index, rule_type=rule_type, staged=staged
        )
        record_id: uuid.UUID | None = None
        primary_key: str | None = None
        object_type = expected_type

        if isinstance(value, uuid.UUID):
            record_id = value
        elif isinstance(value, dict):
            raw_id = value.get("id")
            if raw_id is not None:
                try:
                    record_id = uuid.UUID(str(raw_id))
                except ValueError:
                    record_id = None
            raw_key = value.get("primaryKey")
            if isinstance(raw_key, (str, int)) and not isinstance(raw_key, bool):
                primary_key = str(raw_key)
            raw_type = value.get("objectType")
            if isinstance(raw_type, str):
                object_type = raw_type
        elif isinstance(value, (str, int)) and not isinstance(value, bool):
            primary_key = str(value)

        if record_id is not None:
            record = self.session.get(ObjectRecord, record_id)
        elif object_type is not None and primary_key is not None:
            record = self.session.scalar(
                select(ObjectRecord).where(
                    ObjectRecord.project_id == project_id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.primary_key == primary_key,
                    ObjectRecord.deleted_at.is_(None),
                )
            )
        else:
            raise ActionRuleFailed(
                index,
                rule_type,
                "rule object expression did not resolve to an object reference",
            )
        if record is None or record.project_id != project_id or record.deleted_at is not None:
            raise ActionRuleFailed(
                index,
                rule_type,
                "rule object expression did not resolve to an active object",
            )
        if expected_type is not None and record.object_type != expected_type:
            raise ActionRuleFailed(
                index,
                rule_type,
                f"expected {expected_type}, got {record.object_type}",
            )
        if object_types.get(record.object_type) is None:
            raise ObjectTypeNotFound(record.object_type)
        return record

    def _resolve_assignments(
        self,
        assignments: Any,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        index: int,
        rule_type: str,
        *,
        staged: Mapping[str, Mapping[str, dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(assignments, dict):
            raise ActionRuleFailed(index, rule_type, "rule assignments must be an object")
        return {
            str(name): self._resolve_value(
                value,
                context,
                created,
                index=index,
                rule_type=rule_type,
                staged=staged,
            )
            for name, value in assignments.items()
        }

    def _resolve_value(
        self,
        value: Any,
        context: Mapping[str, Any],
        created: Mapping[str, dict[str, Any]],
        *,
        index: int,
        rule_type: str,
        staged: Mapping[str, Mapping[str, dict[str, Any]]] | None = None,
    ) -> Any:
        if isinstance(value, dict):
            return {
                str(name): self._resolve_value(
                    item,
                    context,
                    created,
                    index=index,
                    rule_type=rule_type,
                    staged=staged,
                )
                for name, item in value.items()
            }
        if isinstance(value, list):
            return [
                self._resolve_value(
                    item,
                    context,
                    created,
                    index=index,
                    rule_type=rule_type,
                    staged=staged,
                )
                for item in value
            ]
        if not isinstance(value, str) or not value.startswith("$"):
            return copy.deepcopy(value)

        token = value[1:]
        if token == "uuid":
            return str(uuid.uuid4())
        if token == "now":
            now = context.get("now")
            return _iso_timestamp(now if isinstance(now, datetime) else datetime.now(UTC))

        parts = token.split(".")
        root = parts[0]
        if root == "created":
            current: Any = created
        elif root == "staged":
            staged_data = staged or {}
            if len(parts) < 3:
                raise ActionRuleFailed(
                    index,
                    rule_type,
                    "staged reference requires objectType and primaryKey",
                )
            object_type, primary_key = parts[1], parts[2]
            value_data = staged_data.get(object_type, {}).get(primary_key)
            if value_data is None:
                raise ActionRuleFailed(
                    index,
                    rule_type,
                    f"staged object not found: {object_type}/{primary_key}",
                )
            current = (
                {"objectType": object_type, "primaryKey": primary_key, "data": value_data}
                if len(parts) == 3
                else value_data
            )
            for part in parts[3:]:
                if isinstance(current, Mapping) and part in current:
                    current = current[part]
                else:
                    raise ActionRuleFailed(
                        index,
                        rule_type,
                        f"cannot resolve expression: {value}",
                    )
            return copy.deepcopy(current)
        elif root in created:
            current = created[root]
        elif root in context:
            current = context[root]
        else:
            raise ActionRuleFailed(
                index,
                rule_type,
                f"cannot resolve expression: {value}",
            )
        for part in parts[1:]:
            if isinstance(current, Mapping) and part in current:
                current = current[part]
            elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                current = current[int(part)]
            else:
                raise ActionRuleFailed(
                    index,
                    rule_type,
                    f"cannot resolve expression: {value}",
                )
        return copy.deepcopy(current)

    def _object_audit(
        self,
        project: Project,
        principal: Principal,
        execution: ActionExecution,
        event_type: str,
        record: ObjectRecord,
        *,
        before: ObjectView | None,
    ) -> None:
        view = ObjectView.from_record(record)
        audit = AuditEvent(
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            grant_id=principal.grant_id,
            event_type=event_type,
            resource_type="object",
            resource_id=str(record.id),
            before=before.to_dict() if before is not None else None,
            after=view.to_dict(),
            event_metadata={
                "objectType": record.object_type,
                "primaryKey": record.primary_key,
                "actionType": execution.action_type,
                "actionExecutionId": str(execution.id),
                "idempotencyKey": execution.idempotency_key,
            },
        )
        self.session.add(audit)
        self.session.flush()
        execution.audit_event_ids = [*execution.audit_event_ids, str(audit.id)]

    def _check_unique(
        self,
        type_index: ObjectTypeIndex,
        project_id: uuid.UUID,
        data: dict[str, Any],
        primary_key: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        base = select(ObjectRecord.id).where(
            ObjectRecord.project_id == project_id,
            ObjectRecord.object_type == type_index.api_name,
            ObjectRecord.deleted_at.is_(None),
        )
        if exclude_id is not None:
            base = base.where(ObjectRecord.id != exclude_id)

        active_key = self.session.scalar(base.where(ObjectRecord.primary_key == primary_key))
        if active_key is not None:
            raise ObjectValidationFailed(
                [
                    ObjectValidationIssue(
                        path=f"data.{type_index.primary_key}",
                        code="DUPLICATE_VALUE",
                        message=f"primary key already exists: {primary_key}",
                    )
                ]
            )
        issues: list[ObjectValidationIssue] = []
        for name, property_config in property_map(type_index.config_json).items():
            if not property_config.get("unique"):
                continue
            value = data.get(name)
            if value is None:
                continue
            duplicate = self.session.scalar(
                base.where(ObjectRecord.data[name].astext == str(value)).limit(1)
            )
            if duplicate is not None:
                issues.append(
                    ObjectValidationIssue(
                        path=f"data.{name}",
                        code="DUPLICATE_VALUE",
                        message=f"value already exists for unique property: {name}",
                    )
                )
        if issues:
            raise ObjectValidationFailed(issues)

    def _project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool = False,
    ) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        if lock:
            statement = statement.with_for_update()
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _active_project(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        lock: bool,
    ) -> Project:
        project = self._project(project_id, principal, lock=lock)
        if project.status != ProjectStatus.ACTIVE.value:
            raise ActionProjectArchived(project_id)
        return project

    def _require_published(self, project: Project) -> OntologyVersion:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            raise OntologyNotPublished(project.id)
        return version

    def _action_type_index(
        self,
        version: OntologyVersion,
        action_type: str,
    ) -> ActionTypeIndex:
        index = self.session.scalar(
            select(ActionTypeIndex).where(
                ActionTypeIndex.version_id == version.id,
                ActionTypeIndex.api_name == action_type,
            )
        )
        if index is None:
            raise ActionTypeNotFound(action_type)
        return index

    def _require_object_type(
        self,
        version: OntologyVersion,
        object_type: str,
    ) -> None:
        if object_type not in self._object_type_map(version):
            raise ObjectTypeNotFound(object_type)

    def _object_type_map(
        self,
        version: OntologyVersion,
    ) -> dict[str, ObjectTypeIndex]:
        rows = self.session.scalars(
            select(ObjectTypeIndex).where(ObjectTypeIndex.version_id == version.id)
        )
        return {row.api_name: row for row in rows}

    def _link_type_map(
        self,
        version: OntologyVersion,
    ) -> dict[str, LinkTypeIndex]:
        rows = self.session.scalars(
            select(LinkTypeIndex).where(LinkTypeIndex.version_id == version.id)
        )
        return {row.api_name: row for row in rows}

    def _active_record(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
    ) -> ObjectRecord:
        record = self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.primary_key == primary_key,
                ObjectRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise ActionTargetNotFound(object_type, primary_key)
        return record

    def _contract(
        self,
        version: OntologyVersion,
        index: ActionTypeIndex,
    ) -> ActionContract:
        return self._contract_from_config(version, index.api_name, index.config_json)

    def _contract_from_config(
        self,
        version: OntologyVersion,
        action_type: str,
        config: Mapping[str, Any],
    ) -> ActionContract:
        shared_types = shared_types_for(version)
        schema = build_parameter_schema(config, shared_types)
        target_name, target_type = target_parameter(config)
        if target_type is not None:
            self._require_object_type(version, target_type)
        approval = _approval_config(config)
        permissions = config.get("permissions")
        permissions = permissions if isinstance(permissions, dict) else {}
        governance = config.get("governance")
        governance = governance if isinstance(governance, dict) else {}
        risk_tier = governance.get("riskTier")
        compensation = governance.get("compensation")
        return ActionContract(
            action_type=action_type,
            display_name=str(config.get("displayName") or action_type),
            description=(
                str(config["description"]) if isinstance(config.get("description"), str) else None
            ),
            version=version.version,
            target_parameter=target_name,
            target_object_type=target_type,
            parameter_schema=schema,
            parameters=parameter_views(config, schema),
            rules=_dict_tuple(config.get("rules")),
            submission_criteria=_dict_tuple(config.get("submissionCriteria")),
            side_effects=_dict_tuple(config.get("sideEffects")),
            permissions=copy.deepcopy(permissions),
            requires_approval=approval is not None,
            approval=approval,
            risk_tier=risk_tier if isinstance(risk_tier, str) else None,
            compensation=(copy.deepcopy(compensation) if isinstance(compensation, dict) else None),
            action_config=copy.deepcopy(dict(config)),
        )

    def _check_permission(self, principal: Principal, contract: ActionContract) -> None:
        if not principal.roles.isdisjoint(MANAGER_ROLES):
            return
        execute = contract.permissions.get("execute")
        execute = execute if isinstance(execute, dict) else {}
        required_roles = _string_list(execute.get("roles"))
        required_groups = _string_list(execute.get("groups"))
        if not required_roles and not required_groups:
            return
        principal_roles = {role.value for role in principal.roles}
        # Roles and groups form a union: matching either pair grants execute.
        if principal_roles.intersection(required_roles):
            return
        if required_groups and set(principal.groups).intersection(required_groups):
            return
        raise ActionPermissionDenied(
            required_roles,
            required_groups,
            sorted(principal_roles),
            sorted(principal.groups),
        )

    def _resolve_target(
        self,
        project_id: uuid.UUID,
        contract: ActionContract,
        parameters: Mapping[str, Any],
    ) -> ActionTargetView | None:
        record = self._target_record(project_id, contract, parameters)
        return ActionTargetView.from_record(record) if record is not None else None

    def _target_record(
        self,
        project_id: uuid.UUID,
        contract: ActionContract,
        parameters: Mapping[str, Any],
    ) -> ObjectRecord | None:
        if contract.target_parameter is None or contract.target_object_type is None:
            return None
        value = parameters.get(contract.target_parameter)
        if not isinstance(value, dict):
            return None
        primary_key = value.get("primaryKey")
        if not isinstance(primary_key, (str, int)) or isinstance(primary_key, bool):
            return None
        provided_type = value.get("objectType")
        if isinstance(provided_type, str) and provided_type != contract.target_object_type:
            raise ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path=f"parameters.{contract.target_parameter}.objectType",
                        code="INVALID_VALUE",
                        message=(
                            f"expected objectType {contract.target_object_type!r}, "
                            f"got {provided_type!r}"
                        ),
                    )
                ]
            )
        return self._active_record(project_id, contract.target_object_type, str(primary_key))

    def _find_execution(
        self,
        project_id: uuid.UUID,
        action_type: str,
        idempotency_key: str,
    ) -> ActionExecution | None:
        return self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.project_id == project_id,
                ActionExecution.action_type == action_type,
                ActionExecution.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    def _compensation_eligibility(
        execution: ActionExecution,
        compensated_by_id: uuid.UUID | None,
    ) -> dict[str, Any] | None:
        governance = execution.action_config.get("governance")
        governance = governance if isinstance(governance, dict) else {}
        config = governance.get("compensation")
        if not isinstance(config, dict):
            return None
        action = config.get("action")
        window = config.get("window")
        mode = config.get("mode")
        seconds = parse_duration_seconds(window)
        base = execution.finished_at or execution.created_at
        expired_at = _utc(base) + timedelta(seconds=seconds) if seconds is not None else None
        reason: str | None = None
        if not isinstance(action, str) or not action.strip():
            reason = "动作没有声明补偿动作"
        elif execution.status != ActionExecutionStatus.SUCCEEDED.value:
            reason = "只有成功执行的动作可以补偿"
        elif compensated_by_id is not None:
            reason = "该执行已经发起过补偿"
        elif expired_at is not None and datetime.now(UTC) > expired_at:
            reason = "补偿窗口已过期"
        return {
            "action": action if isinstance(action, str) else None,
            "window": window if isinstance(window, str) else None,
            "mode": mode if mode in {"automatic", "manual"} else "manual",
            "expiredAt": _utc(expired_at).isoformat() if expired_at else None,
            "available": reason is None,
            "reason": reason,
            "reasonRequired": mode == "manual",
        }

    def _execution_view(
        self,
        execution: ActionExecution,
        *,
        approval: ActionApproval | None = None,
    ) -> ActionExecutionView:
        if approval is None:
            approval = self.session.scalar(
                select(ActionApproval).where(ActionApproval.execution_id == execution.id)
            )
        approval_view: ActionApprovalView | None = None
        if approval is not None:
            vote_rows = self.session.execute(
                select(ActionApprovalVote)
                .where(ActionApprovalVote.approval_id == approval.id)
                .order_by(ActionApprovalVote.created_at, ActionApprovalVote.id)
            ).scalars()
            approval_view = ActionApprovalView.from_record(approval).with_votes(
                tuple(
                    ActionApprovalVoteView(
                        voter_subject=vote.voter_subject,
                        decision=vote.decision,
                        comment=vote.comment,
                        created_at=vote.created_at,
                        stage_index=vote.stage_index,
                        stage_name=_stage_name(approval, vote.stage_index),
                        delegated_from_subject=vote.delegated_from_subject,
                    )
                    for vote in vote_rows
                )
            )
        target: ActionTargetView | None = None
        if (
            execution.target_object_id is not None
            and execution.target_object_type is not None
            and execution.target_primary_key is not None
        ):
            record = self.session.get(ObjectRecord, execution.target_object_id)
            target = ActionTargetView(
                id=execution.target_object_id,
                object_type=execution.target_object_type,
                primary_key=execution.target_primary_key,
                title=record.title if record is not None else execution.target_primary_key,
                revision=record.revision if record is not None else 0,
            )
        compensated_by_id = self.session.scalar(
            select(ActionExecution.id)
            .where(ActionExecution.compensates_execution_id == execution.id)
            .order_by(ActionExecution.created_at.desc())
            .limit(1)
        )
        reverted_by_id = self.session.scalar(
            select(ActionExecution.id)
            .where(ActionExecution.reverts_execution_id == execution.id)
            .order_by(ActionExecution.created_at.desc())
            .limit(1)
        )
        return ActionExecutionView(
            id=execution.id,
            action_type=execution.action_type,
            action_version=execution.action_version,
            status=execution.status,
            target=target,
            parameters=copy.deepcopy(execution.input),
            result=copy.deepcopy(execution.result),
            error=copy.deepcopy(execution.error),
            audit_event_ids=tuple(execution.audit_event_ids),
            approval=approval_view,
            requested_by=execution.actor_subject,
            created_at=execution.created_at,
            updated_at=execution.updated_at,
            compensates_execution_id=execution.compensates_execution_id,
            compensated_by_execution_id=compensated_by_id,
            compensation_reason=execution.compensation_reason,
            compensation=self._compensation_eligibility(execution, compensated_by_id),
            reverts_execution_id=execution.reverts_execution_id,
            reverted_by_execution_id=reverted_by_id,
        )

    def _requested_audit(
        self,
        project: Project,
        principal: Principal,
        execution: ActionExecution,
        target: ActionTargetView | None,
        idempotency_key: str,
    ) -> AuditEvent:
        return AuditEvent(
            tenant_id=project.tenant_id,
            project_id=project.id,
            actor_type=principal.actor_type.value,
            actor_id=principal.actor_id,
            grant_id=principal.grant_id,
            event_type="action.requested",
            resource_type="action_execution",
            resource_id=str(execution.id),
            before=None,
            after={
                "id": str(execution.id),
                "actionType": execution.action_type,
                "status": execution.status,
                "parameters": copy.deepcopy(execution.input),
                "target": target.to_dict() if target is not None else None,
            },
            event_metadata={
                "actionType": execution.action_type,
                "actionVersion": execution.action_version,
                "idempotencyKey": idempotency_key,
            },
        )


def _cel_value(
    value: Any,
    data_type: Any,
    shared_types: Mapping[str, Mapping[str, Any]],
    *,
    depth: int = 0,
) -> Any:
    """Convert an ODP value to a CEL-friendly Python value using its data type."""

    if value is None or depth > 20:
        return copy.deepcopy(value)
    if not isinstance(data_type, Mapping):
        return _cel_plain(value)
    type_name = data_type.get("type")
    if type_name == "shared":
        shared_name = data_type.get("sharedPropertyType")
        shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
        shared_type = shared.get("dataType") if isinstance(shared, dict) else None
        return _cel_value(value, shared_type, shared_types, depth=depth + 1)
    if type_name == "struct" and isinstance(value, dict):
        fields = data_type.get("fields")
        fields = fields if isinstance(fields, Mapping) else {}
        return {
            str(name): _cel_value(
                item,
                fields.get(name, {}),
                shared_types,
                depth=depth + 1,
            )
            for name, item in value.items()
        }
    if type_name == "array" and isinstance(value, list):
        item_type = data_type.get("itemType")
        return [_cel_value(item, item_type, shared_types, depth=depth + 1) for item in value]
    if type_name == "objectSet" and isinstance(value, list):
        return [_cel_plain(item) for item in value]
    if type_name == "decimal":
        return _cel_number(value)
    if type_name == "double":
        return _cel_number(value)
    if type_name in {"integer", "long"}:
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        try:
            return int(str(value))
        except ValueError:
            return value
    if type_name == "boolean":
        return value
    return _cel_plain(value)


def _cel_plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(name): _cel_plain(item) for name, item in value.items()}
    if isinstance(value, list):
        return [_cel_plain(item) for item in value]
    return copy.deepcopy(value)


def _cel_number(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(Decimal(value))
        except InvalidOperation:
            return value
    return value


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _clean_comment(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _json_copy(value: Any) -> Any:
    """Return a JSON-safe deep copy for preview payloads."""

    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def _iso_timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _schema_for_data_type(
    data_type: Mapping[str, Any],
    shared_types: Mapping[str, Mapping[str, Any]],
    *,
    depth: int = 0,
    seen_shared: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    if depth > 20:
        raise ActionContractInvalid("action parameter data type is nested too deeply")
    type_name = data_type.get("type")
    if type_name == "string":
        return {"type": "string"}
    if type_name in {"integer", "long"}:
        return {"type": "integer"}
    if type_name == "double":
        return {"type": "number"}
    if type_name == "decimal":
        return {
            "oneOf": [
                {"type": "string", "pattern": _NUMERIC_PATTERN.pattern},
                {"type": "number"},
            ]
        }
    if type_name == "boolean":
        return {"type": "boolean"}
    if type_name == "date":
        return {"type": "string", "format": "date"}
    if type_name == "timestamp":
        return {"type": "string", "format": "date-time"}
    if type_name == "time":
        return {"type": "string", "format": "time"}
    if type_name == "duration":
        return {"type": "string"}
    if type_name == "json":
        return {}
    if type_name in {"geopoint", "attachment"}:
        return {"type": ["string", "object"]}
    if type_name == "enum":
        values = data_type.get("values")
        allowed = values if isinstance(values, list) else []
        return {"type": "string", "enum": list(allowed)}
    if type_name == "objectRef":
        object_type = data_type.get("objectType")
        schema: dict[str, Any] = {
            "type": "object",
            "properties": {
                "primaryKey": {"type": "string", "minLength": 1},
            },
            "required": ["primaryKey"],
            "additionalProperties": False,
        }
        if isinstance(object_type, str):
            schema["properties"]["objectType"] = {
                "type": "string",
                "const": object_type,
            }
        return schema
    if type_name == "objectSet":
        item = _schema_for_data_type(
            {"type": "objectRef", "objectType": data_type.get("objectType")},
            shared_types,
            depth=depth + 1,
            seen_shared=seen_shared,
        )
        return {"type": "array", "items": item}
    if type_name == "shared":
        shared_name = data_type.get("sharedPropertyType")
        shared = shared_types.get(shared_name) if isinstance(shared_name, str) else None
        if shared is None or not isinstance(shared_name, str):
            raise ActionContractInvalid(f"shared property type not found: {shared_name}")
        if shared_name in seen_shared:
            raise ActionContractInvalid(f"shared property type cycle detected: {shared_name}")
        shared_type = shared.get("dataType")
        if not isinstance(shared_type, Mapping):
            raise ActionContractInvalid(f"shared property type has no data type: {shared_name}")
        return _schema_for_data_type(
            shared_type,
            shared_types,
            depth=depth + 1,
            seen_shared=seen_shared | {shared_name},
        )
    if type_name == "array":
        item_type = data_type.get("itemType")
        if not isinstance(item_type, Mapping):
            raise ActionContractInvalid("array parameter has no itemType")
        return {
            "type": "array",
            "items": _schema_for_data_type(
                item_type,
                shared_types,
                depth=depth + 1,
                seen_shared=seen_shared,
            ),
        }
    if type_name == "struct":
        fields = data_type.get("fields")
        if not isinstance(fields, Mapping):
            raise ActionContractInvalid("struct parameter has no fields")
        properties = {
            str(name): _schema_for_data_type(
                field_type,
                shared_types,
                depth=depth + 1,
                seen_shared=seen_shared,
            )
            for name, field_type in fields.items()
            if isinstance(field_type, Mapping)
        }
        return {
            "type": "object",
            "properties": properties,
            "additionalProperties": False,
        }
    raise ActionContractInvalid(f"unsupported action parameter data type: {type_name}")


def _approval_config(config: Mapping[str, Any]) -> dict[str, Any] | None:
    governance = config.get("governance")
    governance = governance if isinstance(governance, dict) else {}
    autonomy = governance.get("autonomy")
    autonomy = autonomy if isinstance(autonomy, dict) else {}
    if autonomy.get("requiresHumanApproval") is not True:
        return None
    approval = autonomy.get("approval")
    approval = approval if isinstance(approval, dict) else {}

    top_roles = _string_list(approval.get("roles"))
    top_groups = _string_list(approval.get("groups"))
    top_users = _string_list(approval.get("users"))
    top_quorum = _positive_int(approval.get("quorum"))
    top_timeout = approval.get("timeout") if isinstance(approval.get("timeout"), str) else None

    stages: list[dict[str, Any]] = []
    raw_stages = approval.get("stages")
    if isinstance(raw_stages, list):
        for index, raw in enumerate(raw_stages[:10]):
            if not isinstance(raw, Mapping):
                continue
            stages.append(
                _approval_stage_config(
                    raw,
                    index=index,
                    fallback_roles=top_roles,
                    fallback_groups=top_groups,
                    fallback_users=top_users,
                    fallback_quorum=top_quorum,
                    fallback_timeout=top_timeout,
                )
            )
    if not stages:
        stages = [
            {
                "name": "审批",
                "requiredRoles": top_roles,
                "requiredGroups": top_groups,
                "requiredUsers": top_users,
                "quorum": top_quorum,
                "timeout": top_timeout,
            }
        ]

    first = stages[0]
    return {
        "requiredRoles": list(first["requiredRoles"]),
        "requiredGroups": list(first["requiredGroups"]),
        "requiredUsers": list(first["requiredUsers"]),
        "quorum": int(first["quorum"]),
        "timeout": first["timeout"],
        "stages": stages,
        "stageCount": len(stages),
    }


def _approval_stage_config(
    stage: Mapping[str, Any],
    *,
    index: int,
    fallback_roles: list[str],
    fallback_groups: list[str],
    fallback_users: list[str],
    fallback_quorum: int,
    fallback_timeout: str | None,
) -> dict[str, Any]:
    name = stage.get("name")
    timeout = stage.get("timeout")
    stage_quorum = stage.get("quorum")
    resolved_quorum = (
        stage_quorum
        if isinstance(stage_quorum, int)
        and not isinstance(stage_quorum, bool)
        and stage_quorum >= 1
        else fallback_quorum
    )
    return {
        "name": name.strip() if isinstance(name, str) and name.strip() else f"第 {index + 1} 级",
        "requiredRoles": (
            _string_list(stage.get("roles")) if "roles" in stage else list(fallback_roles)
        ),
        "requiredGroups": (
            _string_list(stage.get("groups")) if "groups" in stage else list(fallback_groups)
        ),
        "requiredUsers": (
            _string_list(stage.get("users")) if "users" in stage else list(fallback_users)
        ),
        "quorum": resolved_quorum,
        "timeout": timeout if isinstance(timeout, str) else fallback_timeout,
    }


def _positive_int(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return 1


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _dict_tuple(value: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        return ()
    return tuple(copy.deepcopy(item) for item in value if isinstance(item, dict))


def _request_hash(action_type: str, parameters: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        {"actionType": action_type, "parameters": parameters},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _error_sort_key(error: Any) -> tuple[str, ...]:
    return tuple(str(part) for part in error.absolute_path)


def _validation_code(validator_name: str | None) -> str:
    return {
        "required": "MISSING_REQUIRED",
        "type": "INVALID_TYPE",
        "enum": "INVALID_ENUM",
        "additionalProperties": "UNKNOWN_PARAMETER",
        "const": "INVALID_VALUE",
        "format": "INVALID_FORMAT",
        "oneOf": "INVALID_TYPE",
    }.get(validator_name or "", "INVALID_PARAMETER")
