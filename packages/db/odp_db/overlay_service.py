"""Project-scoped ontology overlay plan/apply (R4-6)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES, OntologyVersionStatus
from odp_core.ontology import OverlayError, apply_overlay, plan_overlay
from odp_db.models import OntologyVersion, Project
from odp_db.ontology_service import ProjectNotFound


class OverlayService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _context(
        self, project_id: uuid.UUID, principal: Principal
    ) -> tuple[Project, OntologyVersion]:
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
        return project, version

    def plan(
        self, project_id: uuid.UUID, overlay: dict[str, Any], principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        _, version = self._context(project_id, principal)
        steps = plan_overlay(version.schema_json, overlay)
        return {"steps": steps, "count": len(steps)}

    def apply(
        self, project_id: uuid.UUID, overlay: dict[str, Any], principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        project, version = self._context(project_id, principal)
        try:
            merged = apply_overlay(version.schema_json, overlay)
        except OverlayError as exc:
            raise OverlayError(str(exc)) from exc
        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == "draft",
            )
        )
        if draft is None:
            raise ProjectNotFound(project_id)
        draft.schema_json = merged
        draft.revision += 1
        self.session.commit()
        return {"status": "draft_updated", "revision": draft.revision}
