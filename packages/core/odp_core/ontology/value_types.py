"""Resolve reusable value types declared in an ontology pack (R1-1)."""

from __future__ import annotations

from typing import Any


def value_types_for(pack: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return ``apiName -> value type config`` from a pack's ``spec.valueTypes``."""

    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return {}
    items = spec.get("valueTypes")
    if not isinstance(items, list):
        return {}
    return {
        item["apiName"]: item
        for item in items
        if isinstance(item, dict) and isinstance(item.get("apiName"), str)
    }


def resolved_value_type_config(
    property_config: dict[str, Any],
    value_types: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve a property's ``valueType`` reference into a merged config.

    Returns ``None`` when the property does not reference a value type. Unknown
    references are rejected by semantic validation before publish, so a missing
    entry here simply behaves like no value type at runtime.
    """

    name = property_config.get("valueType")
    if not isinstance(name, str):
        return None
    resolved = value_types.get(name)
    if resolved is None:
        return None
    config = dict(resolved)
    config["apiName"] = name
    return config
