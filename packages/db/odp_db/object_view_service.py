"""Config-as-code object views from the published ontology (R3-1)."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_db.models import OntologyVersion, Project
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound


class ObjectViewNotFound(OntologyServiceError):
    code = "OBJECT_VIEW_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"object view not found: {name}")


class ObjectViewService:
    """Read FDE-authored view definitions from the published ontology."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_views(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id, principal)
        views = version.schema_json.get("spec", {}).get("objectViews") or []
        return [copy.deepcopy(view) for view in views if isinstance(view, dict)]

    def get_view(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        for view in self.list_views(project_id, principal):
            if view.get("apiName") == name:
                return view
        raise ObjectViewNotFound(name)

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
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
