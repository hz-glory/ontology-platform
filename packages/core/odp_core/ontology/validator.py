"""Semantic validation for ontology packs and overlays.

JSON Schema is the structural contract. These checks cover relationships,
references, naming, projections, and policy rules that JSON Schema cannot
express on its own.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, cast

from odp_core.cel import CelError, cel_identifiers
from odp_core.functions import FunctionContract, validate_function

from .protected_resources import PROTECTED_COLLECTIONS
from .query_sql import QuerySqlError, validate_query_sql
from .results import Severity, ValidationIssue, ValidationResult, ValidationStage


def _dict_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _names(items: list[dict[str, Any]], key: str) -> list[str]:
    names: list[str] = []
    for item in items:
        name = item.get(key)
        if isinstance(name, str):
            names.append(name)
    return names


def _api_names(items: list[dict[str, Any]]) -> list[str]:
    return _names(items, "apiName")


def _duplicates(values: list[str]) -> list[str]:
    return [name for name, count in Counter(values).items() if count > 1]


def _issue(
    stage: ValidationStage,
    code: str,
    message: str,
    *,
    path: str = "",
    suggestion: str | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        path=path,
        severity=Severity.ERROR,
        stage=stage,
        suggestion=suggestion,
    )


def _dig_path(root: Any, path: str | None) -> Any:
    if not path:
        return root
    current = root
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def _data_type_compatible(expected: Any, actual: Any) -> bool:
    """Whether an implementing property type satisfies an interface contract."""

    if expected == actual:
        return True
    # An enum is a constrained string, so it satisfies a string contract.
    return expected == "string" and actual == "enum"


def validate_pack_semantics(pack: Any) -> ValidationResult:
    """Run semantic checks over an ontology pack."""

    issues: list[ValidationIssue] = []
    stage = ValidationStage.PACK_SEMANTIC
    if not isinstance(pack, dict):
        return ValidationResult(
            issues=(_issue(stage, "PACK_NOT_OBJECT", "pack must be an object"),)
        )

    spec = pack.get("spec")
    if not isinstance(spec, dict):
        return ValidationResult()  # JSON Schema reports the missing/invalid spec.

    objects = _dict_items(spec.get("objectTypes"))
    links = _dict_items(spec.get("linkTypes"))
    actions = _dict_items(spec.get("actionTypes"))
    queries = _dict_items(spec.get("queryTypes"))
    shared = _dict_items(spec.get("sharedPropertyTypes"))
    interfaces = _dict_items(spec.get("interfaces"))
    interface_properties: dict[str, dict[str, dict[str, Any]]] = {}
    for interface_item in interfaces:
        interface_name = interface_item.get("apiName")
        if not isinstance(interface_name, str):
            continue
        interface_properties[interface_name] = {
            prop["apiName"]: prop
            for prop in _dict_items(interface_item.get("properties"))
            if isinstance(prop.get("apiName"), str)
        }
    value_types = _dict_items(spec.get("valueTypes"))
    type_groups = _dict_items(spec.get("typeGroups"))
    functions = _dict_items(spec.get("functions"))
    object_views = _dict_items(spec.get("objectViews"))
    automations = _dict_items(spec.get("automations"))
    object_policies = _dict_items(spec.get("objectPolicies"))
    quality_rules = _dict_items(spec.get("qualityRules"))
    entity_resolutions = _dict_items(spec.get("entityResolutions"))
    protected_resources = _dict_items(spec.get("protectedResources"))
    multi_source_views = _dict_items(spec.get("multiSourceViews"))
    explorer_charts = _dict_items(spec.get("explorerCharts"))
    explorer_comparisons = _dict_items(spec.get("explorerComparisons"))
    explorer_pivots = _dict_items(spec.get("explorerPivots"))
    knowledge_pages = _dict_items(spec.get("knowledgePages"))
    semantic_concepts = _dict_items(spec.get("semanticConcepts"))
    marking_propagations = _dict_items(spec.get("markingPropagations"))

    object_names = _api_names(objects)
    link_names = _api_names(links)
    shared_names = _api_names(shared)
    interface_names = _api_names(interfaces)
    value_type_names = _api_names(value_types)

    for label, names in [
        ("objectTypes", object_names),
        ("linkTypes", _api_names(links)),
        ("actionTypes", _api_names(actions)),
        ("sharedPropertyTypes", shared_names),
        ("interfaces", interface_names),
        ("valueTypes", value_type_names),
        ("typeGroups", _api_names(type_groups)),
        ("functions", _api_names(functions)),
        ("objectViews", _api_names(object_views)),
        ("automations", _api_names(automations)),
        ("objectPolicies", _api_names(object_policies)),
        ("qualityRules", _api_names(quality_rules)),
        ("entityResolutions", _api_names(entity_resolutions)),
        ("protectedResources", _api_names(protected_resources)),
        ("multiSourceViews", _api_names(multi_source_views)),
        ("explorerCharts", _api_names(explorer_charts)),
        ("explorerComparisons", _api_names(explorer_comparisons)),
        ("explorerPivots", _api_names(explorer_pivots)),
        ("knowledgePages", _api_names(knowledge_pages)),
        ("semanticConcepts", _api_names(semantic_concepts)),
        ("markingPropagations", _api_names(marking_propagations)),
    ]:
        for name in _duplicates(names):
            issues.append(
                _issue(
                    stage,
                    "DUPLICATE_API_NAME",
                    f"{label}: duplicate apiName {name}",
                    path=label,
                )
            )

    function_names = _api_names(functions)
    for function in functions:
        function_name = function.get("apiName")
        if not isinstance(function_name, str):
            continue
        parameters = _dict_items(function.get("parameters"))
        for duplicate in _duplicates(_names(parameters, "name")):
            issues.append(
                _issue(
                    stage,
                    "DUPLICATE_FUNCTION_PARAMETER",
                    f"function {function_name}: duplicate parameter {duplicate}",
                    path=f"functions.{function_name}.parameters",
                )
            )
        contract = FunctionContract(
            api_name=function_name,
            display_name=str(function.get("displayName") or function_name),
            expression=str(function.get("expression") or ""),
            parameters=tuple(
                parameter["name"]
                for parameter in parameters
                if isinstance(parameter.get("name"), str)
            ),
            version=int(function.get("version") or 1),
            language=str(function.get("language") or "cel"),
        )
        for problem in validate_function(contract):
            issues.append(
                _issue(
                    stage,
                    "FUNCTION_INVALID",
                    f"function {function_name}: {problem}",
                    path=f"functions.{function_name}.expression",
                )
            )

    action_names = _api_names(actions)
    object_map = {obj["apiName"]: obj for obj in objects if isinstance(obj.get("apiName"), str)}
    link_map = {item["apiName"]: item for item in links if isinstance(item.get("apiName"), str)}

    for page in knowledge_pages:
        page_name = page.get("apiName")
        if not isinstance(page_name, str):
            continue
        if page.get("status") == "certified" and not page.get("certifiedBy"):
            issues.append(
                _issue(
                    stage,
                    "KNOWLEDGE_PAGE_CERTIFIER_REQUIRED",
                    f"knowledgePage {page_name}: certified pages require certifiedBy",
                    path=f"knowledgePages.{page_name}",
                )
            )
    for concept in semantic_concepts:
        concept_name = concept.get("apiName")
        if not isinstance(concept_name, str):
            continue
        concept_path = f"semanticConcepts.{concept_name}"
        object_type = concept.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "SEMANTIC_CONCEPT_OBJECT_NOT_FOUND",
                    f"semanticConcept {concept_name}: object type {object_type!r} not found",
                    path=concept_path,
                )
            )
        else:
            property_name = concept.get("property")
            if property_name is not None and not any(
                item.get("apiName") == property_name
                for item in _dict_items(object_map[object_type].get("properties"))
            ):
                issues.append(
                    _issue(
                        stage,
                        "SEMANTIC_CONCEPT_PROPERTY_NOT_FOUND",
                        f"semanticConcept {concept_name}: property {property_name!r} "
                        f"not found on {object_type}",
                        path=concept_path,
                    )
                )
        terms = concept.get("terms")
        if not isinstance(terms, list) or not [
            term for term in terms if isinstance(term, str) and term.strip()
        ]:
            issues.append(
                _issue(
                    stage,
                    "SEMANTIC_CONCEPT_TERMS_EMPTY",
                    f"semanticConcept {concept_name}: at least one term is required",
                    path=concept_path,
                )
            )

    for rule in marking_propagations:
        rule_name = rule.get("apiName")
        if not isinstance(rule_name, str):
            continue
        rule_path = f"markingPropagations.{rule_name}"
        object_type = rule.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "MARKING_PROPAGATION_OBJECT_NOT_FOUND",
                    f"markingPropagation {rule_name}: object type {object_type!r} not found",
                    path=rule_path,
                )
            )
        rule_links = rule.get("links")
        if not isinstance(rule_links, list) or not rule_links:
            continue
        chain_current = object_type
        for index, link_name in enumerate(rule_links):
            rule_link = link_map.get(link_name) if isinstance(link_name, str) else None
            if rule_link is None:
                issues.append(
                    _issue(
                        stage,
                        "MARKING_PROPAGATION_LINK_NOT_FOUND",
                        f"markingPropagation {rule_name}: link type {link_name!r} not found",
                        path=rule_path,
                    )
                )
                break
            if rule_link.get("from") != chain_current:
                issues.append(
                    _issue(
                        stage,
                        "MARKING_PROPAGATION_CHAIN_BROKEN",
                        f"markingPropagation {rule_name}: link {link_name} does not start "
                        f"at {chain_current!r} (hop {index + 1})",
                        path=rule_path,
                    )
                )
                break
            chain_current = rule_link.get("to")
    value_type_map = {
        item["apiName"]: item
        for item in value_types
        if isinstance(item.get("apiName"), str)
    }
    for view in object_views:
        view_name = view.get("apiName")
        if not isinstance(view_name, str):
            continue
        object_type = view.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "OBJECT_VIEW_OBJECT_NOT_FOUND",
                    f"objectView {view_name}: object type {object_type!r} not found",
                    path="spec.objectViews",
                )
            )
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        target_properties = (
            {
                item["apiName"]
                for item in _dict_items(target.get("properties"))
                if isinstance(item.get("apiName"), str)
            }
            if target is not None
            else set()
        )
        for column in view.get("columns") or []:
            if isinstance(column, str) and column not in target_properties:
                issues.append(
                    _issue(
                        stage,
                        "OBJECT_VIEW_COLUMN_NOT_FOUND",
                        f"objectView {view_name}: column {column!r} not found on {object_type}",
                        path="spec.objectViews",
                    )
                )
        for action in view.get("actions") or []:
            if isinstance(action, str) and action not in action_names:
                issues.append(
                    _issue(
                        stage,
                        "OBJECT_VIEW_ACTION_NOT_FOUND",
                        f"objectView {view_name}: action {action!r} not found",
                        path="spec.objectViews",
                    )
                )
        for link_type in view.get("linkTypes") or []:
            if isinstance(link_type, str) and link_type not in link_names:
                issues.append(
                    _issue(
                        stage,
                        "OBJECT_VIEW_LINK_NOT_FOUND",
                        f"objectView {view_name}: link type {link_type!r} not found",
                        path="spec.objectViews",
                    )
                )

    for resolution in entity_resolutions:
        resolution_name = resolution.get("apiName")
        if not isinstance(resolution_name, str):
            continue
        object_type = resolution.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "ENTITY_RESOLUTION_OBJECT_NOT_FOUND",
                    f"entityResolution {resolution_name}: object type {object_type!r} not found",
                    path="spec.entityResolutions",
                )
            )
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        allowed = (
            {
                item["apiName"]
                for item in _dict_items(target.get("properties"))
                if isinstance(item.get("apiName"), str)
            }
            if target is not None
            else set()
        )
        keys = resolution.get("matchKeys") or []
        for key in keys:
            if isinstance(key, str) and key not in allowed:
                issues.append(
                    _issue(
                        stage,
                        "ENTITY_RESOLUTION_KEY_NOT_FOUND",
                        f"entityResolution {resolution_name}: match key {key!r} not found",
                        path="spec.entityResolutions",
                    )
                )
        source = resolution.get("sourceProperty")
        if isinstance(source, str) and source not in allowed:
            issues.append(
                _issue(
                    stage,
                    "ENTITY_RESOLUTION_SOURCE_NOT_FOUND",
                    f"entityResolution {resolution_name}: source property {source!r} not found",
                    path="spec.entityResolutions",
                )
            )
        if resolution.get("strategy") == "sourcePriority" and not isinstance(
            resolution.get("sourcePriority"), list
        ):
            issues.append(
                _issue(
                    stage,
                    "ENTITY_RESOLUTION_PRIORITY_REQUIRED",
                    f"entityResolution {resolution_name}: sourcePriority strategy requires sourcePriority",
                    path="spec.entityResolutions",
                )
            )
        if isinstance(resolution.get("sourcePriorityBonus"), (int, float)) and not isinstance(
            resolution.get("sourcePriority"), list
        ):
            issues.append(
                _issue(
                    stage,
                    "ENTITY_RESOLUTION_PRIORITY_REQUIRED",
                    f"entityResolution {resolution_name}: sourcePriorityBonus requires sourcePriority",
                    path="spec.entityResolutions",
                )
            )
        if resolution.get("autoMerge") is True and resolution.get("strategy") != "sourcePriority":
            issues.append(
                _issue(
                    stage,
                    "ENTITY_RESOLUTION_AUTO_MERGE_STRATEGY",
                    f"entityResolution {resolution_name}: autoMerge requires sourcePriority strategy",
                    path="spec.entityResolutions",
                )
            )
        for field_name in [
            *(resolution.get("confidenceFields") or []),
            *(resolution.get("goldenFields") or []),
            *(resolution.get("confidenceWeights") or {}).keys(),
        ]:
            if isinstance(field_name, str) and field_name not in allowed:
                issues.append(
                    _issue(
                        stage,
                        "ENTITY_RESOLUTION_FIELD_NOT_FOUND",
                        f"entityResolution {resolution_name}: field {field_name!r} not found",
                        path="spec.entityResolutions",
                    )
                )

    for protection in protected_resources:
        protection_name = protection.get("apiName")
        resources = protection.get("resources")
        if not isinstance(resources, dict):
            continue
        for collection in PROTECTED_COLLECTIONS:
            available_names = _api_names(_dict_items(spec.get(collection)))
            for declared in resources.get(collection) or []:
                if isinstance(declared, str) and declared not in available_names:
                    issues.append(
                        _issue(
                            stage,
                            "PROTECTED_RESOURCE_NOT_FOUND",
                            f"protectedResource {protection_name}: {collection} "
                            f"{declared!r} not found",
                            path=f"protectedResources.{protection_name}",
                        )
                    )

    for view in multi_source_views:
        view_name = view.get("apiName")
        if view.get("objectType") not in object_names:
            issues.append(
                _issue(
                    stage,
                    "MULTI_SOURCE_VIEW_OBJECT_NOT_FOUND",
                    f"multiSourceView {view_name}: object type {view.get('objectType')!r} not found",
                    path="spec.multiSourceViews",
                )
            )
        priorities: list[str] = []
        for source in _dict_items(view.get("sources")):
            source_type = source.get("objectType")
            if isinstance(source_type, str) and source_type not in object_names:
                issues.append(
                    _issue(
                        stage,
                        "MULTI_SOURCE_VIEW_SOURCE_NOT_FOUND",
                        f"multiSourceView {view_name}: source {source_type!r} not found",
                        path="spec.multiSourceViews",
                    )
                )
            if isinstance(source.get("priority"), int):
                priorities.append(str(source["priority"]))
        for priority in _duplicates(priorities):
            issues.append(
                _issue(
                    stage,
                    "MULTI_SOURCE_VIEW_PRIORITY_DUPLICATE",
                    f"multiSourceView {view_name}: duplicate priority {priority}",
                    path="spec.multiSourceViews",
                )
            )

    for chart in explorer_charts:
        chart_name = chart.get("apiName")
        object_type = chart.get("objectType")
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        available = (
            {item["apiName"] for item in _dict_items(target.get("properties")) if isinstance(item.get("apiName"), str)}
            if target is not None
            else set()
        )
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "EXPLORER_CHART_OBJECT_NOT_FOUND",
                    f"explorerChart {chart_name}: object type {object_type!r} not found",
                    path="spec.explorerCharts",
                )
            )
        group_by = chart.get("groupBy")
        if isinstance(group_by, str) and group_by not in available:
            issues.append(
                _issue(
                    stage,
                    "EXPLORER_CHART_FIELD_NOT_FOUND",
                    f"explorerChart {chart_name}: groupBy {group_by!r} not found",
                    path="spec.explorerCharts",
                )
            )
        metric = chart.get("metric")
        if isinstance(metric, dict):
            metric_property = metric.get("property")
            if metric.get("function") != "count" and (
                not isinstance(metric_property, str) or metric_property not in available
            ):
                issues.append(
                    _issue(
                        stage,
                        "EXPLORER_CHART_METRIC_INVALID",
                        f"explorerChart {chart_name}: metric property must be an object property",
                        path="spec.explorerCharts",
                    )
                )

    for comparison in explorer_comparisons:
        comparison_name = comparison.get("apiName")
        object_type = comparison.get("objectType")
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        available = (
            {item["apiName"] for item in _dict_items(target.get("properties")) if isinstance(item.get("apiName"), str)}
            if target is not None
            else set()
        )
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "EXPLORER_COMPARISON_OBJECT_NOT_FOUND",
                    f"explorerComparison {comparison_name}: object type {object_type!r} not found",
                    path="spec.explorerComparisons",
                )
            )
        for field in comparison.get("fields") or []:
            if isinstance(field, str) and field not in available:
                issues.append(
                    _issue(
                        stage,
                        "EXPLORER_COMPARISON_FIELD_NOT_FOUND",
                        f"explorerComparison {comparison_name}: field {field!r} not found",
                        path="spec.explorerComparisons",
                    )
                )

    for pivot in explorer_pivots:
        pivot_name = pivot.get("apiName")
        object_type = pivot.get("objectType")
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        available = (
            {item["apiName"] for item in _dict_items(target.get("properties")) if isinstance(item.get("apiName"), str)}
            if target is not None
            else set()
        )
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "EXPLORER_PIVOT_OBJECT_NOT_FOUND",
                    f"explorerPivot {pivot_name}: object type {object_type!r} not found",
                    path="spec.explorerPivots",
                )
            )
        for key in ("rows", "columns"):
            field = pivot.get(key)
            if isinstance(field, str) and field not in available:
                issues.append(
                    _issue(
                        stage,
                        "EXPLORER_PIVOT_FIELD_NOT_FOUND",
                        f"explorerPivot {pivot_name}: {key} {field!r} not found",
                        path="spec.explorerPivots",
                    )
                )
        metric = pivot.get("metric")
        if isinstance(metric, dict):
            metric_property = metric.get("property")
            if metric.get("function") != "count" and (
                not isinstance(metric_property, str) or metric_property not in available
            ):
                issues.append(
                    _issue(
                        stage,
                        "EXPLORER_PIVOT_METRIC_INVALID",
                        f"explorerPivot {pivot_name}: metric property must be an object property",
                        path="spec.explorerPivots",
                    )
                )

    for rule in quality_rules:
        rule_name = rule.get("apiName")
        if not isinstance(rule_name, str):
            continue
        object_type = rule.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "QUALITY_RULE_OBJECT_NOT_FOUND",
                    f"qualityRule {rule_name}: object type {object_type!r} not found",
                    path="spec.qualityRules",
                )
            )
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        allowed = (
            {
                item["apiName"]
                for item in _dict_items(target.get("properties"))
                if isinstance(item.get("apiName"), str)
            }
            if target is not None
            else set()
        )
        if isinstance(rule.get("property"), str) and rule["property"] not in allowed:
            issues.append(
                _issue(
                    stage,
                    "QUALITY_RULE_PROPERTY_NOT_FOUND",
                    f"qualityRule {rule_name}: property {rule['property']!r} not found",
                    path="spec.qualityRules",
                )
            )
        kind = rule.get("kind")
        if kind == "regex" and not isinstance(rule.get("value"), str):
            issues.append(
                _issue(
                    stage,
                    "QUALITY_RULE_VALUE_REQUIRED",
                    f"qualityRule {rule_name}: regex requires value",
                    path="spec.qualityRules",
                )
            )
        if kind == "range" and not (
            isinstance(rule.get("minimum"), (int, float))
            or isinstance(rule.get("maximum"), (int, float))
        ):
            issues.append(
                _issue(
                    stage,
                    "QUALITY_RULE_RANGE_REQUIRED",
                    f"qualityRule {rule_name}: range requires minimum or maximum",
                    path="spec.qualityRules",
                )
            )

    for policy in object_policies:
        policy_name = policy.get("apiName")
        if not isinstance(policy_name, str):
            continue
        object_type = policy.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "OBJECT_POLICY_OBJECT_NOT_FOUND",
                    f"objectPolicy {policy_name}: object type {object_type!r} not found",
                    path="spec.objectPolicies",
                )
            )
        condition = cast(dict[str, Any], policy.get("condition") or {})
        target = object_map.get(object_type) if isinstance(object_type, str) else None
        allowed = (
            {
                item["apiName"]
                for item in _dict_items(target.get("properties"))
                if isinstance(item.get("apiName"), str)
            }
            if target is not None
            else set()
        )
        if isinstance(condition.get("property"), str) and condition["property"] not in allowed:
            issues.append(
                _issue(
                    stage,
                    "OBJECT_POLICY_PROPERTY_NOT_FOUND",
                    f"objectPolicy {policy_name}: property {condition['property']!r} not found",
                    path="spec.objectPolicies",
                )
            )

    for automation in automations:
        automation_name = automation.get("apiName")
        if not isinstance(automation_name, str):
            continue
        object_type = automation.get("objectType")
        if object_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "AUTOMATION_OBJECT_NOT_FOUND",
                    f"automation {automation_name}: object type {object_type!r} not found",
                    path="spec.automations",
                )
            )
        def check_conditions(
            node: dict[str, Any],
            *,
            name: Any = automation_name,
            obj_type: Any = object_type,
        ) -> None:
            if node.get("kind") == "threshold":
                target = object_map.get(obj_type) if isinstance(obj_type, str) else None
                property_name = node.get("property")
                available_properties = (
                    {
                        item["apiName"]
                        for item in _dict_items(target.get("properties"))
                        if isinstance(item.get("apiName"), str)
                    }
                    if target is not None
                    else set()
                )
                if isinstance(property_name, str) and property_name not in available_properties:
                    issues.append(
                        _issue(
                            stage,
                            "AUTOMATION_PROPERTY_NOT_FOUND",
                            f"automation {name}: property {property_name!r} not found",
                            path="spec.automations",
                        )
                    )
            for nested in _dict_items(node.get("conditions")):
                check_conditions(nested, name=name, obj_type=obj_type)

        check_conditions(cast(dict[str, Any], automation.get("condition") or {}))

        def check_effects(items: Any, *, name: Any = automation_name) -> None:
            for effect in _dict_items(items):
                action = effect.get("action")
                if isinstance(action, str) and action not in action_names:
                    issues.append(
                        _issue(
                            stage,
                            "AUTOMATION_ACTION_NOT_FOUND",
                            f"automation {name}: action {action!r} not found",
                            path="spec.automations",
                        )
                    )
                function = effect.get("function")
                if isinstance(function, str) and function not in function_names:
                    issues.append(
                        _issue(
                            stage,
                            "AUTOMATION_FUNCTION_NOT_FOUND",
                            f"automation {name}: function {function!r} not found",
                            path="spec.automations",
                        )
                    )

        check_effects(automation.get("effects"))
        check_effects(automation.get("fallback"))

    for type_group in type_groups:
        group_name = type_group.get("apiName")
        if not isinstance(group_name, str):
            continue
        members = type_group.get("objectTypes")
        if not isinstance(members, list):
            continue
        for member in members:
            if isinstance(member, str) and member not in object_names:
                issues.append(
                    _issue(
                        stage,
                        "TYPE_GROUP_UNKNOWN_OBJECT",
                        f"typeGroup {group_name}: object type {member!r} not found",
                        path="spec.typeGroups",
                    )
                )

    for value_type in value_types:
        vt_name = value_type.get("apiName")
        if not isinstance(vt_name, str):
            continue
        minimum = value_type.get("minimum")
        maximum = value_type.get("maximum")
        if (
            isinstance(minimum, (int, float))
            and isinstance(maximum, (int, float))
            and minimum > maximum
        ):
            issues.append(
                _issue(
                    stage,
                    "VALUE_TYPE_RANGE_INVALID",
                    f"valueType {vt_name}: minimum is greater than maximum",
                    path=f"valueTypes.{vt_name}",
                )
            )
        precision = value_type.get("precision")
        scale = value_type.get("scale")
        if isinstance(precision, int) and isinstance(scale, int) and scale > precision:
            issues.append(
                _issue(
                    stage,
                    "VALUE_TYPE_PRECISION_INVALID",
                    f"valueType {vt_name}: scale is greater than precision",
                    path=f"valueTypes.{vt_name}",
                )
            )

    def props_of(object_name: str | None) -> set[str]:
        obj = object_map.get(object_name) if isinstance(object_name, str) else None
        if obj is None:
            return set()
        return {
            prop["apiName"]
            for prop in _dict_items(obj.get("properties"))
            if isinstance(prop.get("apiName"), str)
        }

    def check_data_type(where: str, data_type: Any) -> None:
        if not isinstance(data_type, dict):
            return
        kind = data_type.get("type")
        if kind in ("objectRef", "objectSet"):
            ref = data_type.get("objectType")
            if ref not in object_names:
                issues.append(
                    _issue(
                        stage,
                        "UNKNOWN_OBJECT_REF",
                        f"{where}: objectType {ref!r} not found",
                        path=where,
                    )
                )
        if kind == "shared":
            ref = data_type.get("sharedPropertyType")
            if ref not in shared_names:
                issues.append(
                    _issue(
                        stage,
                        "UNKNOWN_SHARED_PROPERTY",
                        f"{where}: sharedPropertyType {ref!r} not found",
                        path=where,
                    )
                )
        if kind == "array":
            check_data_type(f"{where}[]", data_type.get("itemType"))
        if kind == "struct":
            fields = data_type.get("fields")
            if isinstance(fields, dict):
                for field, field_type in fields.items():
                    check_data_type(f"{where}.{field}", field_type)

    for obj in objects:
        object_name = obj.get("apiName")
        if not isinstance(object_name, str):
            continue
        properties = _dict_items(obj.get("properties"))
        props = props_of(object_name)
        property_map = {
            prop["apiName"]: prop
            for prop in properties
            if isinstance(prop.get("apiName"), str)
        }

        for duplicate_property in _duplicates(_api_names(properties)):
            issues.append(
                _issue(
                    stage,
                    "DUPLICATE_PROPERTY",
                    f"{object_name}: duplicate property {duplicate_property}",
                    path=f"ObjectType.{object_name}.properties",
                )
            )

        primary_key = obj.get("primaryKey")
        if primary_key not in props:
            issues.append(
                _issue(
                    stage,
                    "PRIMARY_KEY_NOT_FOUND",
                    f"{object_name}: primaryKey {primary_key!r} not found",
                    path=f"ObjectType.{object_name}.primaryKey",
                    suggestion="Declare a property with the same apiName as primaryKey.",
                )
            )
        title_key = obj.get("titleKey")
        if title_key not in props:
            issues.append(
                _issue(
                    stage,
                    "TITLE_KEY_NOT_FOUND",
                    f"{object_name}: titleKey {title_key!r} not found",
                    path=f"ObjectType.{object_name}.titleKey",
                    suggestion="Declare a property with the same apiName as titleKey.",
                )
            )

        derived_names = {
            item["apiName"]
            for item in properties
            if isinstance(item.get("apiName"), str)
            and isinstance(item.get("derived"), dict)
        }
        available = set(props) - derived_names
        for property_def in properties:
            property_name = property_def.get("apiName")
            derived_config = property_def.get("derived")
            if not isinstance(property_name, str) or not isinstance(derived_config, dict):
                continue
            derived_path = (
                f"ObjectType.{object_name}.properties.{property_name}.derived"
            )
            where = f"{object_name}.{property_name}"
            aggregate = derived_config.get("aggregate")
            if isinstance(aggregate, dict):
                available.add("aggregate")
                link_name = aggregate.get("linkType")
                link = link_map.get(link_name) if isinstance(link_name, str) else None
                if link is None:
                    issues.append(
                        _issue(
                            stage,
                            "DERIVED_AGGREGATE_UNKNOWN_LINK",
                            f"{where}: aggregate link type {link_name!r} not found",
                            path=derived_path,
                        )
                    )
                else:
                    direction = aggregate.get("direction")
                    if direction not in {"outgoing", "incoming"}:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_AGGREGATE_DIRECTION_INVALID",
                                f"{where}: aggregate direction must be outgoing or incoming",
                                path=derived_path,
                            )
                        )
                    else:
                        target_name = link.get("to") if direction == "outgoing" else link.get("from")
                        target = object_map.get(target_name) if isinstance(target_name, str) else None
                        target_property = next(
                            (
                                item
                                for item in _dict_items(target.get("properties"))
                                if item.get("apiName") == aggregate.get("property")
                            ),
                            None,
                        ) if target is not None else None
                        if target_property is None:
                            issues.append(
                                _issue(
                                    stage,
                                    "DERIVED_AGGREGATE_UNKNOWN_PROPERTY",
                                    f"{where}: aggregate property {aggregate.get('property')!r} "
                                    f"not found on {target_name}",
                                    path=derived_path,
                                )
                            )
                        else:
                            target_type = target_property.get("dataType")
                            type_name = (
                                target_type.get("type") if isinstance(target_type, dict) else None
                            )
                            aggregate_function = aggregate.get("function")
                            if aggregate_function not in {"sum", "avg", "min", "max", "count"}:
                                issues.append(
                                    _issue(
                                        stage,
                                        "DERIVED_AGGREGATE_FUNCTION_INVALID",
                                        f"{where}: unsupported aggregate function {function!r}",
                                        path=derived_path,
                                    )
                                )
                            elif aggregate_function != "count" and type_name not in {
                                "integer", "long", "double", "decimal"
                            }:
                                issues.append(
                                    _issue(
                                        stage,
                                        "DERIVED_AGGREGATE_NON_NUMERIC",
                                        f"{where}: {function} requires a numeric source property",
                                        path=derived_path,
                                    )
                                )
            link_refs = derived_config.get("linkRefs")
            if isinstance(link_refs, dict):
                for alias, ref in link_refs.items():
                    if not isinstance(ref, dict) or not isinstance(alias, str):
                        continue
                    available.add(alias)
                    link = (
                        link_map.get(ref.get("linkType"))
                        if isinstance(ref.get("linkType"), str)
                        else None
                    )
                    if link is None:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_LINK_REF_UNKNOWN_LINK",
                                f"{where}: linkRef {alias} uses unknown link type",
                                path=derived_path,
                            )
                        )
                        continue
                    direction = ref.get("direction")
                    if direction not in {"outgoing", "incoming"}:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_LINK_REF_DIRECTION_INVALID",
                                f"{where}: linkRef {alias} direction must be outgoing or incoming",
                                path=derived_path,
                            )
                        )
                        continue
                    target_name = link.get("to") if direction == "outgoing" else link.get("from")
                    target = object_map.get(target_name) if isinstance(target_name, str) else None
                    target_property = next(
                        (
                            item
                            for item in _dict_items(target.get("properties"))
                            if item.get("apiName") == ref.get("property")
                        ),
                        None,
                    ) if target is not None else None
                    if target_property is None:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_LINK_REF_UNKNOWN_PROPERTY",
                                f"{where}: linkRef {alias} property not found on {target_name}",
                                path=derived_path,
                            )
                        )
            if property_name in {primary_key, title_key}:
                issues.append(
                    _issue(
                        stage,
                        "DERIVED_KEY_PROPERTY",
                        f"{where}: primaryKey/titleKey cannot be derived",
                        path=derived_path,
                    )
                )
            if (
                property_def.get("required") is True
                or "default" in property_def
                or property_def.get("unique") is True
            ):
                issues.append(
                    _issue(
                        stage,
                        "DERIVED_PROPERTY_WRITABLE",
                        f"{where}: derived properties must not declare "
                        "required, unique, or default",
                        path=derived_path,
                    )
                )
            data_type = property_def.get("dataType")
            type_name = data_type.get("type") if isinstance(data_type, dict) else None
            if type_name in {
                "struct",
                "objectRef",
                "objectSet",
                "attachment",
                "geopoint",
                "timeseries",
                "shared",
            }:
                issues.append(
                    _issue(
                        stage,
                        "DERIVED_TYPE_UNSUPPORTED",
                        f"{where}: derived properties do not support "
                        f"{type_name} output",
                        path=derived_path,
                    )
                )
            if derived_config.get("language") != "cel":
                issues.append(
                    _issue(
                        stage,
                        "DERIVED_LANGUAGE_UNSUPPORTED",
                        f"{where}: only cel derived properties are executable",
                        path=derived_path,
                    )
                )
            expression = derived_config.get("expression")
            if not isinstance(expression, str) or not expression.strip():
                if not isinstance(aggregate, dict):
                    issues.append(
                        _issue(
                            stage,
                            "DERIVED_EXPRESSION_INVALID",
                            f"{where}: derived expression must not be empty",
                            path=derived_path,
                        )
                    )
            else:
                try:
                    identifiers = set(cel_identifiers(expression))
                except CelError as exc:
                    issues.append(
                        _issue(
                            stage,
                            "DERIVED_EXPRESSION_INVALID",
                            f"{where}: {exc.message}",
                            path=derived_path,
                        )
                    )
                else:
                    if len(expression) > 500 or len(identifiers) > 10:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_EXPRESSION_TOO_COMPLEX",
                                f"{where}: derived expression exceeds 500 chars or 10 references",
                                path=derived_path,
                            )
                        )
                    missing = sorted(identifiers - available - derived_names)
                    ordered = sorted((identifiers & derived_names) - available)
                    if missing:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_UNKNOWN_PROPERTY",
                                f"{where}: expression references unknown properties: "
                                + ", ".join(missing),
                                path=derived_path,
                            )
                        )
                    if ordered:
                        issues.append(
                            _issue(
                                stage,
                                "DERIVED_REFERENCE_ORDER",
                                f"{where}: derived properties may only reference "
                                "base properties or earlier derived properties: "
                                + ", ".join(ordered),
                                path=derived_path,
                            )
                        )
            available.add(property_name)

        for iface in obj.get("interfaces") or []:
            if iface not in interface_names:
                issues.append(
                    _issue(
                        stage,
                        "UNKNOWN_INTERFACE",
                        f"{object_name}: interface {iface!r} not found",
                        path=f"ObjectType.{object_name}.interfaces",
                    )
                )
                continue
            for contract_name, contract_prop in interface_properties.get(iface, {}).items():
                actual = property_map.get(contract_name)
                where = f"ObjectType.{object_name}.properties.{contract_name}"
                if actual is None:
                    issues.append(
                        _issue(
                            stage,
                            "INTERFACE_PROPERTY_MISSING",
                            f"{object_name}: interface {iface!r} requires property {contract_name!r}",
                            path=where,
                            suggestion=f"Declare {contract_name!r} on {object_name} or remove the interface reference.",
                        )
                    )
                    continue
                expected_type = (contract_prop.get("dataType") or {}).get("type")
                actual_type = (actual.get("dataType") or {}).get("type")
                if expected_type is not None and not _data_type_compatible(
                    expected_type, actual_type
                ):
                    issues.append(
                        _issue(
                            stage,
                            "INTERFACE_PROPERTY_TYPE_MISMATCH",
                            f"{where}: interface {iface!r} expects dataType {expected_type!r}, found {actual_type!r}",
                            path=where,
                        )
                    )
                if contract_prop.get("required") is True and actual.get("required") is not True:
                    issues.append(
                        _issue(
                            stage,
                            "INTERFACE_PROPERTY_REQUIRED_MISMATCH",
                            f"{where}: interface {iface!r} requires a required property",
                            path=where,
                        )
                    )

        for property_def in properties:
            property_name = property_def.get("apiName")
            if not isinstance(property_name, str):
                continue
            where = f"{object_name}.{property_name}"
            check_data_type(where, property_def.get("dataType"))

            value_type_name = property_def.get("valueType")
            if isinstance(value_type_name, str):
                resolved_vt = value_type_map.get(value_type_name)
                if resolved_vt is None:
                    issues.append(
                        _issue(
                            stage,
                            "UNKNOWN_VALUE_TYPE",
                            f"{where}: value type {value_type_name!r} not found",
                            path=f"ObjectType.{object_name}.properties.{property_name}.valueType",
                            suggestion="Declare the value type under spec.valueTypes.",
                        )
                    )
                else:
                    data_type = property_def.get("dataType")
                    actual_type = data_type.get("type") if isinstance(data_type, dict) else None
                    base_type = resolved_vt.get("baseType")
                    if (
                        isinstance(base_type, str)
                        and isinstance(actual_type, str)
                        and actual_type not in {"shared"}
                        and actual_type != base_type
                    ):
                        issues.append(
                            _issue(
                                stage,
                                "VALUE_TYPE_BASE_MISMATCH",
                                f"{where}: value type {value_type_name!r} baseType {base_type!r} "
                                f"does not match dataType {actual_type!r}",
                                path=f"ObjectType.{object_name}.properties.{property_name}.valueType",
                            )
                        )

            if property_def.get("editOnly") is True:
                if isinstance(property_def.get("derived"), dict):
                    issues.append(
                        _issue(
                            stage,
                            "EDIT_ONLY_DERIVED_CONFLICT",
                            f"{where}: editOnly property cannot also be derived",
                            path=f"ObjectType.{object_name}.properties.{property_name}.editOnly",
                        )
                    )
                if property_def.get("required") is True and "default" not in property_def:
                    issues.append(
                        _issue(
                            stage,
                            "EDIT_ONLY_REQUIRED_WITHOUT_DEFAULT",
                            f"{where}: required editOnly property needs a default for creation",
                            path=f"ObjectType.{object_name}.properties.{property_name}.editOnly",
                        )
                    )

            projections = property_def.get("projections")
            form = projections.get("form") if isinstance(projections, dict) else None
            if (
                form is False
                and property_def.get("required") is True
                and "default" not in property_def
            ):
                issues.append(
                    _issue(
                        stage,
                        "HIDDEN_REQUIRED_WITHOUT_DEFAULT",
                        f"{where}: required property hidden from forms needs a default",
                        path=f"ObjectType.{object_name}.properties.{property_name}.projections.form",
                        suggestion="Add a default value or make the property visible in forms.",
                    )
                )
            if property_name == primary_key and form is False and "default" not in property_def:
                issues.append(
                    _issue(
                        stage,
                        "HIDDEN_PRIMARY_KEY_WITHOUT_DEFAULT",
                        f"{where}: hidden primary key needs a default",
                        path=f"ObjectType.{object_name}.properties.{property_name}.projections.form",
                        suggestion="Add a default value or show the primary key in forms.",
                    )
                )

    for link in links:
        link_name = link.get("apiName")
        if not isinstance(link_name, str):
            continue
        from_type = link.get("from")
        to_type = link.get("to")
        if from_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "LINK_ENDPOINT_NOT_FOUND",
                    f"{link_name}: from {from_type!r} not found",
                    path=f"LinkType.{link_name}.from",
                )
            )
        if to_type not in object_names:
            issues.append(
                _issue(
                    stage,
                    "LINK_ENDPOINT_NOT_FOUND",
                    f"{link_name}: to {to_type!r} not found",
                    path=f"LinkType.{link_name}.to",
                )
            )

        if link.get("cardinality") == "many_to_many":
            join = link.get("join")
            if not isinstance(join, dict) or not join:
                issues.append(
                    _issue(
                        stage,
                        "LINK_JOIN_REQUIRED",
                        f"{link_name}: many_to_many requires join",
                        path=f"LinkType.{link_name}.join",
                    )
                )
            else:
                for side in ("from", "to"):
                    join_property = join.get(f"{side}Property")
                    if join_property not in props_of(link.get(side)):
                        issues.append(
                            _issue(
                                stage,
                                "LINK_JOIN_PROPERTY_NOT_FOUND",
                                f"{link_name}: join.{side}Property {join_property!r} not found on {link.get(side)}",
                                path=f"LinkType.{link_name}.join.{side}Property",
                            )
                        )
        else:
            foreign_key = link.get("foreignKey")
            if not isinstance(foreign_key, dict) or not foreign_key:
                issues.append(
                    _issue(
                        stage,
                        "LINK_FOREIGN_KEY_REQUIRED",
                        f"{link_name}: non-many_to_many requires foreignKey",
                        path=f"LinkType.{link_name}.foreignKey",
                    )
                )
            else:
                for side in ("from", "to"):
                    foreign_key_property = foreign_key.get(f"{side}Property")
                    if foreign_key_property not in props_of(link.get(side)):
                        issues.append(
                            _issue(
                                stage,
                                "LINK_FOREIGN_KEY_NOT_FOUND",
                                f"{link_name}: foreignKey.{side}Property {foreign_key_property!r} not found on {link.get(side)}",
                                path=f"LinkType.{link_name}.foreignKey.{side}Property",
                            )
                        )

        link_properties = _dict_items(link.get("properties"))
        link_property_names = _api_names(link_properties)
        for duplicate in _duplicates(link_property_names):
            issues.append(
                _issue(
                    stage,
                    "DUPLICATE_LINK_PROPERTY",
                    f"{link_name}: duplicate link property {duplicate}",
                    path=f"LinkType.{link_name}.properties",
                )
            )
        for link_property in link_properties:
            property_name = link_property.get("apiName")
            if isinstance(property_name, str):
                check_data_type(
                    f"{link_name}.{property_name}", link_property.get("dataType")
                )

    mcp_tools: list[str] = []
    rest_paths: list[str] = []
    for action in actions:
        action_name = action.get("apiName")
        if not isinstance(action_name, str):
            continue
        parameters = _dict_items(action.get("parameters"))
        for duplicate_param in _duplicates(_names(parameters, "name")):
            issues.append(
                _issue(
                    stage,
                    "DUPLICATE_PARAMETER",
                    f"{action_name}: duplicate parameter {duplicate_param}",
                    path=f"ActionType.{action_name}.parameters",
                )
            )
        for parameter in parameters:
            parameter_name = parameter.get("name")
            if isinstance(parameter_name, str):
                check_data_type(f"{action_name}.{parameter_name}", parameter.get("dataType"))

        for rule in _dict_items(action.get("rules")):
            rule_type = rule.get("type")
            if rule_type in ("createObject", "modifyObject", "deleteObject"):
                ref = rule.get("objectType")
                if ref and ref not in object_names:
                    issues.append(
                        _issue(
                            stage,
                            "ACTION_RULE_OBJECT_NOT_FOUND",
                            f"{action_name}: rule objectType {ref!r} not found",
                            path=f"ActionType.{action_name}.rules",
                        )
                    )
            if rule_type in ("createLink", "deleteLink"):
                ref = rule.get("linkType")
                if ref not in link_names:
                    issues.append(
                        _issue(
                            stage,
                            "ACTION_RULE_LINK_NOT_FOUND",
                            f"{action_name}: rule linkType {ref!r} not found",
                            path=f"ActionType.{action_name}.rules",
                        )
                    )
            if rule_type == "function":
                function_ref = rule.get("function")
                if function_ref not in function_names:
                    issues.append(
                        _issue(
                            stage,
                            "ACTION_RULE_FUNCTION_NOT_FOUND",
                            f"{action_name}: rule function {function_ref!r} not found",
                            path=f"ActionType.{action_name}.rules",
                        )
                    )

        permissions = action.get("permissions")
        execute = permissions.get("execute") if isinstance(permissions, dict) else None
        if not isinstance(execute, dict) or not any(
            execute.get(key) for key in ("roles", "groups", "users")
        ):
            issues.append(
                _issue(
                    stage,
                    "ACTION_PERMISSION_EMPTY",
                    f"{action_name}: permissions.execute must not be empty",
                    path=f"ActionType.{action_name}.permissions.execute",
                    suggestion="Grant at least one role, group, or user.",
                )
            )

        governance = action.get("governance")
        risk_tier = governance.get("riskTier") if isinstance(governance, dict) else None
        if risk_tier in ("high", "critical"):
            audit = action.get("audit")
            if not isinstance(audit, dict) or not audit.get("enabled"):
                issues.append(
                    _issue(
                        stage,
                        "HIGH_RISK_AUDIT_REQUIRED",
                        f"{action_name}: high/critical risk requires audit.enabled",
                        path=f"ActionType.{action_name}.audit.enabled",
                    )
                )

        projections = action.get("projections")
        if isinstance(projections, dict):
            mcp = projections.get("mcp")
            if isinstance(mcp, dict) and isinstance(mcp.get("toolName"), str):
                mcp_tools.append(mcp["toolName"])
            rest = projections.get("rest")
            if isinstance(rest, dict) and isinstance(rest.get("path"), str):
                rest_paths.append(rest["path"])

    for query in queries:
        projections = query.get("projections")
        if not isinstance(projections, dict):
            continue
        mcp = projections.get("mcp")
        if isinstance(mcp, dict) and isinstance(mcp.get("toolName"), str):
            mcp_tools.append(mcp["toolName"])
        rest = projections.get("rest")
        if isinstance(rest, dict) and isinstance(rest.get("path"), str):
            rest_paths.append(rest["path"])

    for query in queries:
        implementation = query.get("implementation")
        if not isinstance(implementation, dict):
            continue
        sql = implementation.get("sql")
        if not isinstance(sql, str) or implementation.get("language") != "sql":
            continue
        input_names = {
            item["name"]
            for item in _dict_items(query.get("inputs"))
            if isinstance(item.get("name"), str)
        }
        try:
            validate_query_sql(sql, allowed_parameters=input_names)
        except QuerySqlError as exc:
            query_name = query.get("apiName")
            issues.append(
                _issue(
                    stage,
                    exc.code,
                    f"{query_name}: {exc.message}",
                    path=f"QueryType.{query_name}.implementation.sql",
                )
            )

    for tool in _duplicates(mcp_tools):
        issues.append(
            _issue(
                stage,
                "DUPLICATE_MCP_TOOL_NAME",
                f"MCP toolName: duplicate {tool!r}",
                path="spec.projections.mcp",
            )
        )
    for path in _duplicates(rest_paths):
        issues.append(
            _issue(
                stage,
                "DUPLICATE_REST_PATH",
                f"REST path: duplicate {path!r}",
                path="spec.projections.rest",
            )
        )

    for iface in interfaces:
        iface_name = iface.get("apiName")
        for interface_property in _dict_items(iface.get("properties")):
            interface_property_name = interface_property.get("apiName")
            if isinstance(iface_name, str) and isinstance(interface_property_name, str):
                check_data_type(
                    f"interface {iface_name}.{interface_property_name}",
                    interface_property.get("dataType"),
                )

    for shared_prop in shared:
        shared_name = shared_prop.get("apiName")
        if isinstance(shared_name, str):
            check_data_type(f"shared {shared_name}", shared_prop.get("dataType"))

    return ValidationResult(issues=tuple(issues))


def validate_overlay_semantics(pack: Any, overlay: Any) -> ValidationResult:
    """Run semantic checks over an overlay against its base pack."""

    issues: list[ValidationIssue] = []
    stage = ValidationStage.OVERLAY_SEMANTIC
    if not isinstance(overlay, dict):
        return ValidationResult(
            issues=(_issue(stage, "OVERLAY_NOT_OBJECT", "overlay must be an object"),)
        )
    if not isinstance(pack, dict):
        return ValidationResult()

    spec = pack.get("spec")
    if not isinstance(spec, dict):
        spec = {}

    kind_map = {
        "ObjectType": {
            item["apiName"]: item
            for item in _dict_items(spec.get("objectTypes"))
            if isinstance(item.get("apiName"), str)
        },
        "LinkType": {
            item["apiName"]: item
            for item in _dict_items(spec.get("linkTypes"))
            if isinstance(item.get("apiName"), str)
        },
        "ActionType": {
            item["apiName"]: item
            for item in _dict_items(spec.get("actionTypes"))
            if isinstance(item.get("apiName"), str)
        },
        "Interface": {
            item["apiName"]: item
            for item in _dict_items(spec.get("interfaces"))
            if isinstance(item.get("apiName"), str)
        },
        "SharedPropertyType": {
            item["apiName"]: item
            for item in _dict_items(spec.get("sharedPropertyTypes"))
            if isinstance(item.get("apiName"), str)
        },
        "QueryType": {
            item["apiName"]: item
            for item in _dict_items(spec.get("queryTypes"))
            if isinstance(item.get("apiName"), str)
        },
    }

    metadata = pack.get("metadata")
    pack_name = metadata.get("name") if isinstance(metadata, dict) else None
    overlay_metadata = overlay.get("metadata")
    extends = overlay_metadata.get("extends") if isinstance(overlay_metadata, dict) else []
    for ref in _dict_items(extends):
        if ref.get("pack") != pack_name:
            issues.append(
                _issue(
                    stage,
                    "OVERLAY_PACK_MISMATCH",
                    f"overlay: extends {ref.get('pack')!r}, but pack is {pack_name!r}",
                    path="metadata.extends",
                )
            )

    overlay_spec = overlay.get("spec")
    patches = _dict_items(overlay_spec.get("patches")) if isinstance(overlay_spec, dict) else []
    for idx, patch in enumerate(patches):
        target = patch.get("target")
        if not isinstance(target, dict):
            target = {}
        kind = target.get("kind")
        api_name = target.get("apiName")
        collection = kind_map.get(kind) if isinstance(kind, str) else None
        if collection is None:
            issues.append(
                _issue(
                    stage,
                    "OVERLAY_UNKNOWN_TARGET_KIND",
                    f"patch[{idx}]: unknown target kind {kind!r}",
                    path=f"spec.patches[{idx}].target.kind",
                )
            )
            continue
        exists = isinstance(api_name, str) and api_name in collection
        op = patch.get("op")
        if op in ("replace", "remove") and not exists:
            issues.append(
                _issue(
                    stage,
                    "OVERLAY_TARGET_NOT_FOUND",
                    f"patch[{idx}]: {op} target {kind} {api_name!r} not found",
                    path=f"spec.patches[{idx}].target",
                )
            )
        if op == "add":
            if target.get("path") is None and exists:
                issues.append(
                    _issue(
                        stage,
                        "OVERLAY_TARGET_EXISTS",
                        f"patch[{idx}]: add new {kind} {api_name!r} already exists",
                        path=f"spec.patches[{idx}].target",
                    )
                )
            if target.get("path") is not None and not exists:
                issues.append(
                    _issue(
                        stage,
                        "OVERLAY_TARGET_NOT_FOUND",
                        f"patch[{idx}]: add path target {kind} {api_name!r} not found",
                        path=f"spec.patches[{idx}].target",
                    )
                )
        if exists and target.get("path"):
            parent_path = ".".join(str(target["path"]).split(".")[:-1])
            if _dig_path(collection[api_name], parent_path) is None:
                issues.append(
                    _issue(
                        stage,
                        "OVERLAY_PATH_NOT_FOUND",
                        f"patch[{idx}]: path parent {parent_path!r} not found on {api_name}",
                        path=f"spec.patches[{idx}].target.path",
                    )
                )

    return ValidationResult(issues=tuple(issues))
