"""Registry and sandboxed invocation of named ontology functions (R2-1)."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from typing import Any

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
from odp_db.models import AuditEvent, OntologyVersion, Project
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
