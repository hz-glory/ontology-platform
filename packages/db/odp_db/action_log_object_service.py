"""Read-only Action Execution Log as a first-class ontology object type (D2).

The projection is queryable with the same filter language as object lists and
feeds Explorer charts/pivots. It never creates a new write path: every row is
derived from existing action executions and audit data, and CBAC hides fields
that the caller is not cleared to see.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC
from typing import Any

from sqlalchemy import String, func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES
from odp_core.ontology import classification_allowed
from odp_db.models import ActionExecution, Project
from odp_db.object_service import InvalidObjectQuery, ObjectFilter, ObjectSort
from odp_db.ontology_service import ProjectNotFound

ACTION_LOG_OBJECT_TYPE = "ActionExecutionLog"
LINK_TYPE = "ActionLogTarget"

CONTRACT: dict[str, Any] = {
    "apiName": ACTION_LOG_OBJECT_TYPE,
    "displayName": "Action execution log",
    "pluralDisplayName": "Action execution logs",
    "primaryKey": "executionId",
    "titleKey": "actionType",
    "properties": [
        {"apiName": "executionId", "displayName": "Execution ID", "dataType": {"type": "string"}, "required": True},
        {"apiName": "actionType", "displayName": "Action type", "dataType": {"type": "string"}},
        {"apiName": "status", "displayName": "Status", "dataType": {"type": "string"}},
        {"apiName": "actorSubject", "displayName": "Actor", "dataType": {"type": "string"}},
        {"apiName": "targetObjectType", "displayName": "Target type", "dataType": {"type": "string"}},
        {"apiName": "targetPrimaryKey", "displayName": "Target key", "dataType": {"type": "string"}},
        {"apiName": "riskTier", "displayName": "Risk tier", "dataType": {"type": "string"}},
        {"apiName": "createdAt", "displayName": "Created at", "dataType": {"type": "timestamp"}},
        {"apiName": "finishedAt", "displayName": "Finished at", "dataType": {"type": "timestamp"}},
        {"apiName": "errorCode", "displayName": "Error code", "dataType": {"type": "string"}, "classification": "confidential"},
        {"apiName": "durationMs", "displayName": "Duration (ms)", "dataType": {"type": "long"}},
    ],
}

_COLUMNS: dict[str, Any] = {
    "executionId": ActionExecution.id,
    "actionType": ActionExecution.action_type,
    "status": ActionExecution.status,
    "actorSubject": ActionExecution.actor_subject,
    "targetObjectType": ActionExecution.target_object_type,
    "targetPrimaryKey": ActionExecution.target_primary_key,
    "createdAt": ActionExecution.created_at,
    "finishedAt": ActionExecution.finished_at,
}

_DURATION = func.extract("epoch", ActionExecution.finished_at - ActionExecution.started_at) * 1000


class ActionLogObjectService:
    """Project action executions into an Explorer-compatible object view."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def contract(self, project_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id)
        return CONTRACT

    def list_records(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        filters: Sequence[ObjectFilter] = (),
        sorts: Sequence[ObjectSort] = (),
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id)
        conditions = [ActionExecution.project_id == project.id]
        conditions.extend(self._conditions(filters))
        statement = select(ActionExecution).where(*conditions)
        total = int(
            self.session.scalar(
                select(func.count()).select_from(ActionExecution).where(*conditions)
            )
            or 0
        )
        order = [self._sort(sort) for sort in sorts] or [ActionExecution.created_at.desc()]
        rows = self.session.scalars(
            statement.order_by(*order).limit(min(limit, 200)).offset(offset)
        ).all()
        return {
            "objectType": ACTION_LOG_OBJECT_TYPE,
            "items": [self._view(row, principal) for row in rows],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    def get(
        self, project_id: uuid.UUID, execution_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id)
        row = self.session.scalar(
            select(ActionExecution).where(
                ActionExecution.id == execution_id,
                ActionExecution.project_id == project.id,
            )
        )
        if row is None:
            raise ActionLogNotFound(execution_id)
        return self._view(row, principal, detail=True)

    def aggregate(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        filters: Sequence[ObjectFilter] = (),
        group_by: Sequence[str] = (),
        function: str = "count",
        property_name: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id)
        conditions = [ActionExecution.project_id == project.id]
        conditions.extend(self._conditions(filters))
        if not group_by or len(group_by) > 2:
            raise InvalidObjectQuery("action log aggregate needs 1-2 group-by fields")
        columns = [self._field(name) for name in group_by]
        metric = self._field(property_name) if property_name else _DURATION
        if function == "count":
            value = func.count()
        elif function in {"sum", "avg", "min", "max"}:
            value = getattr(func, function)(metric)
        else:
            raise InvalidObjectQuery(f"unsupported aggregate function: {function}")
        rows = self.session.execute(
            select(*columns, value).where(*conditions).group_by(*columns).limit(limit)
        ).all()
        return {
            "objectType": ACTION_LOG_OBJECT_TYPE,
            "groupBy": list(group_by),
            "metric": {"function": function, "property": property_name},
            "rows": [
                {
                    "group": dict(zip(group_by, (str(item) for item in row[:-1]), strict=False)),
                    "metrics": {"value": row[-1]},
                }
                for row in rows
            ],
        }

    # ------------------------------------------------------------------
    def _project(self, project_id: uuid.UUID) -> Project:
        project = self.session.get(Project, project_id)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _field(self, name: str) -> Any:
        if name in _COLUMNS:
            return _COLUMNS[name]
        if name == "durationMs":
            return _DURATION
        if name == "riskTier":
            from odp_db.models import ActionApproval
            from odp_db.models import ActionExecution as AE

            return select(ActionApproval.risk_tier).where(
                ActionApproval.execution_id == AE.id
            ).scalar_subquery()
        raise InvalidObjectQuery(f"unknown action log property: {name}")

    def _conditions(self, filters: Sequence[ObjectFilter]) -> list[Any]:
        conditions: list[Any] = []
        for item in filters:
            field = self._field(item.property)
            value = item.value
            if item.operator == "eq":
                conditions.append(field == value)
            elif item.operator == "neq":
                conditions.append(field != value)
            elif item.operator == "contains":
                conditions.append(func.cast(field, String).ilike(f"%{value}%"))
            elif item.operator in {"gt", "gte", "lt", "lte"}:
                comparator = {"gt": field > value, "gte": field >= value, "lt": field < value, "lte": field <= value}
                conditions.append(comparator[item.operator])
            elif item.operator == "in":
                conditions.append(field.in_([part.strip() for part in value.split(",")]))
            else:
                raise InvalidObjectQuery(f"unsupported filter operator: {item.operator}")
        return conditions

    @staticmethod
    def _sort(sort: ObjectSort) -> Any:
        column = _COLUMNS.get(sort.property)
        if column is None:
            raise InvalidObjectQuery(f"unknown action log sort property: {sort.property}")
        return column.asc() if sort.direction == "asc" else column.desc()

    @staticmethod
    def _view(
        row: ActionExecution, principal: Principal, *, detail: bool = False
    ) -> dict[str, Any]:
        config = (row.action_config or {}) if isinstance(row.action_config, dict) else {}
        governance = config.get("governance") or {}
        risk_tier = governance.get("riskTier") if isinstance(governance, dict) else None
        started = row.started_at or row.created_at
        finished = row.finished_at
        duration = int((finished - started).total_seconds() * 1000) if finished else None
        error_code = (row.error or {}).get("code") if isinstance(row.error, dict) else None
        data: dict[str, Any] = {
            "executionId": str(row.id),
            "actionType": row.action_type,
            "status": row.status,
            "actorSubject": row.actor_subject,
            "targetObjectType": row.target_object_type,
            "targetPrimaryKey": row.target_primary_key,
            "riskTier": risk_tier,
            "createdAt": started.astimezone(UTC).isoformat(),
            "finishedAt": finished.astimezone(UTC).isoformat() if finished else None,
            "errorCode": error_code,
            "durationMs": duration,
        }
        if not classification_allowed(principal, "confidential") and not (
            principal.roles & MANAGER_ROLES
        ):
            data["errorCode"] = "••••"
        result: dict[str, Any] = {
            "objectType": ACTION_LOG_OBJECT_TYPE,
            "primaryKey": str(row.id),
            "title": row.action_type,
            "revision": 1,
            "data": data,
            "links": [
                {
                    "linkType": LINK_TYPE,
                    "objectType": row.target_object_type,
                    "primaryKey": row.target_primary_key,
                }
            ]
            if row.target_object_type and row.target_primary_key
            else [],
        }
        if detail:
            result["parameters"] = row.input
            result["result"] = row.result
            result["auditEventIds"] = list(row.audit_event_ids or [])
        return result


class ActionLogNotFound(ValueError):
    code = "ACTION_LOG_NOT_FOUND"
    status_code = 404

    def __init__(self, execution_id: uuid.UUID) -> None:
        super().__init__(f"action execution not found: {execution_id}")
