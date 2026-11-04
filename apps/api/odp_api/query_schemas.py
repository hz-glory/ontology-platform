"""Pydantic models for Query Type contracts and execution results."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from odp_api.schemas import ApiModel


class QueryInputResponse(ApiModel):
    name: str
    display_name: str
    description: str | None = None
    required: bool
    multiple: bool
    data_type: dict[str, Any]
    json_schema: dict[str, Any] = Field(alias="schema")
    validation: dict[str, Any] | None = None


class QueryImplementationResponse(ApiModel):
    language: str
    ref: str | None = None


class QueryContractResponse(ApiModel):
    query_type: str
    display_name: str
    description: str | None = None
    version: int
    input_schema: dict[str, Any]
    inputs: list[QueryInputResponse]
    output: dict[str, Any]
    projections: dict[str, Any]
    implementation: QueryImplementationResponse
    sql_available: bool


class QueryListResponse(ApiModel):
    items: list[QueryContractResponse]


class QueryRunRequest(ApiModel):
    parameters: dict[str, Any] = Field(default_factory=dict)


class QueryRunResponse(ApiModel):
    query_type: str
    display_name: str
    version: int
    output: dict[str, Any]
    output_type: str | None = None
    result: Any = None
    row_count: int
    truncated: bool
    duration_ms: int
