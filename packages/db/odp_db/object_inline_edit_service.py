"""Inline field edit that goes through an FDE-declared action contract (D6).

There is deliberately no raw object PATCH endpoint. An inline edit resolves a
published action, verifies that it modifies exactly one property of the target
object type through a ``modifyObject`` rule, then delegates to ActionService so
the normal parameter typing, permission, approval, idempotency, audit and
outbox machinery applies.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_db.action_service import ActionService
from odp_db.models import ActionTypeIndex
from odp_db.object_service import ObjectService
from odp_db.ontology_service import OntologyService


class InlineEditInvalid(ValueError):
    code = "INVALID_INLINE_EDIT_ACTION"

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.details = details or []


class ObjectInlineEditService:
    def __init__(self, session: Session) -> None:
        self.session = session

    @staticmethod
    def _binding(action: ActionTypeIndex, object_type: str, property_name: str) -> tuple[str, str]:
        config = action.config_json or {}
        parameters = [item for item in (config.get("parameters") or []) if isinstance(item, dict)]
        names = {str(item.get("name")) for item in parameters if isinstance(item.get("name"), str)}
        object_params = [
            str(item["name"])
            for item in parameters
            if isinstance(item.get("name"), str)
            and isinstance(item.get("dataType"), dict)
            and item["dataType"].get("type") == "objectRef"
            and item["dataType"].get("objectType") == object_type
        ]
        if len(object_params) != 1:
            raise InlineEditInvalid(
                "inline edit action needs exactly one objectRef parameter for this object type"
            )
        object_param = object_params[0]
        rules = [item for item in (config.get("rules") or []) if isinstance(item, dict)]
        if len(rules) != 1 or rules[0].get("type") != "modifyObject":
            raise InlineEditInvalid("inline edit action must declare exactly one modifyObject rule")
        if rules[0].get("object") != f"${object_param}":
            raise InlineEditInvalid("inline edit action targets the wrong object")
        assignments = rules[0].get("assignments")
        if not isinstance(assignments, dict) or set(assignments) != {property_name}:
            raise InlineEditInvalid("inline edit action must assign exactly the requested property")
        expression = assignments[property_name]
        if not isinstance(expression, str) or not expression.startswith("$"):
            raise InlineEditInvalid("inline edit assignment must reference a value parameter")
        value_param = expression[1:]
        if value_param not in names or value_param == object_param:
            raise InlineEditInvalid("inline edit value parameter is not declared")
        return object_param, value_param

    def inline_edit(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        *,
        action: str,
        property_name: str,
        value: Any,
        idempotency_key: str,
        principal: Principal,
    ) -> dict[str, Any]:
        ontology = OntologyService(self.session)
        published = ontology.get_action_type(project_id, action, principal)
        properties = ontology.get_object_type(project_id, object_type, principal).config_json.get(
            "properties"
        ) or []
        property_config = next(
            (item for item in properties if isinstance(item, dict) and item.get("apiName") == property_name),
            None,
        )
        if property_config is None:
            raise InlineEditInvalid(f"unknown property: {property_name}")
        if property_config.get("derived") or property_config.get("sensitive"):
            raise InlineEditInvalid("derived and sensitive properties cannot be inline edited")
        object_param, value_param = self._binding(published, object_type, property_name)

        execution = ActionService(self.session).execute(
            project_id,
            action,
            {
                object_param: {"objectType": object_type, "primaryKey": primary_key},
                value_param: value,
            },
            principal,
            idempotency_key=idempotency_key,
        )
        view = ObjectService(self.session).get_object(project_id, object_type, primary_key, principal)
        return {
            "action": action,
            "executionId": str(execution.id),
            "status": execution.status,
            "object": view.to_dict(),
        }
