"""Golden retrieval evaluation: pure-vector baseline vs hybrid/concept search.

The suite is FDE configuration (YAML): each case maps a natural-language
question to the object instances that should be retrieved. The harness runs
the same cases through each ranking mode and reports recall@k, hit rate and
MRR so quality changes are measurable without an external judge or model
training.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_db.embedding_service import SemanticSearchService

_SUITE_DIR = Path(__file__).resolve().parents[2].parent / "schema" / "examples"
DEFAULT_SUITE_NAME = "semantic-eval.discrete-manufacturing.yaml"
DEFAULT_SUITE_PATH = _SUITE_DIR / DEFAULT_SUITE_NAME


class SemanticEvalError(ValueError):
    """Raised when a golden retrieval suite is malformed."""


@dataclass(frozen=True, slots=True)
class SemanticEvalCase:
    id: str
    query: str
    object_type: str
    expected_primary_keys: tuple[str, ...]
    description: str = ""


@dataclass(frozen=True, slots=True)
class SemanticEvalSuite:
    name: str
    description: str
    cases: tuple[SemanticEvalCase, ...]


@dataclass(frozen=True, slots=True)
class SemanticEvalModeResult:
    mode: str
    recall_at_k: float
    hit_rate: float
    mrr: float
    cases: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "recallAtK": round(self.recall_at_k, 6),
            "hitRate": round(self.hit_rate, 6),
            "mrr": round(self.mrr, 6),
            "cases": list(self.cases),
        }


@dataclass(frozen=True, slots=True)
class SemanticEvalReport:
    suite: str
    limit: int
    modes: dict[str, SemanticEvalModeResult]
    recall_delta: float
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "limit": self.limit,
            "modes": {name: result.to_dict() for name, result in self.modes.items()},
            "recallDelta": round(self.recall_delta, 6),
            "passed": self.passed,
        }


def load_semantic_eval_suite(path: Path | str = DEFAULT_SUITE_PATH) -> SemanticEvalSuite:
    """Load and validate a golden retrieval suite from YAML."""

    source = Path(path)
    document = yaml.safe_load(source.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise SemanticEvalError(f"suite is not a mapping: {source}")
    metadata = document.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise SemanticEvalError(f"suite metadata is invalid: {source}")
    name = metadata.get("name")
    if not isinstance(name, str) or not name:
        raise SemanticEvalError(f"suite name is required: {source}")

    cases: list[SemanticEvalCase] = []
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise SemanticEvalError(f"suite has no cases: {source}")
    for index, raw in enumerate(raw_cases):
        if not isinstance(raw, dict):
            raise SemanticEvalError(f"case {index} is not a mapping: {source}")
        case_id = raw.get("id")
        query = raw.get("query")
        object_type = raw.get("objectType")
        expected = raw.get("expectedPrimaryKeys")
        if not isinstance(case_id, str) or not case_id:
            raise SemanticEvalError(f"case {index} needs an id: {source}")
        if not isinstance(query, str) or not query.strip():
            raise SemanticEvalError(f"case {case_id} needs a query: {source}")
        if not isinstance(object_type, str) or not object_type:
            raise SemanticEvalError(f"case {case_id} needs an objectType: {source}")
        if not isinstance(expected, list) or not [
            key for key in expected if isinstance(key, str) and key
        ]:
            raise SemanticEvalError(f"case {case_id} needs expectedPrimaryKeys: {source}")
        cases.append(
            SemanticEvalCase(
                id=case_id,
                query=query.strip(),
                object_type=object_type,
                expected_primary_keys=tuple(
                    key for key in expected if isinstance(key, str) and key
                ),
                description=str(raw.get("description") or ""),
            )
        )
    return SemanticEvalSuite(
        name=name,
        description=str(metadata.get("description") or ""),
        cases=tuple(cases),
    )


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def run_semantic_eval(
    session: Session,
    project_id: uuid.UUID,
    suite: SemanticEvalSuite,
    principal: Principal,
    *,
    limit: int = 5,
    modes: tuple[str, ...] = ("vector", "hybrid"),
) -> SemanticEvalReport:
    """Run every golden case through each mode and compare retrieval quality."""

    service = SemanticSearchService(session)
    results: dict[str, SemanticEvalModeResult] = {}
    for mode in modes:
        case_results: list[dict[str, Any]] = []
        recalls: list[float] = []
        reciprocal_ranks: list[float] = []
        hits: list[float] = []
        for case in suite.cases:
            search = service.search(
                project_id,
                case.object_type,
                case.query,
                principal,
                limit=limit,
                mode=mode,
            )
            keys = [hit.view.primary_key for hit in search.items]
            expected = set(case.expected_primary_keys)
            found = [key for key in keys if key in expected]
            recall = len(found) / len(expected) if expected else 0.0
            rank = next((index for index, key in enumerate(keys, 1) if key in expected), None)
            recalls.append(recall)
            reciprocal_ranks.append(1.0 / rank if rank else 0.0)
            hits.append(1.0 if found else 0.0)
            case_results.append(
                {
                    "id": case.id,
                    "query": case.query,
                    "objectType": case.object_type,
                    "expected": list(case.expected_primary_keys),
                    "retrieved": keys,
                    "recall": round(recall, 6),
                    "rank": rank,
                    "matchedConcepts": [item.api_name for item in search.matched_concepts],
                }
            )
        results[mode] = SemanticEvalModeResult(
            mode=mode,
            recall_at_k=_mean(recalls),
            hit_rate=_mean(hits),
            mrr=_mean(reciprocal_ranks),
            cases=tuple(case_results),
        )

    baseline = results.get("vector")
    candidate = results.get("hybrid")
    delta = (
        candidate.recall_at_k - baseline.recall_at_k
        if baseline is not None and candidate is not None
        else 0.0
    )
    return SemanticEvalReport(
        suite=suite.name,
        limit=limit,
        modes=results,
        recall_delta=delta,
        passed=delta >= 0,
    )
