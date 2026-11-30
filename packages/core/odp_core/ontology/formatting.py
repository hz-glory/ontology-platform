"""Metadata-driven display formatting for object property values.

Formatting is a *presentation* concern: it never changes stored data.  The
engine resolves ``_valueTypeConfig`` (injected at publish time) and the
property's own ``valueFormatting`` / ``conditionalFormatting`` into a small
``displayValues`` map returned alongside raw object data.

Only a fixed set of format tokens is interpreted — no user-authored code is
executed.  Conditional tones use the same restricted CEL evaluator as derived
properties, with ``value`` and ``data`` in scope.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from odp_core.cel import CelError, evaluate_cel

_NUMBER_TOKEN = re.compile(r"^decimal:(\d{1,6})$")
_CURRENCY_TOKEN = re.compile(r"^currency:([A-Z]{3})$")


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _format_numeric(value: Any, digits: int | None) -> str | None:
    number = _to_decimal(value)
    if number is None:
        return None
    if digits is None:
        return str(value)
    quantum = Decimal(1).scaleb(-digits)
    rounded = number.quantize(quantum, rounding=ROUND_HALF_UP)
    return f"{rounded:.{digits}f}"


def _format_text(value: Any, property_config: dict[str, Any]) -> str | None:
    value_type = property_config.get("_valueTypeConfig")
    value_type = value_type if isinstance(value_type, dict) else {}
    data_type = property_config.get("dataType")
    data_type = data_type if isinstance(data_type, dict) else {}

    display_format = value_type.get("displayFormat") or property_config.get("valueFormatting")
    display_format = display_format.strip() if isinstance(display_format, str) else ""
    unit = value_type.get("unit") if isinstance(value_type.get("unit"), str) else None

    scale = value_type.get("scale")
    if not isinstance(scale, int):
        scale = data_type.get("scale") if isinstance(data_type.get("scale"), int) else None

    # Money is stored as {amount, currency}; render the amount with the
    # declared scale and keep the currency code explicit.
    if isinstance(value, dict) and "amount" in value:
        amount = _format_numeric(value.get("amount"), scale if scale is not None else 2)
        currency = value.get("currency")
        if amount is not None:
            suffix = f" {currency}" if isinstance(currency, str) and currency else ""
            return f"{amount}{suffix}"
        return None

    if display_format == "percent":
        number = _to_decimal(value)
        if number is None:
            return None
        return f"{number * 100:.{scale or 2}f}%"

    match = _NUMBER_TOKEN.match(display_format)
    if match:
        return _format_numeric(value, int(match.group(1)))

    match = _CURRENCY_TOKEN.match(display_format)
    if match:
        amount = _format_numeric(value, scale if scale is not None else 2)
        return f"{match.group(1)} {amount}" if amount is not None else None

    if display_format == "uppercase" and isinstance(value, str):
        return value.upper()
    if display_format == "lowercase" and isinstance(value, str):
        return value.lower()

    text = _format_numeric(value, scale) if scale is not None else None
    if text is None:
        text = str(value)
    if unit:
        return f"{text} {unit}"
    return text if text != str(value) else None


def _conditional_tone(
    value: Any,
    data: dict[str, Any],
    property_config: dict[str, Any],
) -> str | None:
    rules = property_config.get("conditionalFormatting")
    if not isinstance(rules, list):
        return None
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        expression = rule.get("when")
        tone = rule.get("tone")
        if not isinstance(expression, str) or tone not in {
            "neutral",
            "success",
            "warning",
            "danger",
        }:
            continue
        try:
            if evaluate_cel(expression, {"value": value, "data": data}):
                return str(tone)
        except CelError:
            # A malformed expression must never break an object read.
            continue
    return None


def format_display_values(
    config: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Return ``{property: {text?, tone?}}`` for properties present in ``data``."""

    properties = config.get("properties")
    if not isinstance(properties, list) or not isinstance(data, dict):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for property_config in properties:
        if not isinstance(property_config, dict):
            continue
        name = property_config.get("apiName")
        if not isinstance(name, str) or name not in data:
            continue
        value = data[name]
        payload: dict[str, Any] = {}
        text = _format_text(value, property_config)
        if text is not None:
            payload["text"] = text
        tone = _conditional_tone(value, data, property_config)
        if tone is not None:
            payload["tone"] = tone
        if payload:
            result[name] = payload
    return result
