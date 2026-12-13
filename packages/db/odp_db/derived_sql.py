"""Compile simple arithmetic derived-property expressions to SQL (R1-2a).

Only a deliberately small CEL subset is compiled: numeric literals, stored
numeric properties, chained derived properties, ``+ - * /``, parentheses and
unary minus. Anything else stays read-time only and is not queryable.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import Numeric, cast, func, literal, select
from sqlalchemy.orm import aliased
from sqlalchemy.sql.elements import ColumnElement

from odp_db.models import ObjectLink, ObjectRecord

_TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|([()+\-*/.]))")
_NUMERIC_TYPES = frozenset({"integer", "long", "double", "decimal"})


def _tokenize(expression: str) -> list[tuple[str, str]] | None:
    tokens: list[tuple[str, str]] = []
    position = 0
    while position < len(expression):
        match = _TOKEN.match(expression, position)
        if match is None:
            return None
        number, name, operator = match.groups()
        if number is not None:
            tokens.append(("number", number))
        elif name is not None:
            tokens.append(("name", name))
        elif operator is not None:
            tokens.append(("operator", operator))
        position = match.end()
    return tokens


def _parse(tokens: list[tuple[str, str]]) -> tuple[Any, int] | None:
    def parse_expr(index: int) -> tuple[Any, int] | None:
        left = parse_term(index)
        if left is None:
            return None
        node, index = left
        while index < len(tokens) and tokens[index] == ("operator", "+") or (
            index < len(tokens) and tokens[index] == ("operator", "-")
        ):
            operator = tokens[index][1]
            right = parse_term(index + 1)
            if right is None:
                return None
            right_node, index = right
            node = ("binary", operator, node, right_node)
        return node, index

    def parse_term(index: int) -> tuple[Any, int] | None:
        left = parse_factor(index)
        if left is None:
            return None
        node, index = left
        while index < len(tokens) and tokens[index][0] == "operator" and tokens[index][1] in {"*", "/"}:
            operator = tokens[index][1]
            right = parse_factor(index + 1)
            if right is None:
                return None
            right_node, index = right
            node = ("binary", operator, node, right_node)
        return node, index

    def parse_factor(index: int) -> tuple[Any, int] | None:
        if index >= len(tokens):
            return None
        kind, value = tokens[index]
        if kind == "number":
            try:
                Decimal(value)
            except InvalidOperation:
                return None
            return ("number", value), index + 1
        if kind == "name":
            if (
                index + 2 < len(tokens)
                and tokens[index + 1] == ("operator", ".")
                and tokens[index + 2][0] == "name"
            ):
                return ("linkref", value, tokens[index + 2][1]), index + 3
            return ("name", value), index + 1
        if kind == "operator" and value == "-":
            nested = parse_factor(index + 1)
            if nested is None:
                return None
            node, next_index = nested
            return ("negate", node), next_index
        if kind == "operator" and value == "(":
            nested = parse_expr(index + 1)
            if nested is None:
                return None
            node, next_index = nested
            if next_index >= len(tokens) or tokens[next_index] != ("operator", ")"):
                return None
            return node, next_index + 1
        return None

    parsed = parse_expr(0)
    if parsed is None:
        return None
    node, index = parsed
    return node if index == len(tokens) else None


def _concrete_type(
    data_type: Any, shared_types: dict[str, dict[str, Any]], depth: int = 0
) -> dict[str, Any]:
    if not isinstance(data_type, dict) or depth > 20:
        return {}
    if data_type.get("type") != "shared":
        return data_type
    name = data_type.get("sharedPropertyType")
    shared = shared_types.get(name) if isinstance(name, str) else None
    return _concrete_type(shared.get("dataType"), shared_types, depth + 1) if shared else {}


def _build(
    node: Any,
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    seen: frozenset[str],
    link_refs: dict[str, Any] | None = None,
    object_type: str | None = None,
) -> ColumnElement[Any] | None:
    kind = node[0]
    if kind == "number":
        return cast(literal(node[1]), Numeric)
    if kind == "linkref":
        alias, property_name = node[1], node[2]
        ref = (link_refs or {}).get(alias)
        if not isinstance(ref, dict) or not object_type:
            return None
        direction = ref.get("direction")
        link_type = ref.get("linkType")
        if direction not in {"outgoing", "incoming"} or not isinstance(link_type, str):
            return None
        anchor = (
            ObjectLink.from_object_id if direction == "outgoing" else ObjectLink.to_object_id
        )
        related = (
            ObjectLink.to_object_id if direction == "outgoing" else ObjectLink.from_object_id
        )
        linked = aliased(ObjectRecord)
        link = (
            select(related)
            .where(
                ObjectLink.project_id == ObjectRecord.project_id,
                ObjectLink.link_type == link_type,
                anchor == ObjectRecord.id,
            )
            .limit(1)
        )
        return (
            select(cast(linked.data[property_name].astext, Numeric))
            .where(
                linked.id.in_(link),
                linked.deleted_at.is_(None),
            )
            .limit(1)
            .scalar_subquery()
        )
    if kind == "name":
        name = node[1]
        config = properties.get(name)
        if not isinstance(config, dict):
            return None
        derived = config.get("derived")
        if isinstance(derived, dict):
            if name in seen:
                return None
            nested = derived.get("expression")
            if not isinstance(nested, str):
                return None
            return compile_derived_sql(
                nested, properties, shared_types, seen | {name}, link_refs, object_type
            )
        data_type = _concrete_type(config.get("dataType"), shared_types)
        if data_type.get("type") not in _NUMERIC_TYPES:
            return None
        return cast(ObjectRecord.data[name].astext, Numeric)
    if kind == "negate":
        inner = _build(node[1], properties, shared_types, seen, link_refs, object_type)
        return -inner if inner is not None else None
    if kind == "binary":
        _, operator, left_node, right_node = node
        left = _build(left_node, properties, shared_types, seen, link_refs, object_type)
        right = _build(right_node, properties, shared_types, seen, link_refs, object_type)
        if left is None or right is None:
            return None
        if operator == "+":
            return left + right
        if operator == "-":
            return left - right
        if operator == "*":
            return left * right
        if operator == "/":
            return left / func.nullif(right, 0)
    return None


def compile_derived_sql(
    expression: Any,
    properties: dict[str, dict[str, Any]],
    shared_types: dict[str, dict[str, Any]],
    seen: frozenset[str] = frozenset(),
    link_refs: dict[str, Any] | None = None,
    object_type: str | None = None,
) -> ColumnElement[Any] | None:
    """Return a numeric SQL expression, or ``None`` when not compilable."""

    if not isinstance(expression, str) or not expression.strip():
        return None
    tokens = _tokenize(expression)
    if not tokens:
        return None
    parsed = _parse(tokens)
    if parsed is None:
        return None
    return _build(parsed, properties, shared_types, seen, link_refs, object_type)
