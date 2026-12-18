"""Schemas for open-format ontology import (E2)."""

from __future__ import annotations

from pydantic import Field

from odp_api.schemas import ApiModel


class OntologyImportRequest(ApiModel):
    format: str = Field(pattern="^(ossie|turtle)$")
    content: str = Field(min_length=1)


class OntologyImportResponse(ApiModel):
    format: str
    draft_revision: int
    added_pages: list[str] = Field(default_factory=list)
    added_concepts: list[str] = Field(default_factory=list)
    published: bool = False
