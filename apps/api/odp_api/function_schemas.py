"""API schemas for sandboxed ontology functions (R2-1)."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class FunctionContractResponse(ApiModel):
    api_name: str
    display_name: str
    version: int
    description: str | None = None
    parameters: list[str]
    output: dict[str, Any] | None = None
    language: str = "cel"
    runtime_version: str | None = None


class FunctionListResponse(ApiModel):
    items: list[FunctionContractResponse]


class FunctionCallRequest(ApiModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class FunctionCallResponse(ApiModel):
    function: str
    version: int
    value: Any
    duration_ms: int


class FunctionAggregateRequest(ApiModel):
    object_type: str
    inputs: dict[str, str]
    reduce: str = "sum"
    limit: int = 50_000


class FunctionAggregateResponse(ApiModel):
    function: str
    version: int
    object_type: str
    reduce: str
    value: Any
    samples: int
