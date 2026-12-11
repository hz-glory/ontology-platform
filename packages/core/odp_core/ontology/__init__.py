"""Ontology pack loading, validation, diff, and typed results."""

from .assets import example_pack_path, pack_schema_path, schema_root
from .diff import (
    ChangeType,
    FieldChange,
    OntologyDiff,
    ResourceCollection,
    ResourceDiff,
    diff_packs,
)
from .formatting import format_display_values
from .global_branching import global_resource_map, plan_global_resources
from .loader import load_document, load_json_schema, validate_schema
from .markings import (
    CELL_CLASSIFICATION_KEY,
    CELL_MARKINGS_KEY,
    classification_allowed,
    mask_cell_data,
    masked_properties,
    object_allowed,
)
from .overlay import OverlayError, apply_overlay, plan_overlay
from .protected_resources import protected_changes, protected_resources_for
from .quality_gate import QualityViolation, enforced_rules, evaluate_write_quality
from .results import Severity, ValidationIssue, ValidationResult, ValidationStage
from .templates import (
    BUILTIN_TEMPLATE_FILES,
    RESOURCE_COLLECTIONS,
    TemplateInfo,
    TemplateNotFoundError,
    TemplateResourceRef,
    find_template_conflicts,
    find_template_overlap,
    get_template_info,
    list_templates,
    load_template_pack,
    merge_template_pack,
    template_warnings,
)
from .validator import validate_overlay_semantics, validate_pack_semantics
from .value_types import resolved_value_type_config, value_types_for

__all__ = [
    "BUILTIN_TEMPLATE_FILES",
    "ChangeType",
    "FieldChange",
    "OntologyDiff",
    "RESOURCE_COLLECTIONS",
    "ResourceCollection",
    "ResourceDiff",
    "Severity",
    "TemplateInfo",
    "TemplateNotFoundError",
    "TemplateResourceRef",
    "ValidationIssue",
    "ValidationResult",
    "ValidationStage",
    "diff_packs",
    "format_display_values",
    "QualityViolation",
    "evaluate_write_quality",
    "enforced_rules",
    "example_pack_path",
    "find_template_conflicts",
    "find_template_overlap",
    "get_template_info",
    "list_templates",
    "load_document",
    "load_json_schema",
    "load_template_pack",
    "merge_template_pack",
    "pack_schema_path",
    "schema_root",
    "template_warnings",
    "validate_overlay_semantics",
    "validate_pack_semantics",
    "validate_schema",
    "OverlayError",
    "apply_overlay",
    "plan_overlay",
    "resolved_value_type_config",
    "CELL_CLASSIFICATION_KEY",
    "CELL_MARKINGS_KEY",
    "global_resource_map",
    "plan_global_resources",
    "classification_allowed",
    "mask_cell_data",
    "masked_properties",
    "object_allowed",
    "protected_changes",
    "protected_resources_for",
    "value_types_for",
]
