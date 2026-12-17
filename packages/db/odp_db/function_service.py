"""Registry and sandboxed invocation of named ontology functions (R2-1)."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections.abc import Iterator
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, ActorType, OntologyVersionStatus
from odp_core.functions import (
    FunctionContract,
    FunctionError,
    call_function,
    functions_for,
)
from odp_core.ids import uuid7
from odp_core.restricted_python import source_version
from odp_db.models import AuditEvent, ObjectRecord, ObjectTypeIndex, OntologyVersion, Project
from odp_db.object_service import property_map
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound


class FunctionNotFoundError(OntologyServiceError):
    code = "FUNCTION_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"function not found: {name}")


class FunctionCallFailed(OntologyServiceError):
    code = "FUNCTION_CALL_FAILED"
    status_code = 422

    def __init__(self, message: str) -> None:
        super().__init__(message)


# Backwards-compatible alias used by callers.
FunctionNotFound = FunctionNotFoundError


class FunctionService:
    """List and invoke functions from the published ontology version."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_functions(
        self, project_id: uuid.UUID, principal: Principal
    ) -> tuple[FunctionContract, ...]:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id, principal)
        return tuple(
            contract
            for _, contract in sorted(functions_for(version.schema_json).items())
        )

    def get_function(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> FunctionContract:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id, principal)
        contract = functions_for(version.schema_json).get(name)
        if contract is None:
            raise FunctionNotFound(name)
        return contract

    def call(
        self,
        project_id: uuid.UUID,
        name: str,
        inputs: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        contract = self.get_function(project_id, name, principal)
        project = self._project(project_id, principal)
        started = time.monotonic()
        try:
            value = call_function(contract, inputs)
        except FunctionError as exc:
            self._audit(project, principal, contract, inputs, 0, "failed", str(exc))
            self.session.commit()
            raise FunctionCallFailed(str(exc)) from exc
        duration_ms = max(0, int(round((time.monotonic() - started) * 1000)))
        self._audit(project, principal, contract, inputs, duration_ms, "succeeded", None)
        self.session.commit()
        return {
            "function": contract.api_name,
            "version": contract.version,
            "value": value,
            "durationMs": duration_ms,
        }

    def aggregate(
        self,
        project_id: uuid.UUID,
        name: str,
        inputs: dict[str, str],
        principal: Principal,
        *,
        object_type: str,
        reducer: str = "sum",
        limit: int = 50_000,
    ) -> dict[str, Any]:
        """Reduce a function's per-object value across an object type (R2-3)."""

        contract = self.get_function(project_id, name, principal)
        project = self._project(project_id, principal)
        version = self._published(project_id, principal)
        if reducer not in {"sum", "avg", "min", "max", "count"}:
            raise FunctionCallFailed(f"unsupported reducer: {reducer}")
        if limit < 1 or limit > 50_000:
            raise FunctionCallFailed("limit must be between 1 and 50000")
        if set(inputs) != set(contract.parameters):
            raise FunctionCallFailed("inputs must match the function parameters")

        type_index = self.session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name == object_type,
            )
        )
        if type_index is None:
            raise FunctionCallFailed(f"unknown object type: {object_type}")
        properties = property_map(type_index.config_json)
        unknown = [name for name in inputs.values() if name not in properties]
        if unknown:
            raise FunctionCallFailed("unknown source properties: " + ", ".join(unknown))

        statement = (
            select(ObjectRecord.data)
            .where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.id)
            .limit(limit)
            .execution_options(yield_per=500)
        )
        values: list[Any] = []
        for data in cast(
            Iterator[dict[str, Any]], self.session.execute(statement).scalars()
        ):
            try:
                value = call_function(contract, {key: data.get(prop) for key, prop in inputs.items()})
            except FunctionError as exc:
                raise FunctionCallFailed(str(exc)) from exc
            if value is not None:
                values.append(value)

        if reducer == "count":
            result: Any = len(values)
        elif not values:
            result = None
        elif reducer == "sum":
            result = sum(values)
        elif reducer == "avg":
            result = sum(values) / len(values)
        elif reducer == "min":
            result = min(values)
        else:
            result = max(values)

        self._audit(
            project,
            principal,
            contract,
            {"objectType": object_type, "inputs": inputs, "reduce": reducer},
            0,
            "succeeded",
            None,
        )
        self.session.commit()
        return {
            "function": contract.api_name,
            "version": contract.version,
            "objectType": object_type,
            "reduce": reducer,
            "value": result,
            "samples": len(values),
        }

    def _audit(
        self,
        project: Project,
        principal: Principal,
        contract: FunctionContract,
        inputs: dict[str, Any],
        duration_ms: int,
        status: str,
        error: str | None,
    ) -> None:
        digest = hashlib.sha256(
            json.dumps(inputs, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if isinstance(principal.actor_type, ActorType)
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="function.called",
                resource_type="function",
                resource_id=contract.api_name,
                event_metadata={
                    "version": contract.version,
                    "language": contract.language,
                    "runtimeVersion": source_version(contract.expression),
                    "inputsDigest": digest,
                    "durationMs": duration_ms,
                    "status": status,
                    "error": error,
                },
            )
        )

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion:
        project = self._project(project_id, principal)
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
            raise ProjectNotFound(project_id)
        return version
