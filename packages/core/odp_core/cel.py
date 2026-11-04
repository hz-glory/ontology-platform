"""CEL expression evaluation for action validation and submission criteria."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from functools import lru_cache
from typing import Any

import celpy
import celpy.celtypes as celtypes


class CelError(Exception):
    """A CEL expression could not be compiled or evaluated."""

    def __init__(self, expression: str, message: str) -> None:
        super().__init__(message)
        self.expression = expression
        self.message = message


_ENV = celpy.Environment()


@lru_cache(maxsize=1024)
def _compile(expression: str) -> Any:
    return _ENV.compile(expression)


@lru_cache(maxsize=1024)
def cel_identifiers(expression: str) -> frozenset[str]:
    """Return the variable identifiers referenced by a CEL expression.

    Member accesses such as ``order.total`` contribute only ``order``; built-in
    function names are separate AST nodes and are not included.
    """

    try:
        tree = _compile(expression)
    except Exception as exc:  # celpy/lark raise several parse exception types
        raise CelError(expression, str(exc)) from exc
    names: set[str] = set()
    for subtree in tree.iter_subtrees():
        if str(subtree.data) == "ident" and subtree.children:
            names.add(str(subtree.children[0]))
    return frozenset(names)


def to_cel(value: Any) -> Any:
    """Convert plain Python values into CEL activation values."""

    if isinstance(value, dict):
        return celtypes.MapType(
            {celtypes.StringType(str(key)): to_cel(item) for key, item in value.items()}
        )
    if isinstance(value, (list, tuple)):
        return celtypes.ListType([to_cel(item) for item in value])
    if isinstance(value, bool):
        return celtypes.BoolType(value)
    if isinstance(value, int):
        return celtypes.IntType(value)
    if isinstance(value, float):
        return celtypes.DoubleType(value)
    if isinstance(value, Decimal):
        return celtypes.DoubleType(float(value))
    if isinstance(value, str):
        return celtypes.StringType(value)
    if isinstance(value, dt.datetime):
        return celtypes.TimestampType(value)
    if isinstance(value, dt.date):
        return celtypes.StringType(value.isoformat())
    if isinstance(value, dt.time):
        return celtypes.StringType(value.isoformat())
    return value


def from_cel(value: Any) -> Any:
    """Convert a CEL result back into plain Python values."""

    if isinstance(value, celtypes.BoolType):
        return bool(value)
    if isinstance(value, celtypes.IntType):
        return int(value)
    if isinstance(value, celtypes.DoubleType):
        return float(value)
    if isinstance(value, celtypes.StringType):
        return str(value)
    if isinstance(value, celtypes.TimestampType):
        return value
    if isinstance(value, list):
        return [from_cel(item) for item in value]
    if isinstance(value, dict):
        return {str(key): from_cel(item) for key, item in value.items()}
    return value


def evaluate_cel(expression: str, context: dict[str, Any]) -> Any:
    """Compile and evaluate a CEL expression against a plain Python context."""

    try:
        program = _ENV.program(_compile(expression))
        return from_cel(program.evaluate(to_cel(context)))
    except CelError:
        raise
    except Exception as exc:  # celpy raises several internal exception types
        raise CelError(expression, str(exc)) from exc
