"""FastAPI application entry point."""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from odp_api.errors import register_exception_handlers
from odp_api.middleware.rate_limit import Metrics, RateLimitMiddleware, RateLimits
from odp_api.middleware.request_id import RequestIdMiddleware
from odp_api.middleware.security_headers import SecurityHeadersMiddleware
from odp_api.middleware.usage import UsageMiddleware
from odp_api.routers import (
    action_logs,
    actions,
    agent,
    agent_eval_experiments,
    agent_gateway,
    api_keys,
    attachments,
    audit,
    audit_retention,
    auth,
    automations,
    data_residency,
    delegations,
    derived,
    dev,
    documents,
    entity_resolution,
    equipment_risk,
    events,
    executions,
    explorer,
    exports,
    external_configs,
    fulfillment_risk,
    functions,
    groups,
    health,
    impact,
    imports,
    integrations,
    knowledge_pages,
    kpis,
    mcp,
    multi_source_views,
    notifications,
    object_comments,
    object_history,
    object_sets,
    object_views,
    objects,
    ontology,
    ontology_assist,
    ontology_branches,
    ontology_eval,
    ontology_exchange,
    ontology_health,
    outbox,
    overlay,
    projects,
    publish_proposals,
    quality,
    quality_gate,
    quality_incidents,
    queries,
    resource_versions,
    reverts,
    saml,
    scenarios,
    scim,
    sdk,
    search,
    semantic,
    semantic_runtime,
    supply_risk,
    tenant_domains,
    tenants,
    timeseries,
    usage,
)
from odp_core.logging import configure_logging
from odp_core.settings import get_settings

logger = logging.getLogger(__name__)

API_DESCRIPTION = """\
Ontology Delivery Platform REST API v1.

**ODP Core** keeps your data, semantics, and business actions in one ontology:
external systems (ERP/MES/CRM/HRM, REST, CSV) are bound through integrations,
business concepts are modeled as object/link/action types, and business happens
as governed **actions** — preview, execute, approve, write back, compensate.

## Conventions

- All request/response payloads use **camelCase** JSON.
- Errors use a uniform envelope: `{"error": {"code", "message", "details", "requestId"}}`.
- List endpoints paginate with `limit`/`offset` and return `{items, total, limit, offset}`.
- Write endpoints accept an optional `Idempotency-Key` header.

## Authentication

- `AUTH_MODE=dev` (local demo): requests resolve to an explicit development owner.
- `AUTH_MODE=jwt` (production): bearer access tokens issued by the auth endpoints,
  sessions refreshable and revocable; roles and groups resolved per request.

## Siblings

- The **MCP service** (port 8001) exposes ontology tools over JSON-RPC at `/mcp`
  and a discoverable tool index at `/llms.txt`.
- Interactive documentation lives at `/docs` (Swagger UI) and `/redoc`.
"""

OPENAPI_TAGS = [
    {"name": "health", "description": "Liveness, readiness, and service metadata."},
    {"name": "ontology", "description": "Object/link/action type drafts, validation, diff, publishing, versions, rollback, and export."},
    {"name": "objects", "description": "Object instances: create, update, archive, search, facets, links, and object detail."},
    {"name": "object-sets", "description": "Saved object sets (project-scoped reusable filters) and their execution."},
    {"name": "kpis", "description": "Operational metrics (OTIF, OEE, defect rate, inventory availability, supplier fulfillment)."},
    {"name": "actions", "description": "Published action contracts: catalog and parameter preview."},
    {"name": "action-logs", "description": "Read-only action execution log projected as an ontology object."},
    {"name": "action-executions", "description": "Action execution lifecycle: submit, approval inbox, approve/reject decisions, compensation."},
    {"name": "groups", "description": "Permission groups and membership used by action permissions and approval gates."},
    {"name": "imports", "description": "CSV import: upload, column mapping, link materialization, progress, and error rows."},
    {"name": "integrations", "description": "Connections, datasets, field mappings, sync scheduling, runs, lineage, and writeback."},
    {"name": "outbox", "description": "Side-effect delivery: outbox events, delivery status, and dead-letter replay."},
    {"name": "queries", "description": "Published query types (inline SQL / aggregates) with guardrails."},
    {"name": "search", "description": "Cross-type global search across published schema and object instances."},
    {"name": "semantic-search", "description": "Vector-powered semantic search over objects."},
    {
        "name": "semantic-runtime",
        "description": "Runtime interface object sets and type group navigation.",
    },
    {"name": "mcp", "description": "Model Context Protocol tool registry for the agent runtime."},
    {
        "name": "multi-source-views",
        "description": "Read-only merged object views with source-priority survivorship.",
    },
    {
        "name": "object-explorer",
        "description": "Config-generated object explorer charts and set comparisons.",
    },
    {
        "name": "ontology-assist",
        "description": "FDE-side ontology drafting from source schemas (review before apply).",
    },
    {"name": "agent", "description": "Copilot threads and streaming turns with tool traces, citations, and action proposals."},
    {"name": "agent-eval-experiments", "description": "Persisted eval experiments with baselines and comparison."},
    {"name": "auth", "description": "Registration, email verification, login, session refresh/revocation, invitations, and OIDC."},
    {"name": "tenants", "description": "Tenant lifecycle, members, roles, cross-tenant isolation, and SCIM token management."},
    {"name": "scim", "description": "SCIM 2.0 user provisioning endpoints scoped by tenant bearer token."},
    {"name": "saml", "description": "SAML 2.0 SP configuration and SP-initiated SSO."},
    {"name": "audit", "description": "Tenant-wide audit trail: filtered listing, facets, before/after, and CSV export."},
    {"name": "audit-retention", "description": "Per-tenant audit retention policy, dry-run preview, and guarded pruning."},
    {"name": "notifications", "description": "In-app notifications: approval to-dos/results, action and sync failures, unread badge, and mark-read."},
    {"name": "projects", "description": "Projects inside a tenant, including archival and limits."},
    {"name": "exports", "description": "Trackable project and tenant data exports with status and ZIP download."},
    {"name": "functions", "description": "Sandboxed named ontology functions and invocation."},
    {"name": "object-views", "description": "FDE-authored object view templates from the published ontology."},
    {"name": "object-comments", "description": "Asynchronous object notes and action-backed inline edit."},
    {"name": "resource-versions", "description": "Per-resource version history, diff and standalone rollback."},
    {"name": "object-history", "description": "Read-only object snapshots from audit, point-in-time diff and export."},
    {"name": "external-configs", "description": "FDE app/pipeline config assets and global branch review."},
    {"name": "usage", "description": "Tenant usage metering and quota administration."},
    {"name": "tenant-domains", "description": "Verified tenant custom domains for workspace links."},
    {"name": "data-residency", "description": "Tenant region configuration and export guardrails."},
    {"name": "knowledge-pages", "description": "Governed ontology knowledge with agent feedback and drafts."},
    {"name": "ontology-exchange", "description": "Open-format ontology export and draft import."},
    {"name": "ontology-health", "description": "Knowledge usage, feedback and gap insights."},
    {"name": "ontology-eval", "description": "Schema-only vs ontology-grounded A/B evaluation."},
    {"name": "agent-gateway", "description": "Governed external agent clients, tool allowlists and usage."},
    {"name": "automations", "description": "FDE-defined conditions that submit governed actions."},
    {"name": "scenarios", "description": "Read-only what-if previews across a filtered object set."},
    {"name": "impact", "description": "Publish-time blast-radius analysis for ontology changes."},
    {"name": "sdk", "description": "Generated typed TS/Python clients from the published ontology."},
    {"name": "quality", "description": "Read-only data-quality assessment against declared rules."},
    {"name": "quality-gate", "description": "Quarantine review and retry for rejected object writes."},
    {"name": "quality-incidents", "description": "Manufacturing quality incident investigation and closure."},
    {"name": "supply-risk", "description": "Supply-chain risk investigation and governed response."},
    {"name": "equipment-risk", "description": "Predictive equipment risk and maintenance closure."},
    {"name": "fulfillment-risk", "description": "Order fulfillment risk and recovery closure."},
    {"name": "entity-resolution", "description": "Duplicate detection and governed merges."},
    {"name": "timeseries", "description": "Range-filtered time-series points on object properties."},
    {"name": "events", "description": "Time-ordered timelines of linked, timestamped objects."},
    {"name": "documents", "description": "Document chunking and retrieval over attachments."},
    {"name": "overlay", "description": "L2/L3 semantic overlay plan and apply."},
    {
        "name": "ontology-branches",
        "description": "Ontology branches with three-way delta merge and conflict detection.",
    },
    {"name": "action-reverts", "description": "General revert of action submissions."},
    {"name": "attachments", "description": "Object file attachments (media and documents)."},
    {"name": "development", "description": "Development-only helpers (seed web context). Disabled outside AUTH_MODE=dev."},
]


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.service_name, settings.log_level)
    if settings.auth_mode == "dev":
        logger.warning("auth.development_mode_enabled: all requests resolve to a development owner")

    app = FastAPI(
        title="ODP Core API",
        summary="Ontology Delivery Platform API",
        description=API_DESCRIPTION,
        version=settings.version,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_tags=OPENAPI_TAGS,
    )

    register_exception_handlers(app)
    limits = RateLimits(
        api_per_minute=settings.api_rate_limit_per_minute,
        mcp_per_minute=settings.mcp_rate_limit_per_minute,
        action_per_minute=settings.action_rate_limit_per_minute,
        import_per_hour=settings.import_rate_limit_per_hour,
        enabled=settings.auth_mode != "dev",
    )
    metrics = Metrics()
    app.state.metrics = metrics
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(RateLimitMiddleware, limits=limits, metrics=metrics)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "ETag", "Content-Disposition"],
    )
    app.add_middleware(SecurityHeadersMiddleware, is_production=settings.is_production)
    app.add_middleware(UsageMiddleware)

    app.include_router(health.router)
    app.include_router(api_keys.router)
    app.include_router(audit.router)
    app.include_router(audit_retention.router)
    app.include_router(notifications.router)
    app.include_router(delegations.router)
    app.include_router(ontology.router)
    app.include_router(ontology_assist.router)
    app.include_router(ontology_branches.router)
    app.include_router(publish_proposals.router)
    app.include_router(objects.router)
    app.include_router(object_sets.router)
    app.include_router(attachments.router)
    app.include_router(overlay.router)
    app.include_router(events.router)
    app.include_router(documents.router)
    app.include_router(equipment_risk.router)
    app.include_router(fulfillment_risk.router)
    app.include_router(timeseries.router)
    app.include_router(entity_resolution.router)
    app.include_router(explorer.router)
    app.include_router(quality.router)
    app.include_router(quality_gate.router)
    app.include_router(quality_incidents.router)
    app.include_router(sdk.router)
    app.include_router(impact.router)
    app.include_router(scenarios.router)
    app.include_router(automations.router)
    app.include_router(derived.router)
    app.include_router(multi_source_views.router)
    app.include_router(object_views.router)
    app.include_router(object_comments.router)
    app.include_router(resource_versions.router)
    app.include_router(object_history.router)
    app.include_router(external_configs.router)
    app.include_router(usage.router)
    app.include_router(tenant_domains.router)
    app.include_router(data_residency.router)
    app.include_router(knowledge_pages.router)
    app.include_router(ontology_exchange.router)
    app.include_router(ontology_health.router)
    app.include_router(ontology_eval.router)
    app.include_router(agent_gateway.router)
    app.include_router(functions.router)
    app.include_router(exports.router)
    app.include_router(kpis.router)
    app.include_router(action_logs.router)
    app.include_router(actions.router)
    app.include_router(executions.router)
    app.include_router(reverts.router)
    app.include_router(groups.router)
    app.include_router(imports.router)
    app.include_router(integrations.router)
    app.include_router(outbox.router)
    app.include_router(queries.router)
    app.include_router(search.router)
    app.include_router(semantic.router)
    app.include_router(semantic_runtime.router)
    app.include_router(supply_risk.router)
    app.include_router(mcp.router)
    app.include_router(agent.router)
    app.include_router(agent_eval_experiments.router)
    app.include_router(auth.router)
    app.include_router(scim.manage_router)
    app.include_router(scim.scim_router)
    app.include_router(saml.manage_router)
    app.include_router(saml.auth_router)
    app.include_router(tenants.router)
    app.include_router(projects.router)
    app.include_router(dev.router)

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.service_name,
            "version": settings.version,
            "docs": "/docs" if not settings.is_production else "disabled",
            "health": "/healthz",
            "ready": "/readyz",
        }

    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "odp_api.main:app",
        host="0.0.0.0",
        port=8000,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    run()
