"""Schemas for ontology A/B evaluation (E4)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class OntologyEvalCaseResponse(ApiModel):
    id: str
    question: str
    expected_pages: list[str] = Field(default_factory=list)
    expected_concepts: list[str] = Field(default_factory=list)
    baseline: list[str] = Field(default_factory=list)
    grounded: list[str] = Field(default_factory=list)
    baseline_score: float = 0.0
    grounded_score: float = 0.0
    delta: float = 0.0
    status: str = "same"


class OntologyEvalRequest(ApiModel):
    cases: list[dict[str, Any]] = Field(default_factory=list)


class OntologyEvalResponse(ApiModel):
    project_id: str
    cases: list[OntologyEvalCaseResponse] = Field(default_factory=list)
    baseline_score: float = 0.0
    grounded_score: float = 0.0
    delta: float = 0.0
    improved: list[str] = Field(default_factory=list)
    regressed: list[str] = Field(default_factory=list)
    passed: bool = True
    note: str | None = None
