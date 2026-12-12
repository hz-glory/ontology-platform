"""FDE-side ontology drafting from DDL / table schemas (stage D1).

The extractor is deterministic and offline-capable: it parses CREATE TABLE
statements or a structured table list into a valid ontology pack draft, then
lets the FDE diff and apply it. A model can refine display names, but no model
output is required for correctness and the pack is never published here.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from odp_core.auth import Principal, require_role
from odp_core.enums import BUILDER_ROLES
from odp_core.ids import uuid7
from odp_core.ontology import validate_pack_semantics
from odp_db.models import AuditEvent, Project
from odp_db.ontology_service import OntologyService, ProjectNotFound

_TYPE_MAP = {
    "varchar": "string",
    "character varying": "string",
    "text": "string",
    "char": "string",
    "uuid": "string",
    "int": "integer",
    "integer": "integer",
    "smallint": "integer",
    "bigint": "long",
    "numeric": "decimal",
    "decimal": "decimal",
    "double precision": "double",
    "real": "double",
    "float": "double",
    "boolean": "boolean",
    "bool": "boolean",
    "date": "date",
    "timestamp": "timestamp",
    "timestamptz": "timestamp",
    "json": "json",
    "jsonb": "json",
}

_CREATE_TABLE = re.compile(
    r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w\.\"]+)\s*\((.*?)\)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_ALTER_FK = re.compile(
    r"ALTER\s+TABLE\s+([\w\.\"]+).*?FOREIGN\s+KEY\s*\(\s*([\w]+)\s*\)\s*"
    r"REFERENCES\s+([\w\.\"]+)\s*\(\s*([\w]+)\s*\)",
    re.IGNORECASE | re.DOTALL,
)
_FK = re.compile(
    r"FOREIGN\s+KEY\s*\(\s*([\w]+)\s*\)\s*REFERENCES\s+([\w\.\"]+)\s*\(\s*([\w]+)\s*\)",
    re.IGNORECASE,
)
_COLUMN = re.compile(r"^\s*([\w\"]+)\s+([\w\s\(\),]+?)(.*)$", re.IGNORECASE)


def _clean_name(name: str) -> str:
    return name.strip().strip('"').split(".")[-1]


def _pascal(name: str) -> str:
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", name) if part]
    result = "".join(part[:1].upper() + part[1:] for part in parts)
    return result or "Object"


def _camel(name: str) -> str:
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", name) if part]
    if not parts:
        return "field"
    return parts[0].lower() + "".join(part[:1].upper() + part[1:] for part in parts[1:])


def _data_type(sql_type: str) -> dict[str, Any]:
    normalized = re.sub(r"\s+\d+(\s*,\s*\d+)?\s*$", "", sql_type.strip().lower())
    base = normalized.split("(")[0].strip()
    return {"type": _TYPE_MAP.get(base, "string")}


class OntologyAssistService:
    """Draft ontology structures from source schemas for FDE review."""

    def __init__(self, session: Any) -> None:
        self.session = session

    def suggest(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        ddl: str | None = None,
        tables: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        require_role(principal, BUILDER_ROLES)
        project = self.session.get(Project, project_id)
        if project is None:
            raise ProjectNotFound(project_id)

        parsed_tables = self._parse_tables(ddl, tables)
        if not parsed_tables:
            return {
                "spec": {},
                "suggestions": [],
                "warnings": ["no tables found in the provided schema"],
                "applicable": False,
            }
        spec = self._build_spec(parsed_tables)
        validation = validate_pack_semantics({"spec": spec})
        suggestions = self._suggestions(parsed_tables, spec)
        pack = {
            "apiVersion": "odp/v1alpha1",
            "kind": "OntologyPack",
            "metadata": {
                "name": "assisted-draft",
                "version": "0.1.0",
                "layer": "L1",
                "tenant": "*",
                "description": "FDE-reviewed ontology draft generated from source schemas.",
                "owners": [],
                "labels": {"source": "ontology-assist"},
            },
            "spec": spec,
        }
        return {
            "pack": pack,
            "spec": spec,
            "suggestions": suggestions,
            "warnings": [issue.to_dict() for issue in validation.issues],
            "applicable": validation.ok,
            "sourceTables": len(parsed_tables),
        }

    def apply(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        pack: dict[str, Any],
        expected_revision: int,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Write a reviewed suggested pack into the current draft (never publish)."""

        require_role(principal, BUILDER_ROLES)
        ontology = OntologyService(self.session)
        updated = ontology.put_draft(project_id, pack, expected_revision, principal)
        project = self.session.get(Project, project_id)
        if project is not None:
            self.session.add(
                AuditEvent(
                    id=uuid7(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    event_type="ontology.assist_applied",
                    resource_type="ontology_draft",
                    resource_id=str(updated.id),
                    event_metadata={
                        "revision": updated.revision,
                        "note": note,
                        "submittedBy": principal.subject,
                    },
                )
            )
            self.session.commit()
        return {
            "draftRevision": updated.revision,
            "version": updated.version,
            "appliedBy": principal.subject,
        }

    # ------------------------------------------------------------------
    # Parsing and drafting
    # ------------------------------------------------------------------
    def _parse_tables(
        self, ddl: str | None, tables: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if isinstance(ddl, str) and ddl.strip():
            for match in _CREATE_TABLE.finditer(ddl):
                body = match.group(2)
                columns: list[dict[str, Any]] = []
                foreign_keys: list[dict[str, str]] = []
                for fk in _FK.finditer(body):
                    foreign_keys.append(
                        {
                            "column": _camel(fk.group(1)),
                            "target": _clean_name(fk.group(2)),
                            "targetColumn": _camel(fk.group(3)),
                        }
                    )
                for line in body.splitlines():
                    text = line.strip().rstrip(",")
                    if not text or text.upper().startswith(("PRIMARY KEY", "FOREIGN KEY", "CONSTRAINT", "UNIQUE")):
                        continue
                    parsed = _COLUMN.match(text)
                    if parsed is None:
                        continue
                    name = parsed.group(1).strip('"')
                    sql_type = parsed.group(2).strip()
                    flags = parsed.group(3).upper()
                    columns.append(
                        {
                            "name": _camel(name),
                            "sqlType": sql_type,
                            "primaryKey": "PRIMARY KEY" in flags,
                            "required": "NOT NULL" in flags or "PRIMARY KEY" in flags,
                        }
                    )
                result.append(
                    {
                        "name": _clean_name(match.group(1)),
                        "columns": columns,
                        "foreignKeys": foreign_keys,
                    }
                )
        if isinstance(ddl, str):
            for fk in _ALTER_FK.finditer(ddl):
                table_name = _clean_name(fk.group(1))
                entry = next((table for table in result if table["name"] == table_name), None)
                if entry is None:
                    continue
                entry["foreignKeys"].append(
                    {
                        "column": _camel(fk.group(2)),
                        "target": _clean_name(fk.group(3)),
                        "targetColumn": _camel(fk.group(4)),
                    }
                )
        for item in tables or []:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            structured_columns: list[dict[str, Any]] = []
            for column in item.get("columns") or []:
                if isinstance(column, dict) and isinstance(column.get("name"), str):
                    structured_columns.append(
                        {
                            "name": _camel(column["name"]),
                            "sqlType": str(column.get("type") or "text"),
                            "primaryKey": bool(column.get("primaryKey")),
                            "required": bool(column.get("required") or column.get("primaryKey")),
                        }
                    )
            foreign_keys = []
            for fk in item.get("foreignKeys") or []:
                if isinstance(fk, dict) and fk.get("column") and fk.get("target"):
                    foreign_keys.append(
                        {
                            "column": _camel(str(fk["column"])),
                            "target": _clean_name(str(fk["target"])),
                            "targetColumn": _camel(str(fk.get("targetColumn") or "id")),
                        }
                    )
            result.append(
                {
                    "name": _clean_name(item["name"]),
                    "columns": structured_columns,
                    "foreignKeys": foreign_keys,
                }
            )
        return result

    def _build_spec(self, tables: list[dict[str, Any]]) -> dict[str, Any]:
        object_types: list[dict[str, Any]] = []
        link_types: list[dict[str, Any]] = []
        for table in tables:
            name = _pascal(table["name"])
            columns = table["columns"]
            primary = next(
                (column for column in columns if column.get("primaryKey")),
                columns[0] if columns else {"name": f"{table['name']}Id", "sqlType": "text"},
            )
            primary_key = primary["name"]
            title_candidates = [column for column in columns if "name" in column["name"].lower()]
            title_key = (
                title_candidates[0]["name"]
                if title_candidates
                else (columns[1]["name"] if len(columns) > 1 else primary_key)
            )
            properties = []
            for column in columns:
                properties.append(
                    {
                        "apiName": column["name"],
                        "displayName": column["name"].replace("_", " ").title(),
                        "dataType": _data_type(column["sqlType"]),
                        "required": bool(column.get("required")),
                    }
                )
            object_types.append(
                {
                    "apiName": name,
                    "displayName": name,
                    "pluralDisplayName": f"{name}s",
                    "status": "active",
                    "primaryKey": primary_key,
                    "titleKey": title_key,
                    "properties": properties,
                }
            )
            for fk in table.get("foreignKeys") or []:
                link_types.append(
                    {
                        "apiName": f"{name}{_pascal(fk['target'])}",
                        "displayName": f"{name} to {_pascal(fk['target'])}",
                        "status": "active",
                        "from": name,
                        "to": _pascal(fk["target"]),
                        "cardinality": "many_to_one",
                        "foreignKey": {
                            "fromProperty": fk["column"],
                            "toProperty": fk.get("targetColumn") or "id",
                        },
                    }
                )
        spec: dict[str, Any] = {"objectTypes": object_types}
        if link_types:
            spec["linkTypes"] = link_types
        return spec

    @staticmethod
    def _suggestions(
        tables: list[dict[str, Any]], spec: dict[str, Any]
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for table, object_type in zip(tables, spec["objectTypes"], strict=False):
            items.append(
                {
                    "kind": "objectType",
                    "apiName": object_type["apiName"],
                    "reason": f"derived from table {table['name']}",
                    "confidence": 0.95,
                }
            )
            for fk in table.get("foreignKeys") or []:
                items.append(
                    {
                        "kind": "linkType",
                        "apiName": f"{object_type['apiName']}{_pascal(fk['target'])}",
                        "reason": f"foreign key {fk['column']} → {fk['target']}.{fk.get('targetColumn')}",
                        "confidence": 0.9,
                    }
                )
        return items
