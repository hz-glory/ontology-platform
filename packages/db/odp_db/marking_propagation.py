"""Explicit multi-hop marking/classification propagation (D9).

Out of the box nothing changes: propagation only runs when an FDE declares a
``markingPropagations`` chain in the published ontology pack. A declared chain
walks the listed link types from the source object type and folds the
classification/markings of every reached object into the source object's
effective constraints. Those constraints are enforced at every read exit
(object detail/list, linked objects, derived link values and AI retrieval).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.ontology import CELL_CLASSIFICATION_KEY, CELL_MARKINGS_KEY
from odp_core.ontology.markings import (
    CLASSIFICATION_RANK,
    classification_allowed,
    markings_allowed,
)
from odp_db.models import ObjectLink, ObjectRecord, OntologyVersion


@dataclass(frozen=True, slots=True)
class PropagationRule:
    api_name: str
    object_type: str
    links: tuple[str, ...]
    max_hops: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "objectType": self.object_type,
            "links": list(self.links),
            "maxHops": self.max_hops,
        }


@dataclass(frozen=True, slots=True)
class Constraints:
    classification: str | None = None
    markings: frozenset[str] = frozenset()

    def merge(self, other: Constraints) -> Constraints:
        current = CLASSIFICATION_RANK.get(self.classification or "", -1)
        incoming = CLASSIFICATION_RANK.get(other.classification or "", -1)
        classification = self.classification if current >= incoming else other.classification
        return Constraints(classification, self.markings | other.markings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "classification": self.classification,
            "markings": sorted(self.markings),
        }


def rules_for_version(version: OntologyVersion, object_type: str) -> tuple[PropagationRule, ...]:
    spec = (version.schema_json or {}).get("spec") or {}
    items = spec.get("markingPropagations") or []
    rules: list[PropagationRule] = []
    for item in items:
        if not isinstance(item, dict) or item.get("objectType") != object_type:
            continue
        name = item.get("apiName")
        links = item.get("links")
        if not isinstance(name, str) or not isinstance(links, list):
            continue
        chain = tuple(link for link in links if isinstance(link, str))
        hops = item.get("maxHops", len(chain))
        if not isinstance(hops, int) or not 1 <= hops <= 5:
            hops = len(chain)
        rules.append(
            PropagationRule(
                api_name=name,
                object_type=object_type,
                links=chain[:hops],
                max_hops=min(hops, len(chain)),
            )
        )
    return tuple(rules)


def _type_configs(version: OntologyVersion) -> dict[str, dict[str, Any]]:
    spec = (version.schema_json or {}).get("spec") or {}
    return {
        str(item["apiName"]): item
        for item in (spec.get("objectTypes") or [])
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def constraints_for_record(
    record: ObjectRecord,
    type_configs: Mapping[str, dict[str, Any]],
) -> Constraints:
    """Own type-level and cell-level constraints of one object."""

    config = type_configs.get(record.object_type) or {}
    markings = {str(item) for item in (config.get("markings") or []) if isinstance(item, str)}
    classification = config.get("classification") if isinstance(config.get("classification"), str) else None
    data = record.data or {}
    cell_markings = data.get(CELL_MARKINGS_KEY)
    if isinstance(cell_markings, dict):
        for value in cell_markings.values():
            if isinstance(value, list):
                markings.update(str(item) for item in value if isinstance(item, str))
            elif isinstance(value, str):
                markings.add(value)
    cell_classification = data.get(CELL_CLASSIFICATION_KEY)
    if isinstance(cell_classification, dict):
        for level in cell_classification.values():
            if isinstance(level, str) and CLASSIFICATION_RANK.get(level, -1) > CLASSIFICATION_RANK.get(
                classification or "", -1
            ):
                classification = level
    return Constraints(classification, frozenset(markings))


def effective_constraints(
    session: Session,
    project_id: uuid.UUID,
    version: OntologyVersion,
    object_type: str,
    record_ids: Iterable[uuid.UUID],
    *,
    rules: Sequence[PropagationRule] | None = None,
) -> dict[uuid.UUID, Constraints]:
    """Fold declared multi-hop constraints into each source object."""

    seeds = set(record_ids)
    active_rules = rules if rules is not None else rules_for_version(version, object_type)
    type_configs = _type_configs(version)
    result: dict[uuid.UUID, Constraints] = {}
    if not seeds:
        return result

    seed_rows = list(
        session.scalars(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project_id,
                ObjectRecord.id.in_(seeds),
                ObjectRecord.deleted_at.is_(None),
            )
        )
    )
    for row in seed_rows:
        result[row.id] = constraints_for_record(row, type_configs)
    if not active_rules or not seed_rows:
        return result

    for rule in active_rules:
        for seed_id in seeds:
            if seed_id not in result:
                continue
            folded = result[seed_id]
            frontier = [seed_id]
            for link_type in rule.links:
                if not frontier:
                    break
                targets = {
                    row.to_object_id
                    for row in session.scalars(
                        select(ObjectLink).where(
                            ObjectLink.project_id == project_id,
                            ObjectLink.link_type == link_type,
                            ObjectLink.from_object_id.in_(frontier),
                        )
                    )
                }
                if not targets:
                    break
                reached = session.scalars(
                    select(ObjectRecord).where(
                        ObjectRecord.project_id == project_id,
                        ObjectRecord.id.in_(targets),
                        ObjectRecord.deleted_at.is_(None),
                    )
                )
                for linked_record in reached:
                    folded = folded.merge(constraints_for_record(linked_record, type_configs))
                frontier = list(targets)
            result[seed_id] = folded
    return result


def constraints_allowed(principal: Principal, constraints: Constraints) -> bool:
    return classification_allowed(principal, constraints.classification) and markings_allowed(
        principal, list(constraints.markings)
    )


def allowed_record_ids(
    session: Session,
    project_id: uuid.UUID,
    version: OntologyVersion,
    object_type: str,
    record_ids: Iterable[uuid.UUID],
    principal: Principal,
) -> set[uuid.UUID]:
    """Return the subset of IDs whose declared propagation passes CBAC."""

    seeds = set(record_ids)
    if not seeds:
        return set()
    rules = rules_for_version(version, object_type)
    if not rules:
        return seeds  # undeclared behaviour is unchanged
    constraints = effective_constraints(
        session, project_id, version, object_type, seeds, rules=rules
    )
    return {
        object_id
        for object_id in seeds
        if constraints_allowed(principal, constraints.get(object_id, Constraints()))
    }
