"""Read-only scenario what-if across a filtered object set (R3-3)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_db.action_service import ActionService, ActionServiceError
from odp_db.object_service import ObjectFilter, ObjectService


class ScenarioServiceError(ActionServiceError):
    """Base error for scenario previews."""


class ScenarioTargetMismatch(ScenarioServiceError):
    code = "SCENARIO_TARGET_MISMATCH"
    status_code = 422

    def __init__(self, action_type: str, object_type: str) -> None:
        super().__init__(
            "action target does not match the scenario object type",
            details=[{"actionType": action_type, "objectType": object_type}],
        )


class ScenarioService:
    """Simulate an action on every object matched by a filter."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def preview(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        object_type: str,
        action_type: str,
        parameters: Mapping[str, Any] | None = None,
        filters: tuple[ObjectFilter, ...] = (),
        limit: int = 50,
    ) -> dict[str, Any]:
        if limit < 1 or limit > 200:
            raise ScenarioServiceError("limit must be between 1 and 200")
        actions = ActionService(self.session)
        contract = actions.get_contract(project_id, action_type, principal)
        if contract.target_object_type != object_type or contract.target_parameter is None:
            raise ScenarioTargetMismatch(action_type, object_type)

        page = ObjectService(self.session).list_objects(
            project_id, object_type, principal, filters=filters, limit=limit
        )
        scenarios: list[dict[str, Any]] = []
        for item in page.items:
            values = dict(parameters or {})
            values[contract.target_parameter] = {
                "objectType": object_type,
                "primaryKey": item.primary_key,
            }
            preview = actions.test_action(project_id, action_type, values, principal)
            scenarios.append(
                {
                    "primaryKey": item.primary_key,
                    "title": item.title,
                    "impact": preview.impact.to_dict() if preview.impact is not None else None,
                }
            )
        return {
            "objectType": object_type,
            "actionType": action_type,
            "matched": page.total,
            "scenarios": scenarios,
        }
