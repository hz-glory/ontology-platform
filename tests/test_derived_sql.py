"""Unit tests for the safe arithmetic derived-property SQL compiler (R1-2a)."""

from __future__ import annotations

from odp_db.derived_sql import compile_derived_sql

PROPERTIES = {
    "days": {"dataType": {"type": "integer"}},
    "rate": {"dataType": {"type": "double"}},
    "label": {"dataType": {"type": "string"}},
    "chained": {"derived": {"language": "cel", "expression": "days / 7.0"}},
    "unsupported": {"derived": {"language": "cel", "expression": "size(label)"}},
}
SHARED = {}


def test_compiles_arithmetic_and_chained_derived() -> None:
    for expression in (
        "days / 7.0",
        "rate * 2 + 1",
        "-days + rate",
        "(days + 1) * rate / 2",
        "chained / 4.0",
    ):
        assert compile_derived_sql(expression, PROPERTIES, SHARED) is not None


def test_rejects_unsupported_expressions() -> None:
    for expression in (
        "size(label)",
        "unsupported + 1",
        "label + 1",
        "unknown / 2",
        "days / 0 == 1",
        "days; rate",
        "",
    ):
        assert compile_derived_sql(expression, PROPERTIES, SHARED) is None


def test_cycle_is_rejected() -> None:
    properties = {
        "a": {"derived": {"language": "cel", "expression": "b / 2"}},
        "b": {"derived": {"language": "cel", "expression": "a / 2"}},
    }
    assert compile_derived_sql("a + 1", properties, SHARED) is None
