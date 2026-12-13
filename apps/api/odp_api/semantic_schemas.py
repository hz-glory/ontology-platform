"""Request/response schemas for semantic object search."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel, ObjectResponse


class SemanticStatsResponse(ApiModel):
    object_type: str
    provider: str
    model: str
    indexed: int
    total: int
    coverage: float


class SemanticReindexResponse(ApiModel):
    object_type: str
    provider: str
    model: str
    dimensions: int
    indexed: int
    total: int
    duration_ms: int


class SemanticSearchRequest(ApiModel):
    query: str = Field(min_length=1, max_length=512)
    limit: int = Field(default=10, ge=1, le=100)
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)
    mode: str = Field(default="vector", pattern="^(vector|hybrid|bm25)$")


class SemanticMatchedConceptResponse(ApiModel):
    api_name: str
    display_name: str
    object_type: str
    matched_terms: list[str]
    property: str | None = None


class SemanticHitResponse(ApiModel):
    score: float
    object: ObjectResponse
    signals: dict[str, float] = Field(default_factory=dict)


class SemanticSearchResponse(ApiModel):
    object_type: str
    provider: str
    model: str
    dimensions: int
    limit: int
    indexed: int
    total: int
    items: list[SemanticHitResponse]
    mode: str = "vector"
    matched_concepts: list[SemanticMatchedConceptResponse] = Field(default_factory=list)
