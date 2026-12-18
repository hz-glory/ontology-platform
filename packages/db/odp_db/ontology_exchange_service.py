"""Open-format ontology exchange: Ossie-compatible YAML and RDF/OWL Turtle.

Exports are deterministic reads of the published ontology. Imports never
modify the published ontology: they produce reviewed draft resources (knowledge
pages and semantic concepts) that must pass pack validation and the normal
draft->publish flow. The formats are documented subsets, not full RDF/OWL
reasoning engines.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, OntologyVersion, Project
from odp_db.ontology_service import OntologyService

FORMATS = ("ossie", "turtle")


class ExchangeError(ValueError):
    code = "ONTOLOGY_EXCHANGE_ERROR"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _spec(pack: dict[str, Any]) -> dict[str, Any]:
    value = pack.get("spec")
    return value if isinstance(value, dict) else {}


class OntologyExchangeService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _published(self, project_id: uuid.UUID) -> OntologyVersion:
        row = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == "published",
            )
        )
        if row is None:
            raise ExchangeError("no published ontology to export")
        return row

    def export(self, project_id: uuid.UUID, format: str) -> str:
        if format not in FORMATS:
            raise ExchangeError(f"format must be one of {', '.join(FORMATS)}")
        pack = self._published(project_id).schema_json
        return self._ossie(pack) if format == "ossie" else self._turtle(pack)

    def _ossie(self, pack: dict[str, Any]) -> str:
        spec = _spec(pack)
        concepts: list[dict[str, Any]] = []
        for item in spec.get("objectTypes") or []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            concepts.append(
                {
                    "name": item["apiName"],
                    "label": item.get("displayName") or item["apiName"],
                    "kind": "ObjectType",
                    "properties": [
                        prop.get("apiName")
                        for prop in (item.get("properties") or [])
                        if isinstance(prop, dict) and isinstance(prop.get("apiName"), str)
                    ],
                }
            )
        for item in (spec.get("semanticConcepts") or []) + (spec.get("knowledgePages") or []):
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            concepts.append(
                {
                    "name": item["apiName"],
                    "label": item.get("displayName") or item["apiName"],
                    "kind": "BusinessConcept",
                    "synonyms": list(item.get("terms") or item.get("synonyms") or []),
                    "body": item.get("body") or item.get("description") or "",
                }
            )
        mappings: list[dict[str, Any]] = [
            {
                "concept": item.get("apiName"),
                "target": f"spec.objectTypes.{item.get('apiName')}",
            }
            for item in (spec.get("objectTypes") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ]
        document = {
            "apiVersion": "ossie/v1alpha1",
            "kind": "Ontology",
            "metadata": {"name": (pack.get("metadata") or {}).get("name") or "odp-ontology"},
            "concepts": concepts,
            "mappings": mappings,
        }
        return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)

    @staticmethod
    def _triples(pack: dict[str, Any]) -> list[str]:
        lines = [
            "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
            "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
            "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
            "@prefix odp: <urn:odp:ontology:> .",
            "",
        ]
        spec = _spec(pack)
        for item in spec.get("objectTypes") or []:
            if not isinstance(item, dict) or not isinstance(item.get("apiName"), str):
                continue
            name = item["apiName"]
            lines.append(f"odp:{name} a owl:Class ; rdfs:label \"{item.get('displayName') or name}\" .")
            for prop in item.get("properties") or []:
                if isinstance(prop, dict) and isinstance(prop.get("apiName"), str):
                    lines.append(
                        f"odp:{name}.{prop['apiName']} a owl:DatatypeProperty ; "
                        f"rdfs:domain odp:{name} ."
                    )
        for link in spec.get("linkTypes") or []:
            if isinstance(link, dict) and all(isinstance(link.get(key), str) for key in ("apiName", "from", "to")):
                lines.append(
                    f"odp:{link['apiName']} a owl:ObjectProperty ; "
                    f"rdfs:domain odp:{link['from']} ; rdfs:range odp:{link['to']} ."
                )
        for concept in (spec.get("semanticConcepts") or []) + (spec.get("knowledgePages") or []):
            if not isinstance(concept, dict) or not isinstance(concept.get("apiName"), str):
                continue
            name = concept["apiName"]
            lines.append(f"odp:{name} a skos:Concept ; skos:prefLabel \"{concept.get('displayName') or name}\" .")
            for term in concept.get("terms") or concept.get("synonyms") or []:
                if isinstance(term, str):
                    escaped = term.replace('"', "'")
                    lines.append(f"odp:{name} skos:altLabel \"{escaped}\" .")
        return lines

    def _turtle(self, pack: dict[str, Any]) -> str:
        return "\n".join(self._triples(pack)) + "\n"

    def import_content(
        self,
        project_id: uuid.UUID,
        format: str,
        content: str,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        if format not in FORMATS:
            raise ExchangeError(f"format must be one of {', '.join(FORMATS)}")
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None:
            raise ExchangeError("project not found")
        pages, concepts = self._parse(format, content)
        if not pages and not concepts:
            raise ExchangeError("import content has no supported resources")
        published = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == "published",
            )
        )
        object_types = [
            item.get("apiName")
            for item in (_spec(published.schema_json).get("objectTypes") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ] if published else []
        default_object_type = object_types[0] if object_types else None
        if default_object_type:
            for concept in concepts:
                concept.setdefault("objectType", default_object_type)

        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == "draft",
            )
        )
        if draft is None:
            raise ExchangeError("no ontology draft to import into")
        pack = dict(draft.schema_json)
        spec = dict(_spec(pack))
        existing_pages = [item for item in (spec.get("knowledgePages") or []) if isinstance(item, dict)]
        existing_concepts = [
            item for item in (spec.get("semanticConcepts") or []) if isinstance(item, dict)
        ]
        existing_page_names = {item.get("apiName") for item in existing_pages}
        existing_concept_names = {item.get("apiName") for item in existing_concepts}
        added_pages = [page for page in pages if page["apiName"] not in existing_page_names]
        added_concepts = [
            concept for concept in concepts if concept["apiName"] not in existing_concept_names
        ]
        spec["knowledgePages"] = existing_pages + added_pages
        spec["semanticConcepts"] = existing_concepts + added_concepts
        pack["spec"] = spec
        validation = OntologyService(self.session).validate_pack(pack)
        if not validation.ok:
            raise ExchangeError(
                "imported resources would invalidate the pack: "
                + "; ".join(issue.message for issue in validation.errors[:3])
            )
        current = self.session.scalar(
            select(func.max(OntologyVersion.revision)).where(
                OntologyVersion.project_id == project_id
            )
        )
        draft.schema_json = pack
        draft.revision = int(current or 0) + 1
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="ontology.external_imported",
                resource_type="ontology",
                resource_id=str(draft.id),
                after={
                    "format": format,
                    "pages": [page["apiName"] for page in added_pages],
                    "concepts": [concept["apiName"] for concept in added_concepts],
                },
            )
        )
        self.session.commit()
        return {
            "format": format,
            "draftRevision": draft.revision,
            "addedPages": [page["apiName"] for page in added_pages],
            "addedConcepts": [concept["apiName"] for concept in added_concepts],
            "published": False,
        }

    @staticmethod
    def _parse(format: str, content: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if format == "ossie":
            document = yaml.safe_load(content)
            if not isinstance(document, dict):
                raise ExchangeError("Ossie content must be a mapping")
            pages: list[dict[str, Any]] = []
            concepts: list[dict[str, Any]] = []
            for item in document.get("concepts") or []:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    continue
                api_name = str(item["name"])
                if not re.fullmatch(r"[a-z][A-Za-z0-9]*", api_name):
                    continue
                if item.get("kind") == "BusinessConcept":
                    concepts.append(
                        {
                            "apiName": api_name,
                            "displayName": str(item.get("label") or api_name),
                            "description": str(item.get("body") or "")[:1000],
                            "terms": (
                                [str(term) for term in (item.get("synonyms") or [])][:50]
                                or [str(item.get("label") or api_name)]
                            ),
                        }
                    )
                else:
                    pages.append(
                        {
                            "apiName": api_name,
                            "displayName": str(item.get("label") or api_name),
                            "body": str(item.get("body") or "Imported definition")[:4000],
                            "synonyms": [str(term) for term in (item.get("synonyms") or [])][:50],
                            "source": "ossie-import",
                            "sourceRefs": [],
                            "status": "draft",
                        }
                    )
            return pages, concepts

        pages = []
        concepts = []
        pref_labels: dict[str, str] = {}
        alt_labels: dict[str, list[str]] = {}
        for line in content.splitlines():
            match = re.match(r'odp:([A-Za-z][A-Za-z0-9]*)\s+skos:prefLabel\s+"([^"]+)"', line)
            if match:
                pref_labels[match.group(1)] = match.group(2)
            match = re.match(r'odp:([A-Za-z][A-Za-z0-9]*)\s+skos:altLabel\s+"([^"]+)"', line)
            if match:
                alt_labels.setdefault(match.group(1), []).append(match.group(2))
        for name, label in pref_labels.items():
            concepts.append(
                {
                    "apiName": name,
                    "displayName": label,
                    "description": "Imported from RDF/OWL Turtle",
                    "terms": alt_labels.get(name, [])[:50] or [label],
                }
            )
        return pages, concepts
