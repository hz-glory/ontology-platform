"""Tests for the restricted Python-subset function sandbox (D11)."""

from __future__ import annotations

import pytest

from odp_core.functions import FunctionContract, FunctionError, call_function, validate_function
from odp_core.restricted_python import (
    RestrictedPythonError,
    compile_restricted,
    evaluate_restricted,
    source_version,
)


@pytest.mark.parametrize(
    ("expression", "context", "expected"),
    [
        ("a + b * 2", {"a": 3, "b": 4}, 11),
        ("max(a, b) if a > b else min(a, b)", {"a": 9, "b": 2}, 9),
        ("upper(name) + '-' + str(count)", {"name": "def", "count": 2}, "DEF-2"),
        ("coalesce(missing, fallback)", {"missing": None, "fallback": "ok"}, "ok"),
        ("contains(tags, 'scratch')", {"tags": ["scratch", "fit"]}, True),
        ("values[1]", {"values": [10, 20]}, 20),
        ("clamp(value, 0, 100)", {"value": 150}, 100),
        ("round(amount, 2)", {"amount": 1.236}, 1.24),
    ],
)
def test_valid_subset_expressions(expression: str, context: dict, expected: object) -> None:
    tree = compile_restricted(expression, tuple(context))
    assert evaluate_restricted(tree, context) == expected


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('ls')",
        "open('/etc/passwd').read()",
        "obj.attr",
        "[x for x in items]",
        "lambda x: x",
        "f'{value}'",
        "x := 3",
        "eval('1+1')",
        "import os",
        "while True: pass",
        "{**data}",
        "a.b.c()",
    ],
)
def test_dangerous_constructs_are_rejected(expression: str) -> None:
    with pytest.raises(RestrictedPythonError):
        compile_restricted(expression, ("a", "b", "obj", "items", "value", "data"))


def test_budgets_and_source_version() -> None:
    with pytest.raises(RestrictedPythonError):
        compile_restricted("1" * 2_001, ())
    with pytest.raises(RestrictedPythonError):
        compile_restricted("+".join(["1"] * 250), ())
    assert source_version("a + b") == source_version("a + b")
    assert source_version("a + b") != source_version("a - b")


def test_function_contract_routes_restricted_language() -> None:
    contract = FunctionContract(
        api_name="riskScore",
        display_name="Risk score",
        expression="min(score * 2, 100)",
        parameters=("score",),
        language="python-restricted",
    )
    assert validate_function(contract) == []
    assert call_function(contract, {"score": 80}) == 100
    assert contract.to_dict()["language"] == "python-restricted"
    assert contract.to_dict()["runtimeVersion"] == source_version(contract.expression)

    unsafe = FunctionContract(
        api_name="bad",
        display_name="Bad",
        expression="__import__('os')",
        parameters=(),
        language="python-restricted",
    )
    assert validate_function(unsafe)
    with pytest.raises(FunctionError):
        call_function(unsafe, {})

    unknown = FunctionContract(
        api_name="unknown",
        display_name="Unknown",
        expression="1",
        parameters=(),
        language="shell",
    )
    assert validate_function(unknown)
