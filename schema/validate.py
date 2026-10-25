#!/usr/bin/env python3
"""Validate ODP ontology packs and overlays.

Usage:
    python validate.py
    python validate.py examples/retail-supply-chain.pack.yaml examples/acme-retail.overlay.yaml

Requires: pyyaml, jsonschema (see README.md).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent
PACK_SCHEMA = ROOT / "odp-ontology-pack.schema.json"
OVERLAY_SCHEMA = ROOT / "odp-ontology-overlay.schema.json"
DEFAULT_PACK = ROOT / "examples" / "retail-supply-chain.pack.yaml"
DEFAULT_OVERLAY = ROOT / "examples" / "acme-retail.overlay.yaml"


def load_json(path: Path) -> Any:
    with path.open() as f:
        return json.load(f)


def load_yaml(path: Path) -> Any:
    with path.open() as f:
        return yaml.safe_load(f)


def schema_errors(schema: dict[str, Any], doc: Any) -> list[str]:
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
    out = []
    for e in errors:
        path = ".".join(str(p) for p in e.path) or "<root>"
        out.append(f"{path}: {e.message}")
    return out


def duplicates(values: list[str]) -> list[str]:
    return [name for name, count in Counter(values).items() if count > 1]


def check_pack(pack: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    spec = pack.get("spec", {})
    objects = spec.get("objectTypes", [])
    links = spec.get("linkTypes", [])
    actions = spec.get("actionTypes", [])
    queries = spec.get("queryTypes", [])
    shared = spec.get("sharedPropertyTypes", [])
    interfaces = spec.get("interfaces", [])

    object_names = [o["apiName"] for o in objects]
    link_names = [l["apiName"] for l in links]
    action_names = [a["apiName"] for a in actions]
    shared_names = [s["apiName"] for s in shared]
    interface_names = [i["apiName"] for i in interfaces]

    for label, names in [
        ("objectTypes", object_names),
        ("linkTypes", link_names),
        ("actionTypes", action_names),
        ("sharedPropertyTypes", shared_names),
        ("interfaces", interface_names),
    ]:
        for name in duplicates(names):
            errors.append(f"{label}: duplicate apiName {name}")

    object_map = {o["apiName"]: o for o in objects}
    link_map = {l["apiName"]: l for l in links}
    action_map = {a["apiName"]: a for a in actions}

    def props_of(object_name: str) -> set[str]:
        return {p["apiName"] for p in object_map[object_name].get("properties", [])}

    def check_data_type(where: str, data_type: dict[str, Any]) -> None:
        kind = data_type.get("type")
        if kind in ("objectRef", "objectSet"):
            ref = data_type.get("objectType")
            if ref not in object_names:
                errors.append(f"{where}: objectType {ref!r} not found")
        if kind == "shared":
            ref = data_type.get("sharedPropertyType")
            if ref not in shared_names:
                errors.append(f"{where}: sharedPropertyType {ref!r} not found")
        if kind == "array" and "itemType" in data_type:
            check_data_type(f"{where}[]", data_type["itemType"])
        if kind == "struct":
            for field, field_type in (data_type.get("fields") or {}).items():
                check_data_type(f"{where}.{field}", field_type)

    for obj in objects:
        name = obj["apiName"]
        props = props_of(name)
        for prop in duplicates([p["apiName"] for p in obj.get("properties", [])]):
            errors.append(f"{name}: duplicate property {prop}")
        if obj.get("primaryKey") not in props:
            errors.append(f"{name}: primaryKey {obj.get('primaryKey')!r} not found")
        if obj.get("titleKey") not in props:
            errors.append(f"{name}: titleKey {obj.get('titleKey')!r} not found")
        for iface in obj.get("interfaces", []):
            if iface not in interface_names:
                errors.append(f"{name}: interface {iface!r} not found")
        for prop in obj.get("properties", []):
            check_data_type(f"{name}.{prop['apiName']}", prop.get("dataType", {}))
            form = (prop.get("projections") or {}).get("form")
            if form is False and prop.get("required") is True and "default" not in prop:
                errors.append(
                    f"{name}.{prop['apiName']}: required property hidden from forms needs a default"
                )
            if prop["apiName"] == obj.get("primaryKey") and form is False and "default" not in prop:
                errors.append(
                    f"{name}.{prop['apiName']}: hidden primary key needs a default"
                )

    for link in links:
        name = link["apiName"]
        if link.get("from") not in object_names:
            errors.append(f"{name}: from {link.get('from')!r} not found")
        if link.get("to") not in object_names:
            errors.append(f"{name}: to {link.get('to')!r} not found")
        if link.get("cardinality") == "many_to_many":
            join = link.get("join") or {}
            if not join:
                errors.append(f"{name}: many_to_many requires join")
            else:
                for side in ("from", "to"):
                    prop = join.get(f"{side}Property")
                    if prop not in props_of(link[side]):
                        errors.append(f"{name}: join.{side}Property {prop!r} not found on {link[side]}")
        else:
            fk = link.get("foreignKey") or {}
            if not fk:
                errors.append(f"{name}: non-many_to_many requires foreignKey")
            else:
                for side in ("from", "to"):
                    prop = fk.get(f"{side}Property")
                    if prop not in props_of(link[side]):
                        errors.append(f"{name}: foreignKey.{side}Property {prop!r} not found on {link[side]}")

    mcp_tools: list[str] = []
    for action in actions:
        name = action["apiName"]
        params = action.get("parameters", [])
        for param in duplicates([p["name"] for p in params]):
            errors.append(f"{name}: duplicate parameter {param}")
        for param in params:
            check_data_type(f"{name}.{param['name']}", param.get("dataType", {}))

        for rule in action.get("rules", []):
            if rule.get("type") in ("createObject", "modifyObject", "deleteObject"):
                ref = rule.get("objectType")
                if ref and ref not in object_names:
                    errors.append(f"{name}: rule objectType {ref!r} not found")
            if rule.get("type") in ("createLink", "deleteLink"):
                ref = rule.get("linkType")
                if ref not in link_names:
                    errors.append(f"{name}: rule linkType {ref!r} not found")

        execute = (action.get("permissions") or {}).get("execute") or {}
        if not any(execute.get(k) for k in ("roles", "groups", "users")):
            errors.append(f"{name}: permissions.execute must not be empty")

        if action.get("governance", {}).get("riskTier") in ("high", "critical"):
            if not action.get("governance"):
                errors.append(f"{name}: high/critical risk requires governance")
            if not (action.get("audit") or {}).get("enabled"):
                errors.append(f"{name}: high/critical risk requires audit.enabled")

        tool = (action.get("projections") or {}).get("mcp", {}).get("toolName")
        if tool:
            mcp_tools.append(tool)

    for query in queries:
        tool = (query.get("projections") or {}).get("mcp", {}).get("toolName")
        if tool:
            mcp_tools.append(tool)

    for tool in duplicates(mcp_tools):
        errors.append(f"MCP toolName: duplicate {tool!r}")

    # Basic unused checks are warnings, not errors.
    for iface in interfaces:
        for prop in iface.get("properties", []):
            check_data_type(f"interface {iface['apiName']}.{prop['apiName']}", prop.get("dataType", {}))

    return errors


def dig_path(root: Any, path: str | None) -> Any:
    if not path:
        return root
    current = root
    for key in path.split("."):
        if not isinstance(current, dict) or key not in current:
            return None
        current = current[key]
    return current


def check_overlay(pack: dict[str, Any], overlay: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    spec = pack.get("spec", {})
    kind_map = {
        "ObjectType": {o["apiName"]: o for o in spec.get("objectTypes", [])},
        "LinkType": {l["apiName"]: l for l in spec.get("linkTypes", [])},
        "ActionType": {a["apiName"]: a for a in spec.get("actionTypes", [])},
        "Interface": {i["apiName"]: i for i in spec.get("interfaces", [])},
        "SharedPropertyType": {s["apiName"]: s for s in spec.get("sharedPropertyTypes", [])},
        "QueryType": {q["apiName"]: q for q in spec.get("queryTypes", [])},
    }

    pack_name = pack.get("metadata", {}).get("name")
    for ref in overlay.get("metadata", {}).get("extends", []):
        if ref.get("pack") != pack_name:
            errors.append(f"overlay: extends {ref.get('pack')!r}, but pack is {pack_name!r}")

    for idx, patch in enumerate(overlay.get("spec", {}).get("patches", [])):
        target = patch.get("target", {})
        kind = target.get("kind")
        api_name = target.get("apiName")
        collection = kind_map.get(kind)
        if collection is None:
            errors.append(f"patch[{idx}]: unknown target kind {kind!r}")
            continue
        exists = api_name in collection
        op = patch.get("op")
        if op in ("replace", "remove") and not exists:
            errors.append(f"patch[{idx}]: {op} target {kind} {api_name!r} not found")
        if op == "add":
            if target.get("path") is None and exists:
                errors.append(f"patch[{idx}]: add new {kind} {api_name!r} already exists")
            if target.get("path") is not None and not exists:
                errors.append(f"patch[{idx}]: add path target {kind} {api_name!r} not found")
        if exists and target.get("path"):
            parent_path = ".".join(target["path"].split(".")[:-1])
            if dig_path(collection[api_name], parent_path) is None:
                errors.append(f"patch[{idx}]: path parent {parent_path!r} not found on {api_name}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", nargs="?", type=Path, default=DEFAULT_PACK)
    parser.add_argument("overlay", nargs="?", type=Path, default=DEFAULT_OVERLAY)
    args = parser.parse_args()

    pack_schema = load_json(PACK_SCHEMA)
    overlay_schema = load_json(OVERLAY_SCHEMA)
    pack = load_yaml(args.pack)
    overlay = load_yaml(args.overlay)

    errors: list[str] = []
    errors += [f"pack schema: {e}" for e in schema_errors(pack_schema, pack)]
    errors += [f"overlay schema: {e}" for e in schema_errors(overlay_schema, overlay)]
    errors += [f"pack: {e}" for e in check_pack(pack)]
    errors += [f"overlay: {e}" for e in check_overlay(pack, overlay)]

    if errors:
        print(f"FAILED: {len(errors)} issue(s)")
        for error in errors:
            print(f" - {error}")
        return 1

    spec = pack["spec"]
    print("OK")
    print(
        "  objects={} links={} actions={} queries={} shared={} interfaces={}".format(
            len(spec.get("objectTypes", [])),
            len(spec.get("linkTypes", [])),
            len(spec.get("actionTypes", [])),
            len(spec.get("queryTypes", [])),
            len(spec.get("sharedPropertyTypes", [])),
            len(spec.get("interfaces", [])),
        )
    )
    print(f"  pack={args.pack.name} overlay={args.overlay.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
