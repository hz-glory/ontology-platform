"""Read-only data-quality assessment against declared rules (R4-4a)."""

from __future__ import annotations

import re
import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_db.models import ObjectRecord, OntologyVersion, Project
from odp_db.ontology_service import ProjectNotFound


class QualityService:
    """Evaluate FDE-authored quality rules over active objects."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def assess(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 10_000
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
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
        spec = (version.schema_json.get("spec") if version is not None else {}) or {}
        rules = [item for item in spec.get("qualityRules") or [] if isinstance(item, dict)]
        if not rules:
            return {"rules": [], "violations": [], "scanned": 0}

        objects = self.session.execute(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.id)
            .limit(min(max(limit, 1), 50_000))
        ).scalars().all()

        by_type: dict[str, list[ObjectRecord]] = {}
        for record in objects:
            by_type.setdefault(record.object_type, []).append(record)

        violations: list[dict[str, Any]] = []
        for rule in rules:
            object_type = rule.get("objectType")
            property_name = rule.get("property")
            kind = rule.get("kind")
            if not isinstance(object_type, str) or not isinstance(property_name, str):
                continue
            candidates = by_type.get(object_type, [])
            values = [record.data.get(property_name) for record in candidates]
            bad: list[str] = []
            if kind == "required":
                bad = [
                    record.primary_key
                    for record, value in zip(candidates, values, strict=True)
                    if value is None or value == ""
                ]
            elif kind == "enum":
                allowed = {
                    item.strip() for item in str(rule.get("value") or "").split(",") if item.strip()
                }
                bad = [
                    record.primary_key
                    for record, value in zip(candidates, values, strict=True)
                    if value is not None and str(value) not in allowed
                ]
            elif kind == "regex":
                pattern = str(rule.get("value") or "")
                try:
                    compiled = re.compile(pattern)
                except re.error:
                    compiled = None
                bad = [
                    record.primary_key
                    for record, value in zip(candidates, values, strict=True)
                    if value is not None
                    and (compiled is None or compiled.fullmatch(str(value)) is None)
                ]
            elif kind == "range":
                minimum = rule.get("minimum")
                maximum = rule.get("maximum")
                bad = []
                for record, value in zip(candidates, values, strict=True):
                    if value is None:
                        continue
                    try:
                        number = float(value)
                    except (TypeError, ValueError):
                        bad.append(record.primary_key)
                        continue
                    if (isinstance(minimum, (int, float)) and number < minimum) or (
                        isinstance(maximum, (int, float)) and number > maximum
                    ):
                        bad.append(record.primary_key)
            elif kind == "unique":
                counts = Counter(str(value) for value in values if value is not None)
                bad = [
                    record.primary_key
                    for record, value in zip(candidates, values, strict=True)
                    if value is not None and counts[str(value)] > 1
                ]
            violations.append(
                {
                    "apiName": rule.get("apiName"),
                    "objectType": object_type,
                    "property": property_name,
                    "kind": kind,
                    "severity": rule.get("severity", "error"),
                    "violations": len(bad),
                    "samples": bad[:10],
                }
            )
        return {
            "rules": [rule.get("apiName") for rule in rules],
            "violations": violations,
            "scanned": len(objects),
        }
