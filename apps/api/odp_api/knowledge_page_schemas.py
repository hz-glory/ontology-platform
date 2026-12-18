"""Schemas for governed knowledge pages (E1)."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel


class KnowledgePageResponse(ApiModel):
    api_name: str
    display_name: str
    body: str
    synonyms: list[str] = Field(default_factory=list)
    source: str | None = None
    source_refs: list[str] = Field(default_factory=list)
    status: str
    certified_by: str | None = None
    score: int | None = None


class KnowledgePageListResponse(ApiModel):
    items: list[KnowledgePageResponse]


class KnowledgeFeedbackRequest(ApiModel):
    useful: bool
    note: str | None = None


class KnowledgeFeedbackResponse(ApiModel):
    api_name: str
    feedback: dict[str, int]


class KnowledgePageCreateRequest(ApiModel):
    api_name: str = Field(min_length=1, max_length=160)
    display_name: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=4000)
    synonyms: list[str] = Field(default_factory=list)
    source: str | None = None
    source_refs: list[str] = Field(default_factory=list)
