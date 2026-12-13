"""Unit tests for concept validation, RRF fusion and golden suite loading."""

from __future__ import annotations

import copy
import uuid
from pathlib import Path

import pytest

from odp_core.ontology import (
    ValidationStage,
    load_document,
    load_json_schema,
    validate_pack_semantics,
    validate_schema,
)
from odp_db.embedding_service import _rrf_scores
from odp_db.semantic_eval import SemanticEvalError, load_semantic_eval_suite

ROOT = Path(__file__).resolve().parents[1]
PACK_PATH = ROOT / "schema" / "examples" / "retail-supply-chain.pack.yaml"
PACK_SCHEMA = ROOT / "schema" / "odp-ontology-pack.schema.json"
SUITE_PATH = ROOT / "schema" / "examples" / "semantic-eval.discrete-manufacturing.yaml"


def _validate(pack: dict[str, object]) -> set[str]:
    result = validate_schema(
        load_json_schema(PACK_SCHEMA), pack, stage=ValidationStage.PACK_SCHEMA
    ).merge(validate_pack_semantics(pack))
    return {issue.code for issue in result.errors}


def _pack_with_concept() -> dict[str, object]:
    pack = copy.deepcopy(load_document(PACK_PATH))
    pack["spec"]["semanticConcepts"] = [  # type: ignore[index]
        {
            "apiName": "surfaceScratchConcept",
            "displayName": "表面划伤",
            "objectType": "Refund",
            "property": "reason",
            "terms": ["表面划伤", "刮擦", "scratch"],
        }
    ]
    return pack


def test_concept_pack_validates() -> None:
    assert _validate(_pack_with_concept()) == set()


def test_concept_semantic_errors() -> None:
    unknown_type = _pack_with_concept()
    unknown_type["spec"]["semanticConcepts"][0]["objectType"] = "NotAType"  # type: ignore[index]
    assert "SEMANTIC_CONCEPT_OBJECT_NOT_FOUND" in _validate(unknown_type)

    unknown_property = _pack_with_concept()
    unknown_property["spec"]["semanticConcepts"][0]["property"] = "missing"  # type: ignore[index]
    assert "SEMANTIC_CONCEPT_PROPERTY_NOT_FOUND" in _validate(unknown_property)

    empty_terms = _pack_with_concept()
    empty_terms["spec"]["semanticConcepts"][0]["terms"] = []  # type: ignore[index]
    assert "SEMANTIC_CONCEPT_TERMS_EMPTY" in _validate(empty_terms)

    duplicate = _pack_with_concept()
    duplicate["spec"]["semanticConcepts"].append(  # type: ignore[index]
        copy.deepcopy(duplicate["spec"]["semanticConcepts"][0])  # type: ignore[index]
    )
    assert "DUPLICATE_API_NAME" in _validate(duplicate)


def test_rrf_scores_are_normalized_and_fused() -> None:
    first, second, third = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    scores = _rrf_scores([first, second], [second, third])
    assert scores[second] == pytest.approx(((1 / 61) + (1 / 62)) / (2 / 61))
    assert scores[first] == pytest.approx((1 / 61) / (2 / 61))
    assert scores[third] == pytest.approx((1 / 62) / (2 / 61))
    assert _rrf_scores([], []) == {}


def test_golden_suite_loads_and_validates(tmp_path: Path) -> None:
    suite = load_semantic_eval_suite(SUITE_PATH)
    assert suite.name == "discrete-manufacturing-retrieval"
    assert len(suite.cases) >= 3
    assert all(case.expected_primary_keys for case in suite.cases)

    bad = tmp_path / "bad.yaml"
    bad.write_text("apiVersion: odp.eval/v1alpha1\nkind: SemanticEvalSuite\nmetadata: {}\ncases: []\n")
    with pytest.raises(SemanticEvalError):
        load_semantic_eval_suite(bad)
