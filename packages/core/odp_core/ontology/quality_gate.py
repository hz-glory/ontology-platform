"""Write-time quality gate for object data.

Read-only assessment lives in ``QualityService``; this module applies the same
declared rules to a single object payload before it is persisted.  Rules carry
an ``enforcement`` mode:

* ``warn`` (default): report only, never blocks a write (backward compatible);
* ``block``: the write fails with a ``QUALITY_RULE_FAILED`` validation issue;
* ``quarantine``: callers divert the payload to a quarantine store instead of
  writing the object.

The gate is intentionally side-effect free; quarantining is owned by the DB
service that has a session and audit context.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class QualityViolation:
    rule: str
    object_type: str
    property: str
    kind: str
    message: str
    enforcement: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "objectType": self.object_type,
            "property": self.property,
            "kind": self.kind,
            "message": self.message,
            "enforcement": self.enforcement,
        }


def _violates(rule: dict[str, Any], value: Any) -> tuple[bool, str]:
    kind = rule.get("kind")
    if kind == "required":
        if value is None or value == "":
            return True, "required property is empty"
    elif kind == "enum":
        allowed = {
            item.strip()
            for item in str(rule.get("value") or "").split(",")
            if item.strip()
        }
        if value is not None and str(value) not in allowed:
            return True, f"value {value!r} is not in {sorted(allowed)}"
    elif kind == "regex":
        pattern = str(rule.get("value") or "")
        try:
            compiled = re.compile(pattern)
        except re.error:
            return True, f"invalid rule pattern {pattern!r}"
        if value is not None and compiled.fullmatch(str(value)) is None:
            return True, f"value {value!r} does not match {pattern!r}"
    elif kind == "range":
        try:
            number = float(value)
        except (TypeError, ValueError):
            return True, f"value {value!r} is not numeric"
        minimum = rule.get("minimum")
        maximum = rule.get("maximum")
        if isinstance(minimum, (int, float)) and number < minimum:
            return True, f"value {number} is below {minimum}"
        if isinstance(maximum, (int, float)) and number > maximum:
            return True, f"value {number} is above {maximum}"
    # `unique` is a cross-record rule and cannot be decided on a single
    # payload; uniqueness is already enforced by build_object_data/_check_unique.
    return False, ""


def evaluate_write_quality(
    rules: Sequence[dict[str, Any]],
    object_type: str,
    data: dict[str, Any],
) -> list[QualityViolation]:
    """Return enforced-rule violations for one object payload."""

    violations: list[QualityViolation] = []
    if not isinstance(data, dict):
        return violations
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("objectType") != object_type:
            continue
        enforcement = rule.get("enforcement", "warn")
        if enforcement not in {"block", "quarantine"}:
            continue
        property_name = rule.get("property")
        if not isinstance(property_name, str):
            continue
        bad, reason = _violates(rule, data.get(property_name))
        if not bad:
            continue
        violations.append(
            QualityViolation(
                rule=str(rule.get("apiName") or "qualityRule"),
                object_type=object_type,
                property=property_name,
                kind=str(rule.get("kind") or ""),
                message=reason,
                enforcement=str(enforcement),
            )
        )
    return violations


def enforced_rules(rules: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rules that participate in write enforcement (block or quarantine)."""

    return [
        rule
        for rule in rules
        if isinstance(rule, dict) and rule.get("enforcement") in {"block", "quarantine"}
    ]
