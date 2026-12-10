"""Classification and markings (CBAC) decisions for ontology objects."""

from __future__ import annotations

import copy
from typing import Any

from odp_core.auth import Principal
from odp_core.enums import MANAGER_ROLES, Role

CELL_MARKINGS_KEY = "_cellMarkings"
CELL_CLASSIFICATION_KEY = "_cellClassification"
MASK_VALUE = "••••"

CLASSIFICATION_RANK = {
    "public": 0,
    "internal": 1,
    "confidential": 2,
    "restricted": 3,
}


def clearance_rank(principal: Principal) -> int:
    """Highest classification a principal may read.

    Owner/admin see everything; builders/operators get ``confidential`` and
    other members ``internal``. A group named ``clearance:<level>`` raises the
    ceiling, for example ``clearance:restricted``.
    """

    if principal.roles & MANAGER_ROLES:
        rank = CLASSIFICATION_RANK["restricted"]
    elif principal.roles & {Role.BUILDER, Role.OPERATOR}:
        rank = CLASSIFICATION_RANK["confidential"]
    else:
        rank = CLASSIFICATION_RANK["internal"]
    for group in principal.groups:
        level = group.removeprefix("clearance:")
        if level in CLASSIFICATION_RANK:
            rank = max(rank, CLASSIFICATION_RANK[level])
    return rank


def classification_allowed(principal: Principal, level: Any) -> bool:
    if not isinstance(level, str):
        return True
    required = CLASSIFICATION_RANK.get(level)
    return required is None or clearance_rank(principal) >= required


def markings_allowed(principal: Principal, markings: Any) -> bool:
    if not isinstance(markings, list) or not markings:
        return True
    if principal.roles & MANAGER_ROLES:
        return True
    return all(isinstance(item, str) and item in principal.groups for item in markings)


def object_allowed(principal: Principal, config: dict[str, Any]) -> bool:
    return classification_allowed(principal, config.get("classification")) and markings_allowed(
        principal, config.get("markings")
    )


def masked_properties(principal: Principal, config: dict[str, Any]) -> frozenset[str]:
    """Property names whose values must be hidden from this principal."""

    if principal.roles & MANAGER_ROLES:
        return frozenset()
    result: set[str] = set()
    for item in config.get("properties") or []:
        if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
            continue
        if not classification_allowed(principal, item.get("classification")) or not markings_allowed(
            principal, item.get("markings")
        ):
            result.add(str(item["apiName"]))
    return frozenset(result)


def mask_cell_data(
    data: dict[str, Any], principal: Principal
) -> tuple[dict[str, Any], frozenset[str]]:
    """Apply cell-level classification/markings embedded in object data.

    Reserved keys ``_cellMarkings`` and ``_cellClassification`` map property
    names to per-value labels. They are themselves hidden from non-managers.
    Returns the masked copy and the set of hidden property names.
    """

    result = copy.deepcopy(data)
    if principal.roles & MANAGER_ROLES:
        return result, frozenset()

    markers = data.get(CELL_MARKINGS_KEY)
    classifications = data.get(CELL_CLASSIFICATION_KEY)
    hidden: set[str] = {CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY}
    result.pop(CELL_MARKINGS_KEY, None)
    result.pop(CELL_CLASSIFICATION_KEY, None)

    if isinstance(markers, dict):
        for field, value in markers.items():
            if isinstance(field, str) and not markings_allowed(principal, value):
                hidden.add(field)
                if field in result:
                    result[field] = MASK_VALUE
    if isinstance(classifications, dict):
        for field, level in classifications.items():
            if isinstance(field, str) and not classification_allowed(principal, level):
                hidden.add(field)
                if field in result:
                    result[field] = MASK_VALUE
    return result, frozenset(hidden)
