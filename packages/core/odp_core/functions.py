"""Sandboxed, deterministic named functions for ontology packs (R2-1).

A function is a versioned CEL expression with declared parameters. CEL has no
I/O, no recursion, and bounded evaluation, which is the intended sandbox for
FDE-authored business logic. Mutations must still flow through actions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .cel import CelError, cel_identifiers, evaluate_cel, from_cel
from .restricted_python import (
    RestrictedPythonError,
    compile_restricted,
    evaluate_restricted,
    source_version,
)

MAX_FUNCTION_EXPRESSION_CHARS = 2000
MAX_FUNCTION_IDENTIFIERS = 12


class FunctionError(ValueError):
    """Raised when a function definition or call is invalid."""


@dataclass(frozen=True, slots=True)
class FunctionContract:
    api_name: str
    display_name: str
    expression: str
    parameters: tuple[str, ...]
    version: int = 1
    language: str = "cel"
    description: str | None = None
    output: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiName": self.api_name,
            "displayName": self.display_name,
            "version": self.version,
            "language": self.language,
            "runtimeVersion": source_version(self.expression)
            if self.language == "python-restricted"
            else None,
            "description": self.description,
            "parameters": list(self.parameters),
            "expression": self.expression,
            "output": self.output,
        }


def functions_for(pack: dict[str, Any]) -> dict[str, FunctionContract]:
    """Read ``spec.functions`` from a versioned ontology pack."""

    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return {}
    items = spec.get("functions")
    if not isinstance(items, list):
        return {}
    result: dict[str, FunctionContract] = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
            continue
        parameters = tuple(
            parameter["name"]
            for parameter in item.get("parameters") or []
            if isinstance(parameter, dict) and isinstance(parameter.get("name"), str)
        )
        result[item["apiName"]] = FunctionContract(
            api_name=item["apiName"],
            display_name=str(item.get("displayName") or item["apiName"]),
            expression=str(item.get("expression") or ""),
            parameters=parameters,
            version=int(item.get("version") or 1),
            language=str(item.get("language") or "cel"),
            description=item.get("description") if isinstance(item.get("description"), str) else None,
            output=item.get("output") if isinstance(item.get("output"), dict) else None,
        )
    return result


def validate_function(contract: FunctionContract) -> list[str]:
    """Return semantic issues for a function definition."""

    issues: list[str] = []
    if contract.language not in {"cel", "python-restricted"}:
        issues.append(f"unsupported function language: {contract.language}")
        return issues
    if not contract.expression.strip():
        issues.append("expression must not be empty")
        return issues
    if len(contract.expression) > MAX_FUNCTION_EXPRESSION_CHARS:
        issues.append("expression exceeds the length limit")
        return issues
    if contract.language == "python-restricted":
        try:
            compile_restricted(contract.expression, contract.parameters)
        except RestrictedPythonError as exc:
            issues.append(exc.message)
        return issues
    try:
        identifiers = set(cel_identifiers(contract.expression))
    except CelError as exc:
        issues.append(exc.message)
        return issues
    if len(identifiers) > MAX_FUNCTION_IDENTIFIERS:
        issues.append("expression references too many identifiers")
    unknown = sorted(identifiers - set(contract.parameters))
    if unknown:
        issues.append("unknown identifiers: " + ", ".join(unknown))
    return issues


def call_function(contract: FunctionContract, inputs: dict[str, Any]) -> Any:
    """Evaluate a function against bound parameter values."""

    problems = validate_function(contract)
    if problems:
        raise FunctionError("; ".join(problems))
    missing = [name for name in contract.parameters if name not in inputs]
    if missing:
        raise FunctionError("missing inputs: " + ", ".join(missing))
    context = {name: inputs[name] for name in contract.parameters}
    if contract.language == "python-restricted":
        tree = compile_restricted(contract.expression, contract.parameters)
        try:
            return evaluate_restricted(tree, context)
        except RestrictedPythonError as exc:
            raise FunctionError(exc.message) from exc
    try:
        return from_cel(evaluate_cel(contract.expression, context))
    except CelError as exc:
        raise FunctionError(exc.message) from exc
