"""A deterministic, side-effect-free Python-subset expression interpreter.

This is not ``eval``/``exec`` of arbitrary Python. Sources are parsed into an
AST and only a small whitelist of nodes, operators and pure functions is
accepted; imports, attribute access, loops, lambdas, comprehensions,
assignments and I/O are rejected at publish time. Evaluation walks the AST
with a node budget, so it is bounded, deterministic and safe for FDE-authored
business expressions inside the ontology contract.
"""

from __future__ import annotations

import ast
import hashlib
import math
import operator
from collections.abc import Callable
from typing import Any

MAX_SOURCE_CHARS = 2_000
MAX_NODES = 200
MAX_DEPTH = 12

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: operator.not_,
}
_COMPARE_OPS: dict[type[ast.cmpop], Callable[[Any, Any], Any]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}

_ALLOWED_NODES = (
    ast.Expression,
    ast.BinOp,
    ast.BoolOp,
    ast.UnaryOp,
    ast.Compare,
    ast.IfExp,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Subscript,
    ast.Call,
    ast.keyword,
    ast.And,
    ast.Or,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.FloorDiv,
    ast.Mod,
    ast.USub,
    ast.UAdd,
    ast.Not,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
)


class RestrictedPythonError(ValueError):
    code = "RESTRICTED_PYTHON_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _value(data: Any) -> Any:
    if isinstance(data, ast.Constant):
        return data.value
    return None


def _call(name: str, args: list[Any]) -> Any:
    if name == "abs":
        return abs(args[0])
    if name == "min":
        return min(args)
    if name == "max":
        return max(args)
    if name == "round":
        return round(args[0], int(args[1]) if len(args) > 1 else 0)
    if name == "sum":
        return sum(args[0])
    if name == "len":
        return len(args[0])
    if name == "int":
        return int(args[0])
    if name == "float":
        return float(args[0])
    if name == "str":
        return str(args[0])
    if name == "bool":
        return bool(args[0])
    if name == "upper":
        return str(args[0]).upper()
    if name == "lower":
        return str(args[0]).lower()
    if name == "contains":
        return args[1] in args[0]
    if name == "coalesce":
        return next((item for item in args if item is not None), None)
    if name == "clamp":
        return min(max(args[0], args[1]), args[2])
    raise RestrictedPythonError(f"function not allowed: {name}")


FUNCTIONS = frozenset(
    {
        "abs",
        "min",
        "max",
        "round",
        "sum",
        "len",
        "int",
        "float",
        "str",
        "bool",
        "upper",
        "lower",
        "contains",
        "coalesce",
        "clamp",
    }
)


def source_version(source: str) -> str:
    """Stable version tag for a restricted expression."""

    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


def compile_restricted(source: str, parameters: tuple[str, ...]) -> ast.Expression:
    """Parse and validate a restricted expression; return its AST."""

    if not isinstance(source, str) or not source.strip():
        raise RestrictedPythonError("expression must not be empty")
    if len(source) > MAX_SOURCE_CHARS:
        raise RestrictedPythonError(f"expression exceeds {MAX_SOURCE_CHARS} characters")
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise RestrictedPythonError(f"invalid syntax: {exc.msg}") from exc

    call_names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    for index, node in enumerate(ast.walk(tree), 1):
        if index > MAX_NODES:
            raise RestrictedPythonError(f"expression exceeds {MAX_NODES} nodes")
        if not isinstance(node, _ALLOWED_NODES):
            raise RestrictedPythonError(f"expression element not allowed: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id not in parameters and node.id not in call_names:
            raise RestrictedPythonError(f"unknown identifier: {node.id}")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise RestrictedPythonError("only whitelisted pure function calls are allowed")
            if node.keywords:
                raise RestrictedPythonError("keyword arguments are not allowed")
        if isinstance(node, ast.Constant) and isinstance(node.value, (set, frozenset, bytes, complex)):
            raise RestrictedPythonError("this literal type is not allowed")
        if isinstance(node, ast.Dict) and any(key is None for key in node.keys):
            raise RestrictedPythonError("dict unpacking is not allowed")
        if isinstance(node, ast.Compare):
            for comparator in node.comparators:
                if not isinstance(comparator, (ast.Constant, ast.Name, ast.List, ast.Tuple, ast.Dict)):
                    raise RestrictedPythonError("unsupported comparison operand")
    _check_depth(tree, 0)
    return tree


def _check_depth(node: ast.AST, depth: int) -> None:
    if depth > MAX_DEPTH:
        raise RestrictedPythonError(f"expression nesting exceeds {MAX_DEPTH}")
    for child in ast.iter_child_nodes(node):
        _check_depth(child, depth + 1)


def evaluate_restricted(tree: ast.Expression, context: dict[str, Any]) -> Any:
    """Evaluate a compiled restricted expression against bound parameters."""

    steps = 0

    def eval_node(node: ast.AST) -> Any:
        nonlocal steps
        steps += 1
        if steps > MAX_NODES:
            raise RestrictedPythonError("evaluation budget exceeded")
        if isinstance(node, ast.Expression):
            assert node.body is not None
            return eval_node(node.body)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in context:
                raise RestrictedPythonError(f"unbound identifier: {node.id}")
            return context[node.id]
        if isinstance(node, ast.BinOp):
            binary_op = _BIN_OPS.get(type(node.op))
            if binary_op is None:
                raise RestrictedPythonError("operator not allowed")
            return binary_op(eval_node(node.left), eval_node(node.right))
        if isinstance(node, ast.UnaryOp):
            unary_op = _UNARY_OPS.get(type(node.op))
            if unary_op is None:
                raise RestrictedPythonError("operator not allowed")
            return unary_op(eval_node(node.operand))
        if isinstance(node, ast.BoolOp):
            values = [eval_node(item) for item in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.Compare):
            left = eval_node(node.left)
            for operation_node, comparator_node in zip(node.ops, node.comparators, strict=True):
                compare_op = _COMPARE_OPS.get(type(operation_node))
                if compare_op is None:
                    raise RestrictedPythonError("comparison not allowed")
                right = eval_node(comparator_node)
                if not compare_op(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return eval_node(node.body) if eval_node(node.test) else eval_node(node.orelse)
        if isinstance(node, (ast.List, ast.Tuple)):
            values = [eval_node(item) for item in node.elts]
            return values if isinstance(node, ast.List) else tuple(values)
        if isinstance(node, ast.Dict):
            return {
                eval_node(key): eval_node(value)
                for key, value in zip(node.keys, node.values, strict=True)
                if key is not None
            }
        if isinstance(node, ast.Subscript):
            target = eval_node(node.value)
            index = eval_node(node.slice)
            if not isinstance(target, (list, tuple, dict, str)):
                raise RestrictedPythonError("subscript target not allowed")
            try:
                return target[index]
            except (KeyError, IndexError, TypeError) as exc:
                raise RestrictedPythonError(f"invalid subscript: {exc}") from exc
        if isinstance(node, ast.Call):
            assert isinstance(node.func, ast.Name)
            return _call(node.func.id, [eval_node(arg) for arg in node.args])
        raise RestrictedPythonError(f"expression element not allowed: {type(node).__name__}")

    try:
        result = eval_node(tree)
    except RestrictedPythonError:
        raise
    except Exception as exc:  # arithmetic/type errors must not leak runtime details
        raise RestrictedPythonError(f"evaluation failed: {type(exc).__name__}") from exc
    if isinstance(result, float) and not math.isfinite(result):
        raise RestrictedPythonError("result is not finite")
    return result
