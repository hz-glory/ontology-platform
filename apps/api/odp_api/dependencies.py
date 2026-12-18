"""Shared FastAPI dependencies for authentication and ontology services."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from odp_api.errors import ApiError
from odp_core.auth import (
    AuthenticationError,
    Principal,
    current_principal,
    get_development_principal,
)
from odp_core.settings import Settings, get_settings
from odp_db.action_log_object_service import ActionLogObjectService
from odp_db.action_service import ActionService
from odp_db.agent_eval_service import AgentEvalService
from odp_db.agent_gateway_service import AgentGatewayService
from odp_db.agent_service import AgentService
from odp_db.api_key_service import ApiKeyService
from odp_db.approval_delegation_service import ApprovalDelegationService
from odp_db.attachment_service import AttachmentService
from odp_db.audit_retention_service import AuditRetentionService
from odp_db.audit_service import AuditService
from odp_db.auth_service import AuthService
from odp_db.automation_service import AutomationService
from odp_db.data_residency_service import DataResidencyService
from odp_db.derived_materialization_service import DerivedMaterializationService
from odp_db.document_intelligence_service import DocumentIntelligenceService
from odp_db.embedding_service import SemanticSearchService
from odp_db.entity_resolution_service import EntityResolutionService
from odp_db.equipment_risk_service import EquipmentRiskService
from odp_db.event_service import EventService
from odp_db.export_service import ExportService
from odp_db.external_config_service import ExternalConfigService
from odp_db.fulfillment_risk_service import FulfillmentRiskService
from odp_db.function_service import FunctionService
from odp_db.impact_service import ImpactService
from odp_db.import_service import ImportService
from odp_db.integration_service import IntegrationService
from odp_db.knowledge_page_service import KnowledgePageService
from odp_db.kpi_service import KpiService
from odp_db.mcp_runtime import McpRuntime
from odp_db.multi_source_view_service import MultiSourceViewService
from odp_db.notification_service import NotificationService
from odp_db.object_comment_service import ObjectCommentService
from odp_db.object_explorer_service import ObjectExplorerService
from odp_db.object_history_service import ObjectHistoryService
from odp_db.object_inline_edit_service import ObjectInlineEditService
from odp_db.object_service import ObjectService
from odp_db.object_set_service import ObjectSetService
from odp_db.object_view_service import ObjectViewService
from odp_db.oidc_service import OidcService
from odp_db.ontology_assist_service import OntologyAssistService
from odp_db.ontology_branch_service import OntologyBranchService
from odp_db.ontology_eval_service import OntologyEvalService
from odp_db.ontology_exchange_service import OntologyExchangeService
from odp_db.ontology_health_service import OntologyHealthService
from odp_db.ontology_service import OntologyService
from odp_db.outbox_service import OutboxService
from odp_db.overlay_service import OverlayService
from odp_db.project_service import ProjectService
from odp_db.quality_gate_service import QualityGateService
from odp_db.quality_incident_service import QualityIncidentService
from odp_db.quality_service import QualityService
from odp_db.query_service import QueryService
from odp_db.resource_version_service import ResourceVersionService
from odp_db.revert_service import RevertService
from odp_db.scenario_service import ScenarioService
from odp_db.sdk_service import SDKService
from odp_db.search_service import SearchService
from odp_db.semantic_runtime_service import SemanticRuntimeService
from odp_db.session import get_session
from odp_db.supply_risk_service import SupplyRiskService
from odp_db.support_grant_service import SupportGrantService
from odp_db.tenant_domain_service import TenantDomainService
from odp_db.tenant_service import TenantService
from odp_db.timeseries_service import TimeSeriesService
from odp_db.usage_service import UsageService
from odp_db.webhook_service import WebhookService


def get_runtime_settings() -> Settings:
    """Settings injection point (tests override this for AUTH_MODE=jwt)."""

    return get_settings()


def get_principal(
    settings: Annotated[Settings, Depends(get_runtime_settings)],
    session: SessionDep,
    authorization: Annotated[str | None, Header()] = None,
    x_api_key: Annotated[str | None, Header()] = None,
) -> Principal:
    """Resolve the request principal through the auth boundary.

    ``dev`` keeps the explicit development owner; ``jwt`` resolves the caller
    from the bearer access token via ``AuthService`` (roles are read from
    memberships on every request) or from an ``X-API-Key`` credential with
    scope-mapped roles. ``none`` fails closed.
    """

    if settings.auth_mode == "dev":
        return get_development_principal(settings=settings)
    if settings.auth_mode == "jwt":
        auth_service = AuthService(session, settings=settings)
        if x_api_key:
            if authorization and authorization.startswith("Bearer "):
                raise AuthenticationError(
                    "use either Authorization bearer or X-API-Key, not both",
                    code="AUTH_REQUIRED",
                )
            return ApiKeyService(session).resolve_api_key(x_api_key)
        return auth_service.require_bearer_principal(authorization)
    return current_principal()  # AUTH_MODE=none fails closed with AUTH_REQUIRED/AUTH_MODE_DISABLED


def get_ontology_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyService:
    return OntologyService(session)


def get_ontology_branch_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyBranchService:
    return OntologyBranchService(session)


def get_object_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectService:
    return ObjectService(session)


def get_action_service(
    session: Annotated[Session, Depends(get_session)],
) -> ActionService:
    return ActionService(session)


def get_revert_service(
    session: Annotated[Session, Depends(get_session)],
) -> RevertService:
    return RevertService(session)


def get_semantic_runtime_service(
    session: Annotated[Session, Depends(get_session)],
) -> SemanticRuntimeService:
    return SemanticRuntimeService(session)


def get_quality_gate_service(
    session: Annotated[Session, Depends(get_session)],
) -> QualityGateService:
    return QualityGateService(session)


def get_quality_incident_service(
    session: Annotated[Session, Depends(get_session)],
) -> QualityIncidentService:
    return QualityIncidentService(session)


def get_supply_risk_service(
    session: Annotated[Session, Depends(get_session)],
) -> SupplyRiskService:
    return SupplyRiskService(session)


def get_agent_eval_service(
    session: Annotated[Session, Depends(get_session)],
) -> AgentEvalService:
    return AgentEvalService(session)


def get_document_intelligence_service(
    session: Annotated[Session, Depends(get_session)],
) -> DocumentIntelligenceService:
    return DocumentIntelligenceService(session)


def get_equipment_risk_service(
    session: Annotated[Session, Depends(get_session)],
) -> EquipmentRiskService:
    return EquipmentRiskService(session)


def get_fulfillment_risk_service(
    session: Annotated[Session, Depends(get_session)],
) -> FulfillmentRiskService:
    return FulfillmentRiskService(session)


def get_import_service(
    session: Annotated[Session, Depends(get_session)],
) -> ImportService:
    return ImportService(session)


def get_integration_service(
    session: Annotated[Session, Depends(get_session)],
) -> IntegrationService:
    return IntegrationService(session)


def get_outbox_service(
    session: Annotated[Session, Depends(get_session)],
) -> OutboxService:
    return OutboxService(session)


def get_query_service(
    session: Annotated[Session, Depends(get_session)],
) -> QueryService:
    return QueryService(session)


def get_search_service(
    session: Annotated[Session, Depends(get_session)],
) -> SearchService:
    return SearchService(session)


def get_object_set_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectSetService:
    return ObjectSetService(session)


def get_auth_service(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_runtime_settings)],
) -> AuthService:
    return AuthService(session, settings=settings)


def get_api_key_service(
    session: Annotated[Session, Depends(get_session)],
) -> ApiKeyService:
    return ApiKeyService(session)


def get_audit_service(
    session: Annotated[Session, Depends(get_session)],
) -> AuditService:
    return AuditService(session)


def get_notification_service(
    session: Annotated[Session, Depends(get_session)],
) -> NotificationService:
    return NotificationService(session)


def get_export_service(
    session: Annotated[Session, Depends(get_session)],
) -> ExportService:
    return ExportService(session)


def get_audit_retention_service(
    session: Annotated[Session, Depends(get_session)],
) -> AuditRetentionService:
    return AuditRetentionService(session)


def get_function_service(
    session: Annotated[Session, Depends(get_session)],
) -> FunctionService:
    return FunctionService(session)


def get_impact_service(
    session: Annotated[Session, Depends(get_session)],
) -> ImpactService:
    return ImpactService(session)


def get_sdk_service(
    session: Annotated[Session, Depends(get_session)],
) -> SDKService:
    return SDKService(session)


def get_quality_service(
    session: Annotated[Session, Depends(get_session)],
) -> QualityService:
    return QualityService(session)


def get_entity_resolution_service(
    session: Annotated[Session, Depends(get_session)],
) -> EntityResolutionService:
    return EntityResolutionService(session)


def get_timeseries_service(
    session: Annotated[Session, Depends(get_session)],
) -> TimeSeriesService:
    return TimeSeriesService(session)


def get_event_service(
    session: Annotated[Session, Depends(get_session)],
) -> EventService:
    return EventService(session)


def get_overlay_service(
    session: Annotated[Session, Depends(get_session)],
) -> OverlayService:
    return OverlayService(session)


def get_attachment_service(
    session: Annotated[Session, Depends(get_session)],
) -> AttachmentService:
    return AttachmentService(session)


def get_object_view_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectViewService:
    return ObjectViewService(session)


def get_object_comment_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectCommentService:
    return ObjectCommentService(session)


def get_object_inline_edit_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectInlineEditService:
    return ObjectInlineEditService(session)


def get_resource_version_service(
    session: Annotated[Session, Depends(get_session)],
) -> ResourceVersionService:
    return ResourceVersionService(session)


def get_object_history_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectHistoryService:
    return ObjectHistoryService(session)


def get_external_config_service(
    session: Annotated[Session, Depends(get_session)],
) -> ExternalConfigService:
    return ExternalConfigService(session)


def get_usage_service(
    session: Annotated[Session, Depends(get_session)],
) -> UsageService:
    return UsageService(session)


def get_tenant_domain_service(
    session: Annotated[Session, Depends(get_session)],
) -> TenantDomainService:
    return TenantDomainService(session)


def get_data_residency_service(
    session: Annotated[Session, Depends(get_session)],
) -> DataResidencyService:
    return DataResidencyService(session)


def get_knowledge_page_service(
    session: Annotated[Session, Depends(get_session)],
) -> KnowledgePageService:
    return KnowledgePageService(session)


def get_ontology_exchange_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyExchangeService:
    return OntologyExchangeService(session)


def get_ontology_health_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyHealthService:
    return OntologyHealthService(session)


def get_ontology_eval_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyEvalService:
    return OntologyEvalService(session)


def get_agent_gateway_service(
    session: Annotated[Session, Depends(get_session)],
) -> AgentGatewayService:
    return AgentGatewayService(session)


def get_automation_service(
    session: Annotated[Session, Depends(get_session)],
) -> AutomationService:
    return AutomationService(session)


def get_approval_delegation_service(
    session: Annotated[Session, Depends(get_session)],
) -> ApprovalDelegationService:
    return ApprovalDelegationService(session)


def get_oidc_service(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_runtime_settings)],
) -> OidcService:
    return OidcService(session, settings=settings)


def get_tenant_service(
    session: Annotated[Session, Depends(get_session)],
) -> TenantService:
    return TenantService(session)


def get_support_grant_service(
    session: Annotated[Session, Depends(get_session)],
) -> SupportGrantService:
    return SupportGrantService(session)


def get_webhook_service(
    session: Annotated[Session, Depends(get_session)],
) -> WebhookService:
    return WebhookService(session)


def get_project_service(
    session: Annotated[Session, Depends(get_session)],
) -> ProjectService:
    return ProjectService(session)


def get_kpi_service(
    session: Annotated[Session, Depends(get_session)],
) -> KpiService:
    return KpiService(session)


def get_semantic_service(
    session: Annotated[Session, Depends(get_session)],
) -> SemanticSearchService:
    return SemanticSearchService(session)


def get_mcp_runtime(
    session: Annotated[Session, Depends(get_session)],
) -> McpRuntime:
    return McpRuntime(session)


def get_agent_service(
    session: Annotated[Session, Depends(get_session)],
) -> AgentService:
    return AgentService(session)


def require_if_match(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int:
    revision = parse_if_match(if_match)
    if revision is None:
        raise ApiError(
            "IF_MATCH_REQUIRED",
            "If-Match is required for this mutation",
            details=[{"header": "If-Match"}],
        )
    return revision


def require_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str:
    if idempotency_key is None or not idempotency_key.strip():
        raise ApiError(
            "IDEMPOTENCY_KEY_REQUIRED",
            "Idempotency-Key is required for this mutation",
            details=[{"header": "Idempotency-Key"}],
        )
    candidate = idempotency_key.strip()
    if len(candidate) > 255:
        raise ApiError(
            "INVALID_IDEMPOTENCY_KEY",
            "Idempotency-Key must be at most 255 characters",
            details=[{"header": "Idempotency-Key"}],
        )
    return candidate


def optional_if_match(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int | None:
    return parse_if_match(if_match)


def optional_if_match_with_zero(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int | None:
    """Like ``optional_if_match`` but accepts revision 0 for unconfigured rows."""

    return parse_if_match(if_match, minimum=0)


def parse_if_match(value: str | None, *, minimum: int = 1) -> int | None:
    if value is None or not value.strip():
        return None
    candidate = value.strip()
    if candidate.startswith("W/"):
        candidate = candidate[2:].strip()
    if len(candidate) >= 2 and candidate.startswith('"') and candidate.endswith('"'):
        candidate = candidate[1:-1]
    if "," in candidate:
        raise ApiError("INVALID_IF_MATCH", "If-Match must contain one revision")
    try:
        revision = int(candidate)
    except ValueError as exc:
        raise ApiError("INVALID_IF_MATCH", "If-Match must be a revision") from exc
    if revision < minimum:
        message = (
            "If-Match must be a positive revision"
            if minimum >= 1
            else "If-Match must be a non-negative revision"
        )
        raise ApiError("INVALID_IF_MATCH", message)
    return revision


SessionDep = Annotated[Session, Depends(get_session)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]
OntologyServiceDep = Annotated[OntologyService, Depends(get_ontology_service)]
OntologyBranchServiceDep = Annotated[
    OntologyBranchService, Depends(get_ontology_branch_service)
]
ObjectServiceDep = Annotated[ObjectService, Depends(get_object_service)]
ActionServiceDep = Annotated[ActionService, Depends(get_action_service)]
RevertServiceDep = Annotated[RevertService, Depends(get_revert_service)]
SemanticRuntimeServiceDep = Annotated[
    SemanticRuntimeService, Depends(get_semantic_runtime_service)
]
QualityGateServiceDep = Annotated[QualityGateService, Depends(get_quality_gate_service)]
QualityIncidentServiceDep = Annotated[
    QualityIncidentService, Depends(get_quality_incident_service)
]
SupplyRiskServiceDep = Annotated[SupplyRiskService, Depends(get_supply_risk_service)]
EquipmentRiskServiceDep = Annotated[EquipmentRiskService, Depends(get_equipment_risk_service)]
FulfillmentRiskServiceDep = Annotated[
    FulfillmentRiskService, Depends(get_fulfillment_risk_service)
]
AgentEvalServiceDep = Annotated[AgentEvalService, Depends(get_agent_eval_service)]
DocumentIntelligenceServiceDep = Annotated[
    DocumentIntelligenceService, Depends(get_document_intelligence_service)
]
ImportServiceDep = Annotated[ImportService, Depends(get_import_service)]
IntegrationServiceDep = Annotated[IntegrationService, Depends(get_integration_service)]
OutboxServiceDep = Annotated[OutboxService, Depends(get_outbox_service)]
QueryServiceDep = Annotated[QueryService, Depends(get_query_service)]
SearchServiceDep = Annotated[SearchService, Depends(get_search_service)]
ObjectSetServiceDep = Annotated[ObjectSetService, Depends(get_object_set_service)]
KpiServiceDep = Annotated[KpiService, Depends(get_kpi_service)]
SemanticServiceDep = Annotated[SemanticSearchService, Depends(get_semantic_service)]
AgentServiceDep = Annotated[AgentService, Depends(get_agent_service)]
TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]
SupportGrantServiceDep = Annotated[SupportGrantService, Depends(get_support_grant_service)]
WebhookServiceDep = Annotated[WebhookService, Depends(get_webhook_service)]
ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]
ApiKeyServiceDep = Annotated[ApiKeyService, Depends(get_api_key_service)]
AuditServiceDep = Annotated[AuditService, Depends(get_audit_service)]
FunctionServiceDep = Annotated[FunctionService, Depends(get_function_service)]
ObjectViewServiceDep = Annotated[ObjectViewService, Depends(get_object_view_service)]
ObjectCommentServiceDep = Annotated[ObjectCommentService, Depends(get_object_comment_service)]
ObjectInlineEditServiceDep = Annotated[ObjectInlineEditService, Depends(get_object_inline_edit_service)]
ResourceVersionServiceDep = Annotated[ResourceVersionService, Depends(get_resource_version_service)]
ObjectHistoryServiceDep = Annotated[ObjectHistoryService, Depends(get_object_history_service)]
ExternalConfigServiceDep = Annotated[ExternalConfigService, Depends(get_external_config_service)]
UsageServiceDep = Annotated[UsageService, Depends(get_usage_service)]
TenantDomainServiceDep = Annotated[TenantDomainService, Depends(get_tenant_domain_service)]
DataResidencyServiceDep = Annotated[DataResidencyService, Depends(get_data_residency_service)]
KnowledgePageServiceDep = Annotated[KnowledgePageService, Depends(get_knowledge_page_service)]
OntologyExchangeServiceDep = Annotated[OntologyExchangeService, Depends(get_ontology_exchange_service)]
OntologyHealthServiceDep = Annotated[OntologyHealthService, Depends(get_ontology_health_service)]
OntologyEvalServiceDep = Annotated[OntologyEvalService, Depends(get_ontology_eval_service)]
AgentGatewayServiceDep = Annotated[AgentGatewayService, Depends(get_agent_gateway_service)]
AutomationServiceDep = Annotated[AutomationService, Depends(get_automation_service)]


def get_multi_source_view_service(
    session: Annotated[Session, Depends(get_session)],
) -> MultiSourceViewService:
    return MultiSourceViewService(session)


MultiSourceViewServiceDep = Annotated[
    MultiSourceViewService, Depends(get_multi_source_view_service)
]


def get_action_log_object_service(
    session: Annotated[Session, Depends(get_session)],
) -> ActionLogObjectService:
    return ActionLogObjectService(session)


ActionLogObjectServiceDep = Annotated[
    ActionLogObjectService, Depends(get_action_log_object_service)
]


def get_ontology_assist_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyAssistService:
    return OntologyAssistService(session)


OntologyAssistServiceDep = Annotated[
    OntologyAssistService, Depends(get_ontology_assist_service)
]


def get_object_explorer_service(
    session: Annotated[Session, Depends(get_session)],
) -> ObjectExplorerService:
    return ObjectExplorerService(session)


ObjectExplorerServiceDep = Annotated[
    ObjectExplorerService, Depends(get_object_explorer_service)
]


def get_derived_materialization_service(
    session: Annotated[Session, Depends(get_session)],
) -> DerivedMaterializationService:
    return DerivedMaterializationService(session)


DerivedMaterializationServiceDep = Annotated[
    DerivedMaterializationService, Depends(get_derived_materialization_service)
]


def get_scenario_service(
    session: Annotated[Session, Depends(get_session)],
) -> ScenarioService:
    return ScenarioService(session)


ScenarioServiceDep = Annotated[ScenarioService, Depends(get_scenario_service)]
ImpactServiceDep = Annotated[ImpactService, Depends(get_impact_service)]
SDKServiceDep = Annotated[SDKService, Depends(get_sdk_service)]
QualityServiceDep = Annotated[QualityService, Depends(get_quality_service)]
EntityResolutionServiceDep = Annotated[
    EntityResolutionService, Depends(get_entity_resolution_service)
]
TimeSeriesServiceDep = Annotated[TimeSeriesService, Depends(get_timeseries_service)]
EventServiceDep = Annotated[EventService, Depends(get_event_service)]
OverlayServiceDep = Annotated[OverlayService, Depends(get_overlay_service)]
AttachmentServiceDep = Annotated[AttachmentService, Depends(get_attachment_service)]
ExportServiceDep = Annotated[ExportService, Depends(get_export_service)]
AuditRetentionServiceDep = Annotated[
    AuditRetentionService, Depends(get_audit_retention_service)
]
NotificationServiceDep = Annotated[NotificationService, Depends(get_notification_service)]
ApprovalDelegationServiceDep = Annotated[
    ApprovalDelegationService, Depends(get_approval_delegation_service)
]
RequiredRevision = Annotated[int, Depends(require_if_match)]
OptionalRevision = Annotated[int | None, Depends(optional_if_match)]
ZeroAllowedRevision = Annotated[int | None, Depends(optional_if_match_with_zero)]
IdempotencyKeyDep = Annotated[str, Depends(require_idempotency_key)]
McpRuntimeDep = Annotated[McpRuntime, Depends(get_mcp_runtime)]
