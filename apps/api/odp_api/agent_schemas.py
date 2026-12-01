"""Pydantic schemas for model configuration and the project agent."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from odp_api.schemas import ApiModel


class ModelConfigUpdateRequest(ApiModel):
    provider: Literal["mock", "openai"] | None = None
    model: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, max_length=500)
    secret_ref: str | None = Field(default=None, max_length=255)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)
    max_steps: int | None = Field(default=None, ge=1, le=12)
    max_output_tokens: int | None = Field(default=None, ge=1, le=8192)
    temperature: float | None = Field(default=None, ge=0, le=2)
    input_cost_per_million: float | None = Field(default=None, ge=0, le=10_000)
    output_cost_per_million: float | None = Field(default=None, ge=0, le=10_000)
    budget_usd: float | None = Field(default=None, ge=0, le=10_000)
    budget_window_days: int | None = Field(default=None, ge=1, le=365)
    degrade_model: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None


class ModelConfigResponse(ApiModel):
    id: uuid.UUID | None = None
    project_id: uuid.UUID
    provider: str
    model: str
    base_url: str | None = None
    secret_ref: str | None = None
    timeout_seconds: int
    max_steps: int
    max_output_tokens: int
    temperature: float
    input_cost_per_million: float
    output_cost_per_million: float
    budget_usd: float | None = None
    budget_window_days: int = 30
    degrade_model: str | None = None
    enabled: bool
    revision: int
    configured: bool
    secret_configured: bool
    updated_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ModelUsageItemResponse(ApiModel):
    provider: str
    model: str
    calls: int
    succeeded: int
    failed: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float
    avg_latency_ms: int


class ModelUsageResponse(ApiModel):
    days: int
    totals: dict[str, Any]
    models: list[ModelUsageItemResponse] = Field(default_factory=list)


class AgentEvalResultResponse(ApiModel):
    id: str
    passed: bool
    failures: list[str] = Field(default_factory=list)
    run_id: str | None = None
    status: str | None = None
    error_code: str | None = None
    tool_names: list[str] = Field(default_factory=list)
    citation_keys: list[str] = Field(default_factory=list)
    proposal_count: int = 0
    content: str = ""
    duration_ms: int = 0


class AgentEvalReportResponse(ApiModel):
    suite: str
    ok: bool
    total: int
    passed: int
    failed: int
    results: list[AgentEvalResultResponse] = Field(default_factory=list)


class AgentThreadCreateRequest(ApiModel):
    title: str | None = Field(default=None, max_length=255)


class AgentThreadResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    created_by: str | None = None
    created_at: datetime
    updated_at: datetime
    status: str = "active"
    archived_at: datetime | None = None


class AgentThreadListResponse(ApiModel):
    items: list[AgentThreadResponse]


class AgentMessageResponse(ApiModel):
    id: uuid.UUID
    role: str
    content: str | None = None
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class AgentRunResponse(ApiModel):
    id: uuid.UUID
    thread_id: uuid.UUID
    status: str
    provider: str
    model: str
    steps: int
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    proposals: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] | None = None
    created_at: datetime
    finished_at: datetime | None = None


class AgentThreadDetailResponse(ApiModel):
    thread: AgentThreadResponse
    messages: list[AgentMessageResponse]


class AgentMessageCreateRequest(ApiModel):
    content: str = Field(min_length=1, max_length=8000)


class AgentTurnResponse(ApiModel):
    thread: AgentThreadResponse
    run: AgentRunResponse
    user_message: AgentMessageResponse
    assistant_message: AgentMessageResponse
    citations: list[dict[str, Any]] = Field(default_factory=list)
    proposals: list[dict[str, Any]] = Field(default_factory=list)


class AgentThreadRenameRequest(ApiModel):
    title: str = Field(min_length=1, max_length=255)


class AgentThreadArchiveRequest(ApiModel):
    archive: bool = True


class AgentRunListResponse(ApiModel):
    items: list[AgentRunResponse]
