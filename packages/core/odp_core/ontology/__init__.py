"""Ontology pack loading, validation, diff, and typed results."""

from .diff import (
    ChangeType,
    FieldChange,
    OntologyDiff,
    ResourceCollection,
    ResourceDiff,
    diff_packs,
)
from .loader import load_document, load_json_schema, validate_schema
from .results import Severity, ValidationIssue, ValidationResult, ValidationStage
from .validator import validate_overlay_semantics, validate_pack_semantics

__all__ = [
    "ChangeType",
    "FieldChange",
    "OntologyDiff",
    "ResourceCollection",
    "ResourceDiff",
    "Severity",
    "ValidationIssue",
    "ValidationResult",
    "ValidationStage",
    "diff_packs",
    "load_document",
    "load_json_schema",
    "validate_overlay_semantics",
    "validate_pack_semantics",
    "validate_schema",
]
