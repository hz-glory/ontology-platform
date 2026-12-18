"""Built-in ontology templates and template merge helpers."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from odp_core.enums import Role

from .assets import example_pack_path
from .loader import load_document
from .results import Severity, ValidationIssue, ValidationResult, ValidationStage

BUILTIN_TEMPLATE_FILES: dict[str, str] = {
    "discrete-manufacturing": "discrete-manufacturing.pack.yaml",
    "retail-supply-chain": "retail-supply-chain.pack.yaml",
}

RESOURCE_COLLECTIONS = (
    "knowledgePages",
    "markingPropagations",
    "semanticConcepts",
    "entityResolutions",
    "qualityRules",
    "objectPolicies",
    "automations",
    "objectViews",
    "functions",
    "typeGroups",
    "valueTypes",
    "sharedPropertyTypes",
    "interfaces",
    "objectTypes",
    "linkTypes",
    "actionTypes",
    "queryTypes",
)

SYSTEM_ROLES = frozenset(role.value for role in Role)


class TemplateNotFoundError(KeyError):
    """Raised when a built-in template name is unknown."""


@dataclass(frozen=True, slots=True)
class TemplateInfo:
    name: str
    version: str
    industry: str | None
    description: str | None
    object_count: int
    link_count: int
    action_count: int
    shared_property_count: int
    interface_count: int
    query_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "industry": self.industry,
            "description": self.description,
            "counts": {
                "objectTypes": self.object_count,
                "linkTypes": self.link_count,
                "actionTypes": self.action_count,
                "sharedPropertyTypes": self.shared_property_count,
                "interfaces": self.interface_count,
                "queryTypes": self.query_count,
            },
        }


@dataclass(frozen=True, slots=True)
class TemplateResourceRef:
    collection: str
    api_name: str

    def to_dict(self) -> dict[str, str]:
        return {"collection": self.collection, "apiName": self.api_name}


@lru_cache(maxsize=8)
def _load_template_document(name: str) -> dict[str, Any]:
    filename = BUILTIN_TEMPLATE_FILES.get(name)
    if filename is None:
        raise TemplateNotFoundError(name)
    document = load_document(example_pack_path(filename))
    if not isinstance(document, dict):
        raise ValueError(f"template {name!r} must be an object")
    return document


def load_template_pack(name: str) -> dict[str, Any]:
    """Load a built-in template as an independent pack object."""

    return copy.deepcopy(_load_template_document(name))


@lru_cache(maxsize=8)
def get_template_info(name: str) -> TemplateInfo:
    pack = _load_template_document(name)
    metadata = pack.get("metadata")
    metadata = metadata if isinstance(metadata, dict) else {}
    spec = _spec(pack)
    return TemplateInfo(
        name=name,
        version=str(metadata.get("version", "")),
        industry=metadata.get("industry") if isinstance(metadata.get("industry"), str) else None,
        description=(
            metadata.get("description") if isinstance(metadata.get("description"), str) else None
        ),
        object_count=len(_items(spec, "objectTypes")),
        link_count=len(_items(spec, "linkTypes")),
        action_count=len(_items(spec, "actionTypes")),
        shared_property_count=len(_items(spec, "sharedPropertyTypes")),
        interface_count=len(_items(spec, "interfaces")),
        query_count=len(_items(spec, "queryTypes")),
    )


def list_templates() -> list[TemplateInfo]:
    return [get_template_info(name) for name in sorted(BUILTIN_TEMPLATE_FILES)]


def find_template_overlap(
    existing_pack: dict[str, Any],
    template_pack: dict[str, Any],
) -> tuple[TemplateResourceRef, ...]:
    """Return template resources whose apiName already exists in the pack."""

    existing_spec = _spec(existing_pack)
    template_spec = _spec(template_pack)
    refs: list[TemplateResourceRef] = []
    for collection in RESOURCE_COLLECTIONS:
        existing_names = {
            item["apiName"]
            for item in _items(existing_spec, collection)
            if isinstance(item.get("apiName"), str)
        }
        for item in _items(template_spec, collection):
            api_name = item.get("apiName")
            if isinstance(api_name, str) and api_name in existing_names:
                refs.append(TemplateResourceRef(collection=collection, api_name=api_name))
    return tuple(refs)


def find_template_conflicts(
    existing_pack: dict[str, Any],
    template_pack: dict[str, Any],
) -> tuple[TemplateResourceRef, ...]:
    """Return same-name template resources whose content differs."""

    existing_spec = _spec(existing_pack)
    template_spec = _spec(template_pack)
    refs: list[TemplateResourceRef] = []
    for collection in RESOURCE_COLLECTIONS:
        existing_by_name = {
            item["apiName"]: item
            for item in _items(existing_spec, collection)
            if isinstance(item.get("apiName"), str)
        }
        for item in _items(template_spec, collection):
            api_name = item.get("apiName")
            if not isinstance(api_name, str):
                continue
            existing = existing_by_name.get(api_name)
            if existing is not None and existing != item:
                refs.append(TemplateResourceRef(collection=collection, api_name=api_name))
    return tuple(refs)


def merge_template_pack(
    existing_pack: dict[str, Any],
    template_pack: dict[str, Any],
) -> dict[str, Any]:
    """Add template resources that do not already exist.

    A same-name resource is never overwritten. Metadata and projections stay
    owned by the existing project pack.
    """

    merged = copy.deepcopy(existing_pack)
    merged_spec = merged.setdefault("spec", {})
    if not isinstance(merged_spec, dict):
        merged_spec = {}
        merged["spec"] = merged_spec
    template_spec = _spec(template_pack)

    for collection in RESOURCE_COLLECTIONS:
        template_items = _items(template_spec, collection)
        if not template_items:
            continue
        existing_items = _items(merged_spec, collection)
        existing_names = {
            item["apiName"] for item in existing_items if isinstance(item.get("apiName"), str)
        }
        additions = [
            copy.deepcopy(item)
            for item in template_items
            if isinstance(item.get("apiName"), str) and item["apiName"] not in existing_names
        ]
        if additions:
            merged_spec[collection] = [*existing_items, *additions]

    for key in ("projections", "defaults"):
        if key not in merged_spec and key in template_spec:
            merged_spec[key] = copy.deepcopy(template_spec[key])

    return merged


def template_warnings(pack: dict[str, Any]) -> ValidationResult:
    """Warn about tenant bindings and action targets a template needs resolved."""

    warnings: dict[tuple[str, str], ValidationIssue] = {}
    spec = _spec(pack)
    for action in _items(spec, "actionTypes"):
        action_name = action.get("apiName")
        if not isinstance(action_name, str):
            continue

        permissions = action.get("permissions")
        if isinstance(permissions, dict):
            for scope in ("execute", "read", "write"):
                principal_set = permissions.get(scope)
                if not isinstance(principal_set, dict):
                    continue
                _collect_binding_warnings(
                    warnings,
                    principal_set,
                    action_name=action_name,
                    path_prefix=f"ActionType.{action_name}.permissions.{scope}",
                )

        governance = action.get("governance")
        autonomy = governance.get("autonomy") if isinstance(governance, dict) else None
        approval = autonomy.get("approval") if isinstance(autonomy, dict) else None
        if isinstance(approval, dict):
            _collect_binding_warnings(
                warnings,
                approval,
                action_name=action_name,
                path_prefix=f"ActionType.{action_name}.governance.autonomy.approval",
            )
            stages = approval.get("stages")
            if isinstance(stages, list):
                for index, stage in enumerate(stages):
                    if not isinstance(stage, dict):
                        continue
                    _collect_binding_warnings(
                        warnings,
                        stage,
                        action_name=action_name,
                        path_prefix=(
                            f"ActionType.{action_name}.governance.autonomy.approval"
                            f".stages[{index}]"
                        ),
                    )

        object_refs = [
            parameter
            for parameter in _items(action, "parameters")
            if isinstance(parameter.get("dataType"), dict)
            and parameter["dataType"].get("type") == "objectRef"
        ]
        if len(object_refs) > 1:
            key = ("ACTION_TARGET_AMBIGUOUS", action_name)
            warnings.setdefault(
                key,
                ValidationIssue(
                    code="ACTION_TARGET_AMBIGUOUS",
                    message=(
                        f"{action_name}: multiple objectRef parameters; "
                        "the target object type cannot be derived"
                    ),
                    path=f"ActionType.{action_name}.parameters",
                    severity=Severity.WARNING,
                    stage=ValidationStage.PACK_SEMANTIC,
                    suggestion=(
                        "Keep one target objectRef, or add explicit target modeling "
                        "in a later milestone."
                    ),
                ),
            )

    return ValidationResult(issues=tuple(warnings.values()))


def _collect_binding_warnings(
    warnings: dict[tuple[str, str], ValidationIssue],
    principal_set: dict[str, Any],
    *,
    action_name: str,
    path_prefix: str,
) -> None:
    specs = (
        ("roles", "TEMPLATE_ROLE_UNBOUND", "role", "tenant role or group"),
        ("groups", "TEMPLATE_GROUP_UNBOUND", "group", "tenant group"),
        ("users", "TEMPLATE_USER_UNBOUND", "user", "real tenant member"),
    )
    for field, code, label, binding in specs:
        values = principal_set.get(field)
        if not isinstance(values, list):
            continue
        for value in values:
            if not isinstance(value, str):
                continue
            if field == "roles" and value in SYSTEM_ROLES:
                continue
            key = (code, value)
            warnings.setdefault(
                key,
                ValidationIssue(
                    code=code,
                    message=(
                        f"{action_name}: template {label} {value!r} must be bound "
                        f"to a {binding} before publish"
                    ),
                    path=f"{path_prefix}.{field}",
                    severity=Severity.WARNING,
                    stage=ValidationStage.PACK_SEMANTIC,
                    suggestion="Bind it in tenant settings or replace it before publishing.",
                ),
            )


def _spec(pack: dict[str, Any]) -> dict[str, Any]:
    spec = pack.get("spec")
    return spec if isinstance(spec, dict) else {}


def _items(parent: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = parent.get(key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]
