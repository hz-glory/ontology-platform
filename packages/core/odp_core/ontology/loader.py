"""Load ontology packs and run JSON Schema structural validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from .results import Severity, ValidationIssue, ValidationResult, ValidationStage

SCHEMA_INVALID = "SCHEMA_INVALID"


def load_document(path: str | Path) -> Any:
    """Load a YAML or JSON document from disk."""

    source = Path(path)
    suffix = source.suffix.lower()
    with source.open(encoding="utf-8") as handle:
        if suffix in {".yaml", ".yml"}:
            return yaml.safe_load(handle)
        if suffix == ".json":
            return json.load(handle)
    raise ValueError(f"unsupported ontology document type: {source.suffix or '<none>'}")


def load_json_schema(path: str | Path) -> dict[str, Any]:
    """Load and sanity-check a JSON Schema document."""

    schema = load_document(path)
    if not isinstance(schema, dict):
        raise ValueError(f"JSON Schema must be an object: {path}")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise ValueError(f"invalid JSON Schema {path}: {exc.message}") from exc
    return schema


def validate_schema(
    schema: dict[str, Any],
    document: Any,
    *,
    stage: ValidationStage,
) -> ValidationResult:
    """Validate a document against a Draft 2020-12 JSON Schema."""

    validator = Draft202012Validator(schema)
    issues: list[ValidationIssue] = []
    for error in sorted(validator.iter_errors(document), key=lambda item: list(item.path)):
        path = ".".join(str(part) for part in error.path) or "<root>"
        issues.append(
            ValidationIssue(
                code=SCHEMA_INVALID,
                message=f"{path}: {error.message}",
                path=path,
                severity=Severity.ERROR,
                stage=stage,
            )
        )
    return ValidationResult(issues=tuple(issues))
