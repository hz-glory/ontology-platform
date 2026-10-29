"""Business action contracts, parameter validation, and execution records."""

from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import (
    MANAGER_ROLES,
    MEMBER_ROLES,
    OPERATOR_ROLES,
    ActionExecutionStatus,
    OntologyVersionStatus,
    ProjectStatus,
)
from odp_db.models import (
    ActionApproval,
    ActionExecution,
    ActionTypeIndex,
    AuditEvent,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    Project,
)
from odp_db.object_service import shared_types_for
from odp_db.ontology_service import (
    ActionTypeNotFound,
    ObjectTypeNotFound,
    OntologyNotPublished,
    OntologyServiceError,
    ProjectNotFound,
)

_NUMERIC_PATTERN = re.compile(r"^-?\d+(?:\.\d+)?$")
_REQUIRED_PATTERN = re.compile(r"'(.+)' is a required property")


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
    ) -> None:
        super().__init__(
            "principal does not satisfy the action execute permission",
            details=[
                {
                    "requiredRoles": list(required_roles),
                    "requiredGroups": list(required_groups),
                    "principalRoles": list(principal_roles),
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

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "description": self.description,
            "required": self.required,
            "multiple": self.multiple,
            "dataType": copy.deepcopy(self.data_type),
            "schema": copy.deepcopy(self.schema),
        }


@dataclass(frozen=True, slots=True)
class ActionApprovalView:
    id: uuid.UUID
    status: str
    required_roles: tuple[str, ...]
    required_groups: tuple[str, ...]
    quorum: int
    approval_count: int
    timeout: str | None

    @classmethod
    def from_record(cls, record: ActionApproval) -> ActionApprovalView:
        return cls(
            id=record.id,
            status=record.status,
            required_roles=tuple(record.required_roles),
            required_groups=tuple(record.required_groups),
            quorum=record.quorum,
            approval_count=record.approval_count,
            timeout=record.timeout,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "status": self.status,
            "requiredRoles": list(self.required_roles),
            "requiredGroups": list(self.required_groups),
            "quorum": self.quorum,
            "approvalCount": self.approval_count,
            "timeout": self.timeout,
        }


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
        }


@dataclass(frozen=True, slots=True)
class ActionPreview:
    contract: ActionContract
    target: ActionTargetView | None
    parameters: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        payload = self.contract.to_dict()
        payload.update(
            {
                "target": self.target.to_dict() if self.target is not None else None,
                "input": copy.deepcopy(self.parameters),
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
    created_at: datetime
    updated_at: datetime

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
            "createdAt": self.created_at.isoformat(),
            "updatedAt": self.updated_at.isoformat(),
        }


def build_parameter_schema(
    action_config: Mapping[str, Any],
    shared_types: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Build a JSON Schema object for an action's declared parameters."""

    raw_parameters = action_config.get("parameters")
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
) -> tuple[ActionParameterView, ...]:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    raw_parameters = action_config.get("parameters")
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
        target = self._resolve_target(project.id, contract, validated)
        return ActionPreview(contract=contract, target=target, parameters=validated)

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
    ) -> ActionExecutionView:
        require_role(principal, OPERATOR_ROLES)
        request_hash = _request_hash(action_type, parameters)

        with self._write():
            project = self._active_project(project_id, principal, lock=True)
            version = self._require_published(project)
            index = self._action_type_index(version, action_type)
            contract = self._contract(version, index)

            validated, issues = validate_parameters(
                contract.parameter_schema, dict(parameters)
            )
            if issues:
                raise ActionValidationFailed(issues)
            self._check_permission(principal, contract)

            existing = self._find_execution(
                project.id, action_type, idempotency_key
            )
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
            )
            self.session.add(execution)
            try:
                self.session.flush()
            except IntegrityError:
                self.session.rollback()
                existing = self._find_execution(
                    project.id, action_type, idempotency_key
                )
                if existing is None:
                    raise
                if existing.request_hash != request_hash:
                    raise ActionExecutionConflict(
                        action_type, idempotency_key
                    ) from None
                return self._execution_view(existing)

            approval: ActionApproval | None = None
            if approval_config is not None:
                approval = ActionApproval(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    execution_id=execution.id,
                    status="pending",
                    required_roles=list(approval_config["requiredRoles"]),
                    required_groups=list(approval_config["requiredGroups"]),
                    quorum=int(approval_config["quorum"]),
                    approval_count=0,
                    timeout=approval_config.get("timeout"),
                    requested_by_subject=principal.subject,
                )
                self.session.add(approval)
                self.session.flush()

            audit = self._requested_audit(
                project, principal, execution, target, idempotency_key
            )
            self.session.add(audit)
            self.session.flush()
            execution.audit_event_ids = [str(audit.id)]
            return self._execution_view(execution, approval=approval)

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
        exists = self.session.scalar(
            select(ObjectTypeIndex.api_name).where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name == object_type,
            )
        )
        if exists is None:
            raise ObjectTypeNotFound(object_type)

    def _contract(
        self,
        version: OntologyVersion,
        index: ActionTypeIndex,
    ) -> ActionContract:
        config = index.config_json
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
        return ActionContract(
            action_type=index.api_name,
            display_name=str(config.get("displayName") or index.api_name),
            description=(
                str(config["description"])
                if isinstance(config.get("description"), str)
                else None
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
            action_config=copy.deepcopy(config),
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
        if principal_roles.intersection(required_roles):
            return
        raise ActionPermissionDenied(
            required_roles, required_groups, sorted(principal_roles)
        )

    def _resolve_target(
        self,
        project_id: uuid.UUID,
        contract: ActionContract,
        parameters: Mapping[str, Any],
    ) -> ActionTargetView | None:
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
        record = self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.object_type == contract.target_object_type,
                ObjectRecord.primary_key == str(primary_key),
                ObjectRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise ActionTargetNotFound(
                contract.target_object_type, str(primary_key)
            )
        return ActionTargetView.from_record(record)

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

    def _execution_view(
        self,
        execution: ActionExecution,
        *,
        approval: ActionApproval | None = None,
    ) -> ActionExecutionView:
        if approval is None:
            approval = self.session.scalar(
                select(ActionApproval).where(
                    ActionApproval.execution_id == execution.id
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
            approval=(
                ActionApprovalView.from_record(approval)
                if approval is not None
                else None
            ),
            created_at=execution.created_at,
            updated_at=execution.updated_at,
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
        shared = (
            shared_types.get(shared_name)
            if isinstance(shared_name, str)
            else None
        )
        if shared is None or not isinstance(shared_name, str):
            raise ActionContractInvalid(
                f"shared property type not found: {shared_name}"
            )
        if shared_name in seen_shared:
            raise ActionContractInvalid(
                f"shared property type cycle detected: {shared_name}"
            )
        shared_type = shared.get("dataType")
        if not isinstance(shared_type, Mapping):
            raise ActionContractInvalid(
                f"shared property type has no data type: {shared_name}"
            )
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
    quorum = approval.get("quorum")
    resolved_quorum = (
        quorum
        if isinstance(quorum, int) and not isinstance(quorum, bool) and quorum >= 1
        else 1
    )
    timeout = approval.get("timeout")
    return {
        "requiredRoles": _string_list(approval.get("roles")),
        "requiredGroups": _string_list(approval.get("groups")),
        "quorum": resolved_quorum,
        "timeout": timeout if isinstance(timeout, str) else None,
    }


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _dict_tuple(value: Any) -> tuple[dict[str, Any], ...]:
    if not isinstance(value, list):
        return ()
    return tuple(
        copy.deepcopy(item) for item in value if isinstance(item, dict)
    )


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
