"""Pydantic request and response models for the public API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """Base model using camelCase JSON keys and snake_case Python fields."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ValidationIssueResponse(ApiModel):
    code: str
    message: str
    path: str = ""
    severity: str
    stage: str
    suggestion: str | None = None


class ValidationResponse(ApiModel):
    ok: bool
    errors: list[ValidationIssueResponse]
    warnings: list[ValidationIssueResponse]


class VersionSummary(ApiModel):
    id: uuid.UUID
    version: int
    revision: int
    status: str
    change_summary: dict[str, Any] | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class VersionDetail(VersionSummary):
    pack: dict[str, Any] = Field(alias="schema")


class VersionListResponse(ApiModel):
    versions: list[VersionSummary]


class DiffSummary(ApiModel):
    added: int
    removed: int
    changed: int
    total: int


class DiffGroup(ApiModel):
    added: list[dict[str, Any]] = Field(default_factory=list)
    removed: list[dict[str, Any]] = Field(default_factory=list)
    changed: list[dict[str, Any]] = Field(default_factory=list)


class OntologyDiffResponse(ApiModel):
    summary: DiffSummary
    object_types: DiffGroup = Field(alias="objectTypes")
    link_types: DiffGroup = Field(alias="linkTypes")
    action_types: DiffGroup = Field(alias="actionTypes")
    shared_property_types: DiffGroup = Field(alias="sharedPropertyTypes")
    interfaces: DiffGroup
    query_types: DiffGroup = Field(alias="queryTypes")


class PublishResponse(ApiModel):
    published: VersionDetail
    draft: VersionDetail
    validation: ValidationResponse
    diff: OntologyDiffResponse


class TemplateResourceRefResponse(ApiModel):
    collection: str
    api_name: str


class TemplateCounts(ApiModel):
    object_types: int
    link_types: int
    action_types: int
    shared_property_types: int
    interfaces: int
    query_types: int


class TemplateSummary(ApiModel):
    name: str
    version: str
    industry: str | None = None
    description: str | None = None
    counts: TemplateCounts


class TemplateListResponse(ApiModel):
    templates: list[TemplateSummary]


class InstallTemplateRequest(ApiModel):
    template: str = Field(min_length=1, max_length=100)
    on_conflict: Literal["error", "skip"] = "error"
    replace_existing: bool = False


class TemplateInstallResponse(ApiModel):
    template: str
    draft: VersionDetail
    validation: ValidationResponse
    conflicts: list[TemplateResourceRefResponse] = Field(default_factory=list)
    skipped: list[TemplateResourceRefResponse] = Field(default_factory=list)
    replaced: bool
    changed: bool


class ImportOntologyRequest(ApiModel):
    content: str = Field(min_length=1)
    format: Literal["yaml", "json"] | None = None


class DevTenantResponse(ApiModel):
    id: uuid.UUID
    slug: str
    name: str
    timezone: str = "UTC"
    locale: str = "en"


class DevProjectResponse(ApiModel):
    id: uuid.UUID
    slug: str
    name: str


class DevContextResponse(ApiModel):
    mode: Literal["dev"] = "dev"
    tenant: DevTenantResponse
    project: DevProjectResponse


class ObjectTypeIndexResponse(ApiModel):
    api_name: str
    primary_key: str
    title_key: str
    config: dict[str, Any]


class ObjectTypeListResponse(ApiModel):
    object_types: list[ObjectTypeIndexResponse]


class LinkTypeIndexResponse(ApiModel):
    api_name: str
    from_type: str
    to_type: str
    cardinality: str
    config: dict[str, Any]


class LinkTypeListResponse(ApiModel):
    link_types: list[LinkTypeIndexResponse]


class ActionTypeIndexResponse(ApiModel):
    api_name: str
    target_object_type: str | None = None
    config: dict[str, Any]


class ActionTypeListResponse(ApiModel):
    action_types: list[ActionTypeIndexResponse]


class ActionTargetResponse(ApiModel):
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    revision: int


class ActionParameterResponse(ApiModel):
    name: str
    display_name: str
    description: str | None = None
    required: bool
    multiple: bool
    data_type: dict[str, Any]
    parameter_schema: dict[str, Any] = Field(alias="schema")
    validation: dict[str, Any] | None = None


class ActionContractResponse(ApiModel):
    action_type: str
    display_name: str
    description: str | None = None
    version: int
    target_parameter: str | None = None
    target_object_type: str | None = None
    parameter_schema: dict[str, Any]
    parameters: list[ActionParameterResponse]
    rules: list[dict[str, Any]]
    submission_criteria: list[dict[str, Any]]
    side_effects: list[dict[str, Any]]
    permissions: dict[str, Any]
    requires_approval: bool
    approval: dict[str, Any] | None = None
    risk_tier: str | None = None
    compensation: dict[str, Any] | None = None


class ActionTestRequest(ApiModel):
    parameters: dict[str, Any] = Field(default_factory=dict)


class SearchHitResponse(ApiModel):
    kind: str
    id: str
    title: str
    subtitle: str | None = None
    object_type: str | None = None
    primary_key: str | None = None
    api_name: str | None = None


class SearchResultResponse(ApiModel):
    query: str
    objects: list[SearchHitResponse] = Field(default_factory=list)
    object_types: list[SearchHitResponse] = Field(default_factory=list)
    action_types: list[SearchHitResponse] = Field(default_factory=list)
    link_types: list[SearchHitResponse] = Field(default_factory=list)
    total: int = 0


class ActionImpactResponse(ApiModel):
    objects: list[dict[str, Any]] = Field(default_factory=list)
    links: list[dict[str, Any]] = Field(default_factory=list)
    side_effects: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ActionPreviewResponse(ActionContractResponse):
    valid: bool = True
    target: ActionTargetResponse | None = None
    input: dict[str, Any]
    impact: ActionImpactResponse | None = None


class ActionExecuteRequest(ApiModel):
    parameters: dict[str, Any] = Field(default_factory=dict)


class ActionBatchRequest(ApiModel):
    """Execute one targeted action over many objects (PRD §2.2 P1)."""

    primary_keys: list[str] = Field(min_length=1, max_length=50)
    parameters: dict[str, Any] = Field(default_factory=dict)


class ActionCompensateRequest(ApiModel):
    parameters: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = Field(default=None, max_length=2048)


class ActionApprovalVoteResponse(ApiModel):
    voter_subject: str
    decision: str
    comment: str | None = None
    created_at: datetime
    stage_index: int = 0
    stage_name: str | None = None
    delegated_from: str | None = None


class ActionApprovalStageResponse(ApiModel):
    index: int
    name: str
    status: str
    required_roles: list[str] = Field(default_factory=list)
    required_groups: list[str] = Field(default_factory=list)
    required_users: list[str] = Field(default_factory=list)
    quorum: int
    approval_count: int
    timeout: str | None = None


class ActionApprovalResponse(ApiModel):
    id: uuid.UUID
    status: str
    required_roles: list[str]
    required_groups: list[str]
    required_users: list[str] = Field(default_factory=list)
    quorum: int
    approval_count: int
    timeout: str | None = None
    requested_by: str
    decided_at: datetime | None = None
    risk_tier: str | None = None
    current_stage: int = 0
    stage_count: int = 1
    stage_started_at: datetime | None = None
    stage_reminded_at: datetime | None = None
    stage_escalated_at: datetime | None = None
    stages: list[ActionApprovalStageResponse] = Field(default_factory=list)
    votes: list[ActionApprovalVoteResponse] = Field(default_factory=list)


class PublishProposalResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    draft_revision: int
    status: str
    submitted_by: str
    submitted_by_actor_type: str
    note: str | None = None
    decision_note: str | None = None
    decided_at: datetime | None = None
    published_version: int | None = None
    change_summary: dict[str, Any]
    created_at: datetime
    grant_id: uuid.UUID | None = None


class PublishProposalListResponse(ApiModel):
    items: list[PublishProposalResponse]


class SubmitPublishProposalRequest(ApiModel):
    note: str | None = Field(default=None, max_length=2048)


class DecidePublishProposalRequest(ApiModel):
    note: str | None = Field(default=None, max_length=2048)


class ActionCompensationEligibilityResponse(ApiModel):
    action: str | None = None
    window: str | None = None
    mode: str
    expired_at: datetime | None = None
    available: bool
    reason: str | None = None
    reason_required: bool


class ActionExecutionResponse(ApiModel):
    id: uuid.UUID
    action_type: str
    action_version: int
    status: str
    target: ActionTargetResponse | None = None
    parameters: dict[str, Any]
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    audit_event_ids: list[str]
    approval: ActionApprovalResponse | None = None
    requested_by: str
    created_at: datetime
    updated_at: datetime
    compensates_execution_id: uuid.UUID | None = None
    compensated_by_execution_id: uuid.UUID | None = None
    compensation_reason: str | None = None
    compensation: ActionCompensationEligibilityResponse | None = None
    reverts_execution_id: uuid.UUID | None = None
    reverted_by_execution_id: uuid.UUID | None = None


class ActionBatchFailureResponse(ApiModel):
    primary_key: str
    code: str
    message: str


class ActionBatchResponse(ApiModel):
    total: int
    succeeded: int
    failed: int
    executions: list[ActionExecutionResponse]
    failures: list[ActionBatchFailureResponse]


class ActionDecisionRequest(ApiModel):
    comment: str | None = Field(default=None, max_length=2048)


class ActionExecutionListResponse(ApiModel):
    items: list[ActionExecutionResponse]
    total: int
    limit: int
    offset: int


class ObjectCreateRequest(ApiModel):
    data: dict[str, Any] = Field(default_factory=dict)


class ObjectUpdateRequest(ApiModel):
    data: dict[str, Any] = Field(default_factory=dict)


class ObjectResponse(ApiModel):
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    data: dict[str, Any]
    revision: int
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    masked_fields: list[str] = Field(default_factory=list)
    display_values: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ObjectSummaryResponse(ApiModel):
    id: uuid.UUID
    object_type: str
    primary_key: str
    title: str
    revision: int


class ObjectListResponse(ApiModel):
    items: list[ObjectResponse]
    total: int
    limit: int
    offset: int


class ObjectAggregateFilterRequest(ApiModel):
    property: str
    operator: Literal["eq", "neq", "in", "contains", "gt", "gte", "lt", "lte"]
    value: str


class ObjectAggregateMetricRequest(ApiModel):
    function: Literal["count", "sum", "avg", "min", "max"]
    property: str | None = None
    alias: str | None = None


class ObjectAggregateRequest(ApiModel):
    filters: list[ObjectAggregateFilterRequest] = Field(default_factory=list)
    group_by: list[str] = Field(default_factory=list)
    metrics: list[ObjectAggregateMetricRequest] = Field(default_factory=list)
    limit: int = Field(default=100, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class ObjectAggregateMetricResponse(ApiModel):
    function: str
    property: str | None = None
    alias: str


class ObjectAggregateRowResponse(ApiModel):
    group: dict[str, Any]
    metrics: dict[str, Any]


class ObjectAggregateResponse(ApiModel):
    object_type: str
    total: int
    group_by: list[str]
    metrics: list[ObjectAggregateMetricResponse]
    rows: list[ObjectAggregateRowResponse]
    limit: int
    offset: int


class ObjectFacetRequest(ApiModel):
    query: str | None = Field(default=None, max_length=200)
    filters: list[ObjectAggregateFilterRequest] = Field(default_factory=list)
    facets: list[str] = Field(default_factory=list)
    limit: int = Field(default=10, ge=1, le=100)


class ObjectFacetValueResponse(ApiModel):
    value: str
    count: int
    lower: float | None = None
    upper: float | None = None
    upper_inclusive: bool = False


class ObjectFacetResponse(ApiModel):
    property: str
    kind: str = "scalar"
    values: list[ObjectFacetValueResponse]


class ObjectFacetResultResponse(ApiModel):
    object_type: str
    total: int
    facets: list[ObjectFacetResponse]
    limit: int


class KpiValueResponse(ApiModel):
    api_name: str
    display_name: str
    description: str
    value: float | None
    unit: str
    target: float | None
    direction: str
    formula: str
    object_types: list[str]
    numerator: float | None
    denominator: float | None
    sample_size: int
    available: bool
    reason: str | None
    status: str
    breakdown: dict[str, float] = Field(default_factory=dict)


class KpiListResponse(ApiModel):
    kpis: list[KpiValueResponse]


class ObjectLinkResponse(ApiModel):
    link_id: uuid.UUID
    link_type: str
    direction: Literal["outgoing", "incoming"]
    object: ObjectSummaryResponse
    data: dict[str, Any] = Field(default_factory=dict)


class ObjectLinkListResponse(ApiModel):
    links: list[ObjectLinkResponse]
    total: int
    limit: int
    offset: int


class ObjectLinkUpdateRequest(ApiModel):
    data: dict[str, Any]


class ObjectAuditEventResponse(ApiModel):
    id: uuid.UUID
    event_type: str
    actor_type: str
    actor_id: uuid.UUID | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    created_at: datetime


class ObjectAuditListResponse(ApiModel):
    events: list[ObjectAuditEventResponse]


class AuditFacetValueResponse(ApiModel):
    value: str
    count: int


class AuditFacetsResponse(ApiModel):
    event_types: list[AuditFacetValueResponse]
    actor_types: list[AuditFacetValueResponse]
    resource_types: list[AuditFacetValueResponse]


class AuditEventResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID | None = None
    actor_type: str
    actor_id: uuid.UUID | None = None
    event_type: str
    resource_type: str
    resource_id: str | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    grant_id: uuid.UUID | None = None
    ip: str | None = None
    user_agent: str | None = None
    created_at: datetime


class AuditEventListResponse(ApiModel):
    items: list[AuditEventResponse]
    total: int
    limit: int
    offset: int
    facets: AuditFacetsResponse


class NotificationResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID | None = None
    kind: str
    title: str
    body: str | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    link_path: str | None = None
    metadata: dict[str, Any] | None = None
    read_at: datetime | None = None
    created_at: datetime


class NotificationListResponse(ApiModel):
    items: list[NotificationResponse]
    total: int
    unread: int
    limit: int
    offset: int


class NotificationReadAllResponse(ApiModel):
    updated: int
    unread: int


class ImportPreviewIssue(ApiModel):
    code: str
    message: str
    column: str | None = None
    property: str | None = None


class ImportPreviewRowResponse(ApiModel):
    row_number: int
    line_number: int
    values: dict[str, Any]
    issues: list[ImportPreviewIssue]


class ImportPreviewResponse(ApiModel):
    columns: list[str]
    total_rows: int
    mapping: dict[str, str]
    suggested_mapping: dict[str, str]
    rows: list[ImportPreviewRowResponse]


class ImportErrorResponse(ApiModel):
    id: uuid.UUID
    row_number: int
    line_number: int | None = None
    column: str | None = None
    property: str | None = None
    code: str
    message: str
    raw_value: str | None = None
    created_at: datetime


class ImportJobResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    object_type: str
    status: str
    mode: str
    filename: str
    file_size: int
    row_count: int
    mapping: dict[str, str]
    options: dict[str, Any]
    stats: dict[str, Any]
    error: str | None = None
    requested_by: str | None = None
    cancel_requested_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    expires_at: datetime
    file_purged_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    errors: list[ImportErrorResponse] = Field(default_factory=list)
    error_count: int = 0


class ImportJobListResponse(ApiModel):
    items: list[ImportJobResponse]
    total: int
    limit: int
    offset: int


class ObjectSetFilterRequest(ApiModel):
    property: str = Field(min_length=1, max_length=100)
    operator: Literal["eq", "neq", "in", "contains", "gt", "gte", "lt", "lte"]
    value: str = Field(max_length=2000)


class ObjectSetSortRequest(ApiModel):
    property: str = Field(min_length=1, max_length=100)
    direction: Literal["asc", "desc"]


class ObjectSetDefinitionRequest(ApiModel):
    query: str = Field(default="", max_length=200)
    filters: list[ObjectSetFilterRequest] = Field(default_factory=list)
    sorts: list[ObjectSetSortRequest] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)


class ObjectSetCreateRequest(ApiModel):
    api_name: str | None = Field(default=None, min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    object_type: str = Field(min_length=1, max_length=100)
    definition: ObjectSetDefinitionRequest = Field(
        default_factory=ObjectSetDefinitionRequest
    )


class ObjectSetUpdateRequest(ApiModel):
    display_name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    object_type: str = Field(min_length=1, max_length=100)
    definition: ObjectSetDefinitionRequest = Field(
        default_factory=ObjectSetDefinitionRequest
    )


class ObjectSetResponse(ApiModel):
    id: uuid.UUID
    project_id: uuid.UUID
    api_name: str
    display_name: str
    description: str | None = None
    object_type: str
    definition: dict[str, Any]
    revision: int
    created_by: str | None = None
    updated_by: str | None = None
    created_at: datetime
    updated_at: datetime


class ObjectSetListResponse(ApiModel):
    items: list[ObjectSetResponse]


class ObjectSetRunResponse(ApiModel):
    object_set: ObjectSetResponse
    items: list[ObjectResponse]
    total: int
    limit: int
    offset: int


class McpToolResponse(ApiModel):
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    annotations: dict[str, Any]


class McpToolListResponse(ApiModel):
    tools: list[McpToolResponse]


class ExportJobResponse(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID | None = None
    scope: str
    status: str
    requested_by: str
    artifact_name: str | None = None
    stats: dict[str, Any]
    error: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ExportJobListResponse(ApiModel):
    items: list[ExportJobResponse]


class AuditRetentionPolicyResponse(ApiModel):
    tenant_id: uuid.UUID
    retention_days: int
    legal_hold: bool
    updated_by: str
    configured: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AuditRetentionUpdateRequest(ApiModel):
    retention_days: int = Field(ge=0, le=3650)
    legal_hold: bool = False


class AuditRetentionPruneRequest(ApiModel):
    dry_run: bool = False
