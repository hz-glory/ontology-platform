"""Multi-source duplicate detection, survivorship, and governed merge (R4-4b)."""

from __future__ import annotations

import copy
import uuid
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES, OntologyVersionStatus
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, ObjectRecord, OntologyVersion, Project
from odp_db.object_service import ObjectNotFound, ObjectService
from odp_db.ontology_service import ProjectNotFound


class EntityResolutionNotFound(ValueError):
    code = "ENTITY_RESOLUTION_NOT_FOUND"
    status_code = 404

    def __init__(self, name: str) -> None:
        super().__init__(f"entity resolution not found: {name}")


class EntityResolutionService:
    """Detect duplicates by declared keys and merge them via archive."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_rules(self, project_id: uuid.UUID, principal: Principal) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        version = self._published(project_id, principal)
        spec = (version.schema_json.get("spec") if version is not None else {}) or {}
        return [
            dict(item)
            for item in spec.get("entityResolutions") or []
            if isinstance(item, dict)
        ]

    def find_duplicates(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        rule = self._rule(project_id, name, principal)
        project = self._project(project_id)
        keys = [str(key) for key in rule.get("matchKeys") or []]
        source = rule.get("sourceProperty")
        records = self.session.execute(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == rule.get("objectType"),
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.primary_key)
        ).scalars().all()

        groups: dict[tuple[str, ...], list[ObjectRecord]] = defaultdict(list)
        for record in records:
            signature = tuple(
                str(record.data.get(key)) if record.data.get(key) is not None else ""
                for key in keys
            )
            if any(signature):
                groups[signature].append(record)

        duplicates = []
        for signature, members in sorted(groups.items()):
            if len(members) < 2:
                continue
            ordered = self._ordered_members(members, rule, source)
            confidence, confidence_details = self._confidence(members, rule)
            duplicates.append(
                {
                    "signature": dict(zip(keys, signature, strict=True)),
                    "objects": [
                        {
                            "primaryKey": member.primary_key,
                            "title": member.title,
                            "revision": member.revision,
                            "source": member.data.get(source) if isinstance(source, str) else None,
                            "completeness": self._completeness(member),
                        }
                        for member in ordered
                    ],
                    "suggestedSurvivor": ordered[0].primary_key,
                    "confidence": confidence,
                    "confidenceDetails": confidence_details,
                    "goldenRecord": self._golden_record(ordered, rule),
                }
            )
        return {
            "apiName": name,
            "objectType": rule.get("objectType"),
            "strategy": rule.get("strategy"),
            "autoMerge": rule.get("autoMerge") is True,
            "duplicates": duplicates,
        }

    def merge(
        self,
        project_id: uuid.UUID,
        name: str,
        survivor: str | None,
        duplicates: list[str],
        principal: Principal,
        *,
        mode: str = "manual",
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        rule = self._rule(project_id, name, principal)
        project = self._project(project_id)
        object_type = str(rule.get("objectType"))
        objects = ObjectService(self.session)
        if not survivor:
            survivor = self._suggest_survivor(project_id, rule, duplicates, principal)
        if not survivor:
            return {"merged": 0, "error": "survivor not found"}

        members: list[ObjectRecord] = []
        for primary_key in [survivor, *duplicates]:
            if primary_key in [member.primary_key for member in members]:
                continue
            try:
                view = objects.get_object(project_id, object_type, primary_key, principal)
            except ObjectNotFound:
                continue
            record = self.session.get(ObjectRecord, view.id)
            if record is not None:
                members.append(record)
        if not any(member.primary_key == survivor for member in members):
            return {"merged": 0, "error": "survivor not found"}

        self._apply_golden_record(project, rule, members, survivor, principal)
        merged = 0
        for primary_key in duplicates:
            if primary_key == survivor:
                continue
            try:
                duplicate_view = objects.get_object(
                    project_id, object_type, primary_key, principal
                )
            except ObjectNotFound:
                continue
            try:
                objects.archive_object(
                    project_id,
                    object_type,
                    primary_key,
                    duplicate_view.revision,
                    principal,
                    idempotency_key=f"merge:{name}:{survivor}:{primary_key}",
                )
            except Exception:
                self.session.rollback()
                continue
            self.session.add(
                AuditEvent(
                    id=uuid7(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    event_type="entity.resolved",
                    resource_type="entity_resolution",
                    resource_id=name,
                    event_metadata={
                        "survivor": survivor,
                        "merged": primary_key,
                        "objectType": object_type,
                        "mode": mode,
                    },
                )
            )
            self.session.commit()
            merged += 1
        return {"apiName": name, "survivor": survivor, "merged": merged, "mode": mode}

    def auto_merge(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, Any]:
        """Auto-merge confident groups when the rule opts in to survivorship."""

        require_role(principal, MANAGER_ROLES)
        rule = self._rule(project_id, name, principal)
        if rule.get("autoMerge") is not True:
            return {"apiName": name, "evaluated": 0, "merged": 0, "skipped": 0}
        threshold = rule.get("confidenceThreshold")
        threshold_value = float(threshold) if isinstance(threshold, (int, float)) else 0.8
        project = self._project(project_id)
        report = self.find_duplicates(project_id, name, principal)
        evaluated = 0
        merged = 0
        skipped = 0
        for group in report["duplicates"]:
            evaluated += 1
            confidence = float(group.get("confidence") or 0)
            if confidence < threshold_value:
                skipped += 1
                continue
            survivor = str(group.get("suggestedSurvivor") or "")
            others = [
                str(item["primaryKey"])
                for item in group["objects"]
                if item["primaryKey"] != survivor
            ]
            result = self.merge(
                project_id,
                name,
                survivor,
                others,
                principal,
                mode="auto",
            )
            if result.get("merged"):
                self.session.add(
                    AuditEvent(
                        id=uuid7(),
                        tenant_id=project.tenant_id,
                        project_id=project_id,
                        actor_type=principal.actor_type.value,
                        actor_id=principal.actor_id,
                        event_type="entity.auto_merged",
                        resource_type="entity_resolution",
                        resource_id=name,
                        event_metadata={
                            "survivor": survivor,
                            "confidence": confidence,
                            "strategy": rule.get("strategy"),
                        },
                    )
                )
                self.session.commit()
                merged += int(result["merged"])
            else:
                skipped += 1
        return {
            "apiName": name,
            "evaluated": evaluated,
            "merged": merged,
            "skipped": skipped,
        }

    # ------------------------------------------------------------------
    # Survivorship helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _completeness(record: ObjectRecord) -> int:
        return len([value for value in record.data.values() if value not in (None, "")])

    @staticmethod
    def _source_rank(record: ObjectRecord, rule: dict[str, Any], source: Any) -> int:
        priorities = [str(item) for item in rule.get("sourcePriority") or []]
        if not priorities or not isinstance(source, str):
            return 0
        value = record.data.get(source)
        try:
            return priorities.index(str(value))
        except ValueError:
            return len(priorities)

    @classmethod
    def _ordered_members(
        cls,
        members: list[ObjectRecord],
        rule: dict[str, Any],
        source: Any,
    ) -> list[ObjectRecord]:
        return sorted(
            members,
            key=lambda item: (
                cls._source_rank(item, rule, source),
                -cls._completeness(item),
                item.primary_key,
            ),
        )

    @classmethod
    def _confidence(
        cls, members: list[ObjectRecord], rule: dict[str, Any]
    ) -> tuple[float, list[dict[str, Any]]]:
        """Weighted, explainable confidence from field agreement + source rank.

        Each comparable field contributes ``weight * agreement`` where
        agreement is the share of members whose value equals the survivor's.
        ``confidenceWeights`` overrides the default weight of 1.0. A source
        priority bonus is added when the survivor comes from the highest
        priority source; the result is capped at 1.0.
        """

        if len(members) < 2:
            return 1.0, []
        fields = [str(item) for item in rule.get("confidenceFields") or []]
        comparable = list(dict.fromkeys(fields + [str(item) for item in rule.get("matchKeys") or []]))
        if not comparable:
            return 1.0, []
        raw_weights = rule.get("confidenceWeights")
        weights = raw_weights if isinstance(raw_weights, dict) else {}
        ordered = cls._ordered_members(members, rule, rule.get("sourceProperty"))
        survivor = ordered[0].data
        details: list[dict[str, Any]] = []
        total_weight = 0.0
        weighted = 0.0
        for field in comparable:
            raw_weight = weights.get(field, 1.0)
            weight = float(raw_weight) if isinstance(raw_weight, (int, float)) else 1.0
            agreeing = sum(
                1 for member in members if member.data.get(field) == survivor.get(field)
            )
            agreement = agreeing / len(members)
            details.append(
                {
                    "field": field,
                    "weight": round(weight, 4),
                    "agreement": round(agreement, 4),
                    "expected": survivor.get(field),
                }
            )
            weighted += weight * agreement
            total_weight += weight
        score = weighted / total_weight if total_weight else 0.0
        bonus = rule.get("sourcePriorityBonus")
        if (
            isinstance(bonus, (int, float))
            and isinstance(rule.get("sourcePriority"), list)
            and cls._source_rank(ordered[0], rule, rule.get("sourceProperty")) == 0
        ):
            score = min(1.0, score + float(bonus))
        return round(score, 4), details

    @classmethod
    def _golden_record(
        cls, members: list[ObjectRecord], rule: dict[str, Any]
    ) -> dict[str, Any]:
        fields = [str(item) for item in rule.get("goldenFields") or []]
        return {
            field: value
            for field in fields
            if (value := next(
                (member.data.get(field) for member in members if member.data.get(field) not in (None, "")),
                None,
            )) is not None
        }

    def _suggest_survivor(
        self,
        project_id: uuid.UUID,
        rule: dict[str, Any],
        primary_keys: list[str],
        principal: Principal,
    ) -> str | None:
        records: list[ObjectRecord] = []
        for primary_key in primary_keys:
            try:
                view = ObjectService(self.session).get_object(
                    project_id, str(rule.get("objectType")), primary_key, principal
                )
            except ObjectNotFound:
                continue
            record = self.session.get(ObjectRecord, view.id)
            if record is not None:
                records.append(record)
        if not records:
            return None
        ordered = self._ordered_members(records, rule, rule.get("sourceProperty"))
        return ordered[0].primary_key

    def _apply_golden_record(
        self,
        project: Project,
        rule: dict[str, Any],
        members: list[ObjectRecord],
        survivor: str,
        principal: Principal,
    ) -> None:
        fields = [str(item) for item in rule.get("goldenFields") or []]
        if not fields:
            return
        record = next((item for item in members if item.primary_key == survivor), None)
        if record is None:
            return
        golden = self._golden_record(members, rule)
        before = {field: record.data.get(field) for field in fields}
        if all(before[field] == golden.get(field) for field in fields):
            return
        data = dict(record.data)
        for field, value in golden.items():
            data[field] = copy.deepcopy(value)
        record.data = data
        record.revision += 1
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="entity.golden_record",
                resource_type="entity_resolution",
                resource_id=str(rule.get("apiName")),
                event_metadata={
                    "survivor": survivor,
                    "objectType": rule.get("objectType"),
                    "before": before,
                    "after": golden,
                },
            )
        )
        self.session.commit()

    def _rule(self, project_id: uuid.UUID, name: str, principal: Principal) -> dict[str, Any]:
        for rule in self.list_rules(project_id, principal):
            if rule.get("apiName") == name:
                return rule
        raise EntityResolutionNotFound(name)

    def _project(self, project_id: uuid.UUID) -> Project:
        statement = select(Project).where(Project.id == project_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion | None:
        return self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
