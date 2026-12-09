"""Classification and markings (CBAC) decisions for ontology objects."""

from __future__ import annotations

from typing import Any

from odp_core.auth import Principal
from odp_core.enums import MANAGER_ROLES, Role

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
