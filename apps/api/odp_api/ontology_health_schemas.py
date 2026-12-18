"""Schemas for ontology health reports (E3)."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel


class OntologyPageStatResponse(ApiModel):
    api_name: str
    display_name: str | None = None
    status: str
    citations: int
    useful: int
    not_useful: int


class OntologySuggestionResponse(ApiModel):
    kind: str
    target: str
    reason: str


class OntologyHealthResponse(ApiModel):
    project_id: str
    published_version: int
    summary: dict[str, int]
    pages: list[OntologyPageStatResponse] = Field(default_factory=list)
    suggestions: list[OntologySuggestionResponse] = Field(default_factory=list)
    note: str | None = None
