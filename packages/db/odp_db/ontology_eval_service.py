"""A/B evaluation of ontology-grounded retrieval vs schema-only retrieval (E4).

The same questions and the same project are evaluated twice: once using only
published object type/property names as context, once using governed knowledge
pages and semantic concepts. The report lists which questions improved,
regressed or stayed equal. This is a retrieval-grounding evaluation, not a
model-quality benchmark; model, data and question set stay constant by design.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.knowledge_page_service import KnowledgePageService
from odp_db.ontology_service import OntologyService

DEFAULT_SUITE = (
    Path(__file__).resolve().parents[2].parent / "schema" / "examples" / "ontology-eval.yaml"
)
_TERMS = re.compile(r"[A-Za-z0-9_]+")


class OntologyEvalError(ValueError):
    code = "ONTOLOGY_EVAL_ERROR"
    status_code = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True, slots=True)
class EvalCase:
    id: str
    question: str
    expected_pages: tuple[str, ...]
    expected_concepts: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "question": self.question,
            "expectedPages": list(self.expected_pages),
            "expectedConcepts": list(self.expected_concepts),
        }


def load_suite(path: Path | str = DEFAULT_SUITE) -> tuple[EvalCase, ...]:
    try:
        content = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise OntologyEvalError(f"cannot read suite: {path}") from exc
    document = yaml.safe_load(content)
    if not isinstance(document, dict) or not isinstance(document.get("cases"), list):
        raise OntologyEvalError("suite must contain a cases array")
    cases: list[EvalCase] = []
    for raw in document["cases"]:
        if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
            raise OntologyEvalError("each case requires an id")
        question = raw.get("question")
        if not isinstance(question, str) or not question.strip():
            raise OntologyEvalError(f"case {raw['id']} requires a question")
        pages = raw.get("expectedPages") or []
        concepts = raw.get("expectedConcepts") or []
        if not isinstance(pages, list) or not isinstance(concepts, list):
            raise OntologyEvalError(f"case {raw['id']} expects arrays")
        cases.append(
            EvalCase(
                id=str(raw["id"]),
                question=question.strip(),
                expected_pages=tuple(str(item) for item in pages),
                expected_concepts=tuple(str(item) for item in concepts),
            )
        )
    if not cases:
        raise OntologyEvalError("suite has no cases")
    return tuple(cases)


def terms(question: str) -> list[str]:
    return [term.lower() for term in _TERMS.findall(question) if len(term) > 1]


class OntologyEvalService:
    def __init__(self, session: Session) -> None:
        self.session = session

    @staticmethod
    def _schema_context(project_id: uuid.UUID, session: Session, principal: Principal) -> list[str]:
        ontology = OntologyService(session)
        types = ontology.list_object_types(project_id, principal)
        context: list[str] = []
        for item in types:
            config = item.config_json or {}
            context.append(str(item.api_name).lower())
            context.append(str(config.get("displayName") or item.api_name).lower())
            for prop in config.get("properties") or []:
                if isinstance(prop, dict) and isinstance(prop.get("apiName"), str):
                    context.append(str(prop["apiName"]).lower())
        return context

    @staticmethod
    def _hits(expected: tuple[str, ...], retrieved: list[str]) -> list[str]:
        wanted = {item.lower() for item in expected}
        return [item for item in retrieved if item.lower() in wanted]

    def run(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        cases: tuple[EvalCase, ...] | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        active_cases = cases or load_suite()
        schema_context = self._schema_context(project_id, self.session, principal)
        pages_service = KnowledgePageService(self.session)
        published = OntologyService(self.session)._require_published(project_id, principal)
        spec = published.schema_json.get("spec") or {}
        concepts = {
            str(item.get("apiName")): [str(term).lower() for term in (item.get("terms") or [])]
            for item in (spec.get("semanticConcepts") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        }

        results: list[dict[str, Any]] = []
        for case in active_cases:
            question_terms = terms(case.question)
            baseline_pages = [
                context
                for context in schema_context
                if any(term in context for term in question_terms)
            ][:limit]
            baseline_hits = self._hits(case.expected_pages + case.expected_concepts, baseline_pages)

            grounded_pages = [
                str(item["apiName"])
                for item in pages_service.search(project_id, case.question, principal, limit=limit)
            ]
            grounded_concepts = [
                name
                for name, synonyms in concepts.items()
                if any(term in synonyms or term in name.lower() for term in question_terms)
            ]
            grounded = list(dict.fromkeys(grounded_pages + grounded_concepts))[:limit]
            grounded_hits = self._hits(case.expected_pages + case.expected_concepts, grounded)

            expected_count = len(case.expected_pages) + len(case.expected_concepts)
            baseline_score = len(baseline_hits) / expected_count if expected_count else 0.0
            grounded_score = len(grounded_hits) / expected_count if expected_count else 0.0
            delta = round(grounded_score - baseline_score, 4)
            results.append(
                {
                    **case.to_dict(),
                    "baseline": baseline_pages,
                    "grounded": grounded,
                    "baselineScore": round(baseline_score, 4),
                    "groundedScore": round(grounded_score, 4),
                    "delta": delta,
                    "status": "improved" if delta > 0 else ("regressed" if delta < 0 else "same"),
                }
            )

        improved = [item["id"] for item in results if item["status"] == "improved"]
        regressed = [item["id"] for item in results if item["status"] == "regressed"]
        baseline_mean = sum(item["baselineScore"] for item in results) / len(results)
        grounded_mean = sum(item["groundedScore"] for item in results) / len(results)
        return {
            "projectId": str(project_id),
            "cases": results,
            "baselineScore": round(baseline_mean, 4),
            "groundedScore": round(grounded_mean, 4),
            "delta": round(grounded_mean - baseline_mean, 4),
            "improved": improved,
            "regressed": regressed,
            "passed": grounded_mean >= baseline_mean,
            "note": "固定问题/数据/模型口径；比较检索证据命中，非端到端答案准确率。",
        }
